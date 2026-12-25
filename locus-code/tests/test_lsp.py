# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Code intelligence from language servers: the ``lsp`` tool."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import lsp
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings
from locus_code.engine.workspace import command_environment

# A language server small enough to read: it answers from a table, writes down
# what it was sent, and misbehaves on request. ``mode`` is one of
#   normal   answers everything
#   quiet    never reports diagnostics
#   silent   answers nothing but the handshake and the goodbye
#   errors   answers every question with an error
#   dies     exits when asked for a definition
#   deaf     never answers the handshake
#   crash    exits before it reads anything
FAKE_SERVER = r"""
import json
import sys

mode, log_path = sys.argv[1], sys.argv[2]
out = sys.stdout.buffer


def log(**entry):
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def send(message):
    # Not ASCII-only: the length in the header counts bytes, not characters.
    body = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode("utf-8")
    out.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    out.flush()


def read():
    length = 0
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        header = line.decode("ascii").strip()
        if not header:
            break
        name, _, value = header.partition(":")
        if name.lower() == "content-length":
            length = int(value)
    return json.loads(sys.stdin.buffer.read(length))


def span(line, start=4, end=7):
    return {"start": {"line": line, "character": start}, "end": {"line": line, "character": end}}


def beside(uri, name):
    return uri.rsplit("/", 1)[0] + "/" + name


def report(uri, text):
    found = []
    for number, row in enumerate(text.splitlines()):
        if "todo" in row:
            found.append({"range": span(number, 0, 4), "severity": 2, "message": "left undone"})
        at = row.find("str = add")
        if at >= 0:
            found.append(
                {
                    "range": span(number, at + 6, at + 15),
                    "severity": 1,
                    "source": "fake",
                    "code": "E1",
                    "message": "bad   assignment\n to str",
                }
            )
    send(
        {
            "method": "textDocument/publishDiagnostics",
            "params": {"uri": uri, "diagnostics": found},
        }
    )


def symbol(name, kind, line, start, end, children=()):
    return {
        "name": name,
        "kind": kind,
        "range": span(line, 0, 30),
        "selectionRange": span(line, start, end),
        "children": list(children),
    }


def outline():
    return [
        symbol("add", 12, 0, 4, 7, [symbol("a", 13, 0, 8, 9)]),
        symbol("Shop", 5, 4, 6, 10, [symbol("total", 6, 5, 8, 13)]),
    ]


def known(name, kind, uri, line):
    return {"name": name, "kind": kind, "location": {"uri": uri, "range": span(line)}}


def answer(method, params):
    document = (params.get("textDocument") or {}).get("uri", "")
    position = params.get("position") or {}
    if method == "textDocument/definition":
        # A link, the shape a client that declared ``linkSupport`` is given.
        link = {"targetUri": beside(document, "calc.py"), "targetRange": span(0, 0, 20)}
        return [{**link, "targetSelectionRange": span(0)}]
    if method == "textDocument/references":
        mine = {"uri": document, "range": span(0, 17, 20)}
        return [
            mine,
            {"uri": document, "range": span(2, 8, 11)},
            {"uri": beside(document, "calc.py"), "range": span(0)},
            mine,
        ]
    if method == "textDocument/hover":
        if position.get("line") == 0:
            return {"contents": ["from calc", {"language": "python", "value": "(module) calc"}]}
        if position.get("line") == 3:
            return None
        text = "```python\n(function) def add(a, b)\n```\nAdds two numbers.\n"
        return {"contents": {"kind": "markdown", "value": text}}
    if method == "textDocument/documentSymbol":
        return outline()
    if method == "workspace/symbol":
        query = str(params.get("query", "")).lower()
        names = [
            known("Shop", 5, ROOT + "/calc.py", 4),
            known("shop", 13, ROOT + "/use.py", 3),
            known("add", 12, ROOT + "/calc.py", 0),
        ]
        return [item for item in names if query in item["name"].lower()]
    return None


if mode == "crash":
    sys.exit(3)

ROOT = ""
while True:
    message = read()
    if message is None:
        break
    method, number, params = message.get("method"), message.get("id"), message.get("params") or {}
    if method is None:
        log(answered=number, result=message.get("result"))
        continue
    if method == "initialize":
        ROOT = params.get("rootUri", "")
        log(method=method, capabilities=params.get("capabilities"))
        if mode != "deaf":
            send({"id": number, "result": {"capabilities": {"textDocumentSync": 1}}})
    elif method == "initialized":
        log(method=method)
        send({"method": "window/logMessage", "params": {"type": 3, "message": "prêt ✓ 準備"}})
        # The server asks the client something, by an id that is not a number.
        items = [{"section": "python"}, {"section": "python.analysis"}]
        send({"id": "cfg-1", "method": "workspace/configuration", "params": {"items": items}})
    elif method == "textDocument/didOpen":
        document = params["textDocument"]
        log(method=method, uri=document["uri"], version=document["version"], text=document["text"])
        if mode != "quiet":
            report(document["uri"], document["text"])
    elif method == "textDocument/didChange":
        document, text = params["textDocument"], params["contentChanges"][0]["text"]
        log(method=method, uri=document["uri"], version=document["version"], text=text)
        if mode != "quiet":
            report(document["uri"], text)
    elif method == "shutdown":
        log(method=method)
        send({"id": number, "result": None})
    elif method == "exit":
        log(method=method)
        break
    elif number is not None:
        log(method=method, position=params.get("position"), query=params.get("query"))
        if mode == "dies" and method == "textDocument/definition":
            sys.exit(0)
        if mode == "silent":
            continue
        if mode == "errors":
            send({"id": number, "error": {"code": -32603, "message": "internal failure"}})
            continue
        send({"id": number, "result": answer(method, params)})
"""

CALC = """\
def add(a, b):
    return a + b


class Shop:
    def total(self, prices):
        return sum(prices)
"""

USE = """\
from calc import add

value = add(1, 2)
shop = None
wrong: str = add(3, 4)
"""

ENV = {"PATH": os.environ.get("PATH", "")}


class Fake:
    """The fake server on disk: how to start it, and what it wrote down."""

    def __init__(self, directory: Path) -> None:
        self.script = directory / "fake_server.py"
        self.script.write_text(FAKE_SERVER, encoding="utf-8")
        self.log = directory / "fake_server.log"

    def command(self, mode: str = "normal") -> tuple[str, ...]:
        return (sys.executable, str(self.script), mode, str(self.log))

    def settings(self, mode: str = "normal") -> Settings:
        return Settings(lsp={"python": {"command": list(self.command(mode))}})

    def entries(self, method: str | None = None) -> list[dict[str, Any]]:
        if not self.log.is_file():
            return []
        found = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [e for e in found if method is None or e.get("method") == method]


@pytest.fixture
def fake(tmp_path: Path) -> Fake:
    directory = tmp_path / "server"
    directory.mkdir()
    return Fake(directory)


@pytest.fixture
def code(tmp_path: Path) -> Path:
    root = tmp_path / "code"
    root.mkdir()
    (root / "calc.py").write_text(CALC, encoding="utf-8")
    (root / "use.py").write_text(USE, encoding="utf-8")
    (root / "README.md").write_text("# Sample\n", encoding="utf-8")
    return root


Serve = Callable[..., tuple[lsp.Servers, Any]]


@pytest.fixture
async def serve(code: Path, fake: Fake) -> AsyncIterator[Serve]:
    """Make the servers of a session over the fake, and the tool over them."""
    made: list[lsp.Servers] = []

    def make(mode: str = "normal", **more: lsp.ServerSpec) -> tuple[lsp.Servers, Any]:
        specs = {"python": lsp.ServerSpec("python", fake.command(mode)), **more}
        servers = lsp.Servers(code, specs, ENV)
        made.append(servers)
        return servers, lsp.make_tool(servers, code).fn

    yield make
    for servers in made:
        await servers.close()


def everywhere(name: str) -> str:
    return f"/usr/local/bin/{name}"


# ------------------------------------------------------------ which server --


def test_the_first_installed_server_of_each_language_is_used() -> None:
    found = lsp.find_servers(Settings(), everywhere)

    assert sorted(found) == ["c", "go", "python", "rust", "typescript"]
    assert found["python"] == lsp.ServerSpec("python", ("pyright-langserver", "--stdio"))
    assert found["go"].command == ("gopls",)

    installed = {"pylsp", "clangd"}
    some = lsp.find_servers(
        Settings(), lambda name: everywhere(name) if name in installed else None
    )

    assert {language: spec.command for language, spec in some.items()} == {
        "python": ("pylsp",),
        "c": ("clangd",),
    }
    assert lsp.find_servers(Settings(), lambda name: None) == {}


def test_settings_turn_servers_off_or_name_one() -> None:
    assert lsp.find_servers(Settings(lsp={"enabled": False}), everywhere) == {}

    without = lsp.find_servers(Settings(lsp={"python": False}), everywhere)
    assert "python" not in without and "rust" in without

    named = Settings(lsp={"python": {"command": ["my-server", "--stdio"]}})
    assert lsp.find_servers(named, everywhere)["python"].command == ("my-server", "--stdio")

    not_installed = lsp.find_servers(named, lambda name: None if name == "my-server" else name)
    assert "python" not in not_installed, "a named server is not replaced by another"

    for malformed in ({"command": "my-server"}, {"command": []}, {"command": ["a", 1]}, {}):
        usual = lsp.find_servers(Settings(lsp={"python": malformed}), everywhere)
        assert usual["python"].command == ("pyright-langserver", "--stdio")


def test_a_language_is_told_from_the_file_name() -> None:
    assert lsp.language_of("src/app/main.py") == "python"
    assert lsp.language_of("types.pyi") == "python"
    assert lsp.language_of("web/App.TSX") == "typescript"
    assert lsp.language_of("index.mjs") == "typescript"
    assert lsp.language_of("cmd/main.go") == "go"
    assert lsp.language_of("src/lib.rs") == "rust"
    assert lsp.language_of("include/thing.hpp") == "c"
    assert lsp.language_of("README.md") is None
    assert lsp.language_of("Makefile") is None


# ----------------------------------------------------------- the operations --


async def test_a_definition_is_found_by_the_name_on_a_line(serve: Serve, fake: Fake) -> None:
    servers, call = serve()
    assert not servers.running("python"), "nothing is started until it is asked"

    found = await call(operation="definition", path="use.py", line=3, symbol="add")

    assert found == "1 definition:\ncalc.py:1: def add(a, b):"
    assert servers.running("python")
    (asked,) = fake.entries("textDocument/definition")
    assert asked["position"] == {"line": 2, "character": 8}


async def test_references_are_listed_once_each_with_their_lines(serve: Serve) -> None:
    _, call = serve()

    found = await call(operation="references", path="use.py", line=1, symbol="add")

    assert found.splitlines() == [
        "3 references:",
        "use.py:1: from calc import add",
        "use.py:3: value = add(1, 2)",
        "calc.py:1: def add(a, b):",
    ]


async def test_hover_gives_what_the_server_says_in_any_of_its_shapes(serve: Serve) -> None:
    _, call = serve()

    marked = await call(operation="hover", path="use.py", line=3, symbol="add")
    listed = await call(operation="hover", path="use.py", line=1, symbol="calc")
    nothing = await call(operation="hover", path="use.py", line=4, symbol="shop")

    assert marked == "```python\n(function) def add(a, b)\n```\nAdds two numbers."
    assert listed == "from calc\n(module) calc"
    assert nothing == "The server has nothing to say about that position."


async def test_symbols_are_the_outline_of_a_file(serve: Serve) -> None:
    _, call = serve()

    found = await call(operation="symbols", path="calc.py")

    assert found.splitlines() == [
        "function add  (line 1)",
        "  variable a  (line 1)",
        "class Shop  (line 5)",
        "  method total  (line 6)",
    ]


async def test_workspace_symbols_say_which_file_each_is_in(serve: Serve, fake: Fake) -> None:
    _, call = serve()

    both = await call(operation="workspace_symbols", query="shop")
    one = await call(operation="workspace_symbols", path="use.py", query="add")
    none = await call(operation="workspace_symbols", query="nothing-like-it")

    assert both.splitlines() == ["class Shop  (calc.py:5)", "variable shop  (use.py:4)"]
    assert one == "function add  (calc.py:1)", "one file or several, the file is named"
    assert none == "No symbols found."
    assert [e["query"] for e in fake.entries("workspace/symbol")] == [
        "shop",
        "add",
        "nothing-like-it",
    ]
    assert len(fake.entries("textDocument/didOpen")) == 1, "a file that was named is sent first"


async def test_diagnostics_are_what_the_server_reported_for_the_file(serve: Serve) -> None:
    _, call = serve()

    wrong = await call(operation="diagnostics", path="use.py")
    fine = await call(operation="diagnostics", path="calc.py")

    assert wrong == "1 problem in use.py:\nuse.py:5:14 error: bad assignment to str [fake E1]"
    assert fine == "No problems reported in calc.py."


async def test_errors_come_before_warnings(serve: Serve, code: Path) -> None:
    (code / "use.py").write_text("# todo\n" + USE, encoding="utf-8")
    _, call = serve()

    found = await call(operation="diagnostics", path="use.py")

    assert found.splitlines() == [
        "2 problems in use.py:",
        "use.py:6:14 error: bad assignment to str [fake E1]",
        "use.py:1:1 warning: left undone",
    ]


async def test_a_server_that_has_not_reported_yet_is_said_so(
    serve: Serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lsp, "DIAGNOSTIC_SECONDS", 0.2)
    _, call = serve("quiet")

    found = await call(operation="diagnostics", path="use.py")

    assert found.startswith("The server has not reported on use.py within 0 s.")
    assert found.endswith("ask again.")


# ------------------------------------------------------- pointing at a name --


async def test_a_position_is_a_name_a_column_or_the_start_of_the_line(
    serve: Serve, fake: Fake
) -> None:
    _, call = serve()

    await call(operation="definition", path="use.py", line=5, symbol="add")
    await call(operation="definition", path="use.py", line=5, character=7)
    await call(operation="definition", path="calc.py", line=2)
    await call(operation="definition", path="use.py", line=3, character=400)

    assert [e["position"] for e in fake.entries("textDocument/definition")] == [
        {"line": 4, "character": 13},
        {"line": 4, "character": 6},
        {"line": 1, "character": 4},
        {"line": 2, "character": len("value = add(1, 2)")},
    ]


async def test_a_name_or_a_line_that_is_not_there_is_said_without_asking_the_server(
    serve: Serve, fake: Fake
) -> None:
    _, call = serve()

    no_name = await call(operation="definition", path="use.py", line=3, symbol="nothere")
    no_line = await call(operation="hover", path="use.py", line=99, symbol="add")
    unset = await call(operation="references", path="use.py")

    assert no_name == "Error: `nothere` is not on line 3, which reads: value = add(1, 2)"
    assert no_line == "Error: line 99 is not in the file (it has 5 lines)."
    assert unset == "Error: line 0 is not in the file (it has 5 lines)."
    assert fake.entries("textDocument/definition") == []
    assert fake.entries("textDocument/hover") == []


async def test_a_call_that_cannot_be_asked_starts_no_server(serve: Serve, fake: Fake) -> None:
    servers, call = serve()

    assert await call(operation="rename", path="use.py") == (
        "Error: operation is one of definition, references, hover, symbols, "
        "workspace_symbols, diagnostics."
    )
    assert await call(operation="hover", path="README.md", line=1) == (
        "Error: no language server serves README.md (there is one for: python)."
    )
    assert await call(operation="symbols", path="gone.py") == "Error: gone.py is not a file."
    assert await call(operation="symbols") == "Error: give the path of the file."

    assert not servers.running("python")
    assert fake.entries() == []


async def test_with_several_servers_a_path_says_which_to_ask(serve: Serve, fake: Fake) -> None:
    servers, call = serve(rust=lsp.ServerSpec("rust", ("rust-analyzer",)))

    found = await call(operation="workspace_symbols", query="add")

    assert found == ("Error: give the path of a file, to tell which server to ask (python, rust).")
    assert servers.languages == ["python", "rust"]
    assert servers.language_for("src/lib.rs") == "rust"
    assert servers.language_for("notes.txt") is None
    assert fake.entries() == []


# ------------------------------------------------------ keeping it informed --


async def test_a_file_that_changed_is_sent_again_before_the_next_question(
    serve: Serve, fake: Fake, code: Path
) -> None:
    _, call = serve()

    await call(operation="diagnostics", path="use.py")
    await call(operation="symbols", path="use.py")
    assert [e["version"] for e in fake.entries("textDocument/didOpen")] == [1]
    assert fake.entries("textDocument/didChange") == [], "a file left alone is sent once"

    fixed = USE.replace("wrong: str", "right: int")
    (code / "use.py").write_text(fixed, encoding="utf-8")
    after = await call(operation="diagnostics", path="use.py")

    assert after == "No problems reported in use.py.", "not the report on the old text"
    (changed,) = fake.entries("textDocument/didChange")
    assert changed["version"] == 2 and changed["text"] == fixed
    assert changed["uri"] == (code / "use.py").resolve().as_uri()


async def test_the_handshake_names_the_project_and_answers_the_server(
    serve: Serve, fake: Fake, code: Path
) -> None:
    servers, call = serve()

    await call(operation="symbols", path="calc.py")
    await servers.close()

    (hello,) = fake.entries("initialize")
    assert "workspaceFolders" not in hello["capabilities"]["workspace"]
    assert hello["capabilities"]["textDocument"]["definition"] == {"linkSupport": True}
    answered = [e for e in fake.entries() if "answered" in e]
    assert answered == [{"answered": "cfg-1", "result": [None, None]}]
    assert [e["method"] for e in fake.entries() if "method" in e] == [
        "initialize",
        "initialized",
        "textDocument/didOpen",
        "textDocument/documentSymbol",
        "shutdown",
        "exit",
    ]


# ----------------------------------------------------------- when it fails --


async def test_a_server_that_does_not_answer_is_an_error_not_a_wait(
    serve: Serve, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lsp, "REQUEST_SECONDS", 0.3)
    servers, call = serve("silent")

    found = await call(operation="definition", path="use.py", line=3, symbol="add")

    assert found == f"Error: {sys.executable} did not answer textDocument/definition in 0 s"
    assert servers.running("python"), "it is slow, not gone"


async def test_an_error_from_the_server_is_passed_on(serve: Serve) -> None:
    _, call = serve("errors")

    assert await call(operation="symbols", path="calc.py") == "Error: internal failure"
    assert await call(operation="hover", path="use.py", line=3) == "Error: internal failure"


async def test_a_server_that_died_is_said_and_the_next_call_starts_another(
    serve: Serve, fake: Fake
) -> None:
    servers, call = serve("dies")

    lost = await call(operation="definition", path="use.py", line=3, symbol="add")

    assert lost == f"Error: {sys.executable} stopped"
    assert not servers.running("python")

    again = await call(operation="symbols", path="calc.py")

    assert again.startswith("function add  (line 1)")
    assert len(fake.entries("initialize")) == 2
    assert servers.running("python")


async def test_a_server_that_cannot_start_is_an_error(
    serve: Serve, monkeypatch: pytest.MonkeyPatch, code: Path
) -> None:
    monkeypatch.setattr(lsp, "START_SECONDS", 0.3)

    crashed, call = serve("crash")
    assert await call(operation="symbols", path="calc.py") == f"Error: {sys.executable} stopped"
    assert not crashed.running("python")

    deaf, call = serve("deaf")
    assert await call(operation="symbols", path="calc.py") == (
        f"Error: {sys.executable} did not answer initialize in 0 s"
    )
    assert not deaf.running("python")

    missing = lsp.Servers(code, {"python": lsp.ServerSpec("python", ("/nowhere/a-server",))}, ENV)
    found = await lsp.make_tool(missing, code).fn(operation="symbols", path="calc.py")
    assert found.startswith("Error: /nowhere/a-server could not be started: ")


async def test_closing_ends_the_server(serve: Serve, fake: Fake) -> None:
    servers, call = serve()
    await call(operation="symbols", path="calc.py")
    process = servers._clients["python"]._proc
    assert process is not None and process.returncode is None

    await servers.close()

    assert process.returncode == 0, "it was asked to leave and did"
    assert not servers.running("python")
    assert [e["method"] for e in fake.entries() if "method" in e][-2:] == ["shutdown", "exit"]
    await servers.close()


async def test_a_server_that_will_not_leave_is_ended(serve: Serve, fake: Fake) -> None:
    servers, call = serve()
    await call(operation="symbols", path="calc.py")
    client = servers._clients["python"]
    process = client._proc
    assert process is not None and client._reader is not None
    # It is no longer listened to, so the goodbye cannot be said.
    client._reader.cancel()
    await asyncio.sleep(0)
    assert not client.alive

    await servers.close()

    assert process.returncode is not None and process.returncode != 0, "ended, not asked"
    assert fake.entries("shutdown") == []


# ----------------------------------------------------------- in a session --


def ask(**arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": "lsp", "args": arguments}))


DEFINITION = {"operation": "definition", "path": "src/calc.py", "line": 1, "symbol": "add"}


async def test_the_first_call_for_a_language_asks_and_later_ones_do_not(
    project: Path, fake: Fake
) -> None:
    host = RecordingHost()
    session = await Session.create(
        cwd=project, host=host, model="demo:coder", settings=fake.settings()
    )
    assert "lsp" in session._tool_names

    await session.prompt(ask(**DEFINITION))

    (request,) = host.requests
    assert request.view.tool == "lsp"
    assert request.reason == "starts a language server in this project"
    (view,) = host.by_tool("lsp")
    assert view.status == "completed"
    assert view.title == "LSP(definition add in src/calc.py:1)"
    assert "1 definition:\nsrc/calc.py:1: def add(a, b):" in host.text

    await session.prompt(ask(operation="symbols", path="src/calc.py"))

    assert len(host.requests) == 1, "a server that runs is only read from"
    assert len(host.by_tool("lsp")) == 2
    assert "function add  (line 1)" in host.text
    await session.close()


async def test_a_declined_server_is_not_started(project: Path, fake: Fake) -> None:
    host = RecordingHost(answer="reject_once")
    session = await Session.create(
        cwd=project, host=host, model="demo:coder", settings=fake.settings()
    )

    result = await session.prompt(ask(**DEFINITION))

    (view,) = host.by_tool("lsp")
    assert view.status == "failed"
    assert view.summary == "Declined"
    assert result.stop_reason == "cancelled"
    assert session.servers is not None and not session.servers.running("python")
    assert fake.entries() == [], "the program was never run"
    await session.close()


async def test_auto_mode_starts_the_server_without_asking(project: Path, fake: Fake) -> None:
    host = RecordingHost()
    session = await Session.create(
        cwd=project, host=host, model="demo:coder", mode="auto", settings=fake.settings()
    )

    await session.prompt(ask(**DEFINITION))

    assert host.requests == []
    assert host.by_tool("lsp")[0].status == "completed"
    await session.close()


async def test_with_language_servers_off_there_is_no_tool(project: Path) -> None:
    session = await Session.create(
        cwd=project,
        host=RecordingHost(),
        model="demo:coder",
        settings=Settings(lsp={"enabled": False}),
    )

    assert "lsp" not in session._tool_names
    assert session.servers is None
    await session.close()


async def test_closing_the_session_stops_its_servers(project: Path, fake: Fake) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto", settings=fake.settings()
    )
    await session.prompt(ask(**DEFINITION))
    assert session.servers is not None and session.servers.running("python")
    process = session.servers._clients["python"]._proc
    assert process is not None

    await session.close()

    assert process.returncode is not None
    assert fake.entries("exit") != []


# ------------------------------------------------------------ a real server --


@pytest.mark.skipif(
    shutil.which("pyright-langserver") is None, reason="pyright-langserver is not installed"
)
async def test_pyright_answers_about_a_real_project(tmp_path: Path) -> None:
    root = tmp_path / "typed"
    root.mkdir()
    (root / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    (root / "use.py").write_text(
        "from calc import add\n\nvalue = add(1, 2)\nwrong: str = add(3, 4)\n", encoding="utf-8"
    )
    spec = lsp.ServerSpec("python", ("pyright-langserver", "--stdio"))
    servers = lsp.Servers(root, {"python": spec}, command_environment())
    call = lsp.make_tool(servers, root).fn
    try:
        definition = await call(operation="definition", path="use.py", line=3, symbol="add")
        references = await call(operation="references", path="calc.py", line=1, symbol="add")
        problems = await call(operation="diagnostics", path="use.py")
    finally:
        await servers.close()

    assert definition == "1 definition:\ncalc.py:1: def add(a: int, b: int) -> int:"
    assert references.splitlines()[0] == "4 references:"
    assert set(references.splitlines()[1:]) == {
        "use.py:1: from calc import add",
        "use.py:3: value = add(1, 2)",
        "use.py:4: wrong: str = add(3, 4)",
        "calc.py:1: def add(a: int, b: int) -> int:",
    }
    assert problems.startswith("1 problem in use.py:\nuse.py:4:14 error: ")
    assert "[Pyright reportAssignmentType]" in problems
