# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``/mcp``: servers listed, added, signed in to in the browser and removed.

The servers are real ones on this machine. A program is started over its
standard input and output. An address is an MCP server over HTTP behind a
gate that lets every request through, asks for one fixed token, or asks for
a sign-in: the gate then also plays the authorization server, so discovery,
registration, the browser's visit, the callback to this machine and the
exchange for tokens all travel as they would with a real one. The browser is
the only part that is stood in for: it follows the address it is given.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.client
import json
import os
import secrets
import shlex
import socket
import stat
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode

import pytest

from conftest import RecordingHost, Wire, say
from locus_code.engine import mcpservers
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.views import Question

uvicorn = pytest.importorskip("uvicorn")
pytest.importorskip("mcp")

PROGRAM = '''
try:
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # the 1.x name
    from mcp.server.fastmcp import FastMCP as Server

server = Server("notes")


@server.tool()
def shout(text: str) -> str:
    """Return the text in capitals."""
    return text.upper()


server.run()
'''

TOKEN = "tk-" + "0123456789abcdef" * 2


# ------------------------------------------------------------ the servers --


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _mcp_app(port: int) -> Any:
    try:
        from mcp.server.mcpserver import MCPServer

        server: Any = MCPServer("gated")
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

        server = FastMCP("gated", host="127.0.0.1", port=port)

    @server.tool()
    def whisper(text: str) -> str:
        """Return the text in lower case."""
        return text.lower()

    return server.streamable_http_app()


class Authority:
    """A made-up authorization server: registers clients, gives codes and tokens, checks PKCE."""

    def __init__(self, origin: str) -> None:
        self.origin = origin
        self.issuer = f"{origin}/auth"
        self.clients: dict[str, dict[str, Any]] = {}
        self.codes: dict[str, dict[str, str]] = {}
        self.access: set[str] = set()
        self.refresh: set[str] = set()
        self.visits = 0
        #: Whether a client may register itself. Some servers take only clients they know.
        self.registers = True

    def resource(self) -> dict[str, Any]:
        return {"resource": f"{self.origin}/mcp", "authorization_servers": [self.issuer]}

    def metadata(self) -> dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/authorize",
            "token_endpoint": f"{self.issuer}/token",
            "registration_endpoint": f"{self.issuer}/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
        }

    def register(self, body: dict[str, Any]) -> dict[str, Any]:
        client_id = f"client-{len(self.clients) + 1}"
        self.clients[client_id] = {
            "client_id": client_id,
            "redirect_uris": body["redirect_uris"],
            "token_endpoint_auth_method": "none",
            "grant_types": body.get("grant_types", ["authorization_code"]),
            "response_types": ["code"],
            "client_name": body.get("client_name"),
        }
        return self.clients[client_id]

    def authorize(self, query: dict[str, str]) -> str:
        """The person approves: where the browser is sent back to."""
        self.visits += 1
        assert query["client_id"] in self.clients
        assert query["redirect_uri"] in self.clients[query["client_id"]]["redirect_uris"]
        assert query["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(16)
        self.codes[code] = query
        back = {"code": code, **({"state": query["state"]} if "state" in query else {})}
        return f"{query['redirect_uri']}?{urlencode(back)}"

    def token(self, form: dict[str, str]) -> tuple[int, dict[str, Any]]:
        if form.get("grant_type") == "authorization_code":
            pending = self.codes.pop(form.get("code", ""), None)
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if pending is None or challenge != pending["code_challenge"]:
                return 400, {"error": "invalid_grant"}
        elif form.get("grant_type") == "refresh_token":
            if form.get("refresh_token") not in self.refresh:
                return 400, {"error": "invalid_grant"}
            self.refresh.discard(form["refresh_token"])
        else:
            return 400, {"error": "unsupported_grant_type"}
        access, renew = f"at-{secrets.token_urlsafe(18)}", f"rt-{secrets.token_urlsafe(18)}"
        self.access.add(access)
        self.refresh.add(renew)
        return 200, {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": 3600,
            "refresh_token": renew,
        }

    def forget_everybody(self) -> None:
        """Every sign-in it gave is withdrawn: nothing stored renews any more."""
        self.access.clear()
        self.refresh.clear()


async def _body(receive: Any) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body"):
            return body


async def _answer(send: Any, status: int, payload: Any, *headers: tuple[bytes, bytes]) -> None:
    data = json.dumps(payload).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(data)).encode()),
                *headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": data})


class Gate:
    """The MCP app behind a door: ``open``, one fixed ``token``, or a ``sign-in``."""

    def __init__(self, app: Any, how: str, authority: Authority) -> None:
        self.app, self.how, self.authority = app, how, authority

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or self.how == "open":
            await self.app(scope, receive, send)
            return
        path, authority = scope["path"], self.authority
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        if self.how == "token":
            if headers.get("authorization") == f"Bearer {TOKEN}":
                await self.app(scope, receive, send)
            else:
                await _answer(send, 401, {"error": "unauthorized"})
            return
        if path == "/.well-known/oauth-protected-resource/mcp":
            await _answer(send, 200, authority.resource())
        elif path == "/.well-known/oauth-authorization-server/auth":
            await _answer(send, 200, authority.metadata())
        elif path.startswith("/.well-known/") or (
            path == "/auth/register" and not authority.registers
        ):
            await _answer(send, 404, {"error": "not_found"})
        elif path == "/auth/register":
            await _answer(send, 201, authority.register(json.loads(await _body(receive) or b"{}")))
        elif path == "/auth/authorize":
            query = {k: v[0] for k, v in parse_qs(scope["query_string"].decode()).items()}
            back = authority.authorize(query)
            await _answer(send, 302, {}, (b"location", back.encode()))
        elif path == "/auth/token":
            form = {k: v[0] for k, v in parse_qs((await _body(receive)).decode()).items()}
            await _answer(send, *authority.token(form))
        elif headers.get("authorization", "").removeprefix("Bearer ") in authority.access:
            await self.app(scope, receive, send)
        else:
            where = f"{authority.origin}/.well-known/oauth-protected-resource/mcp"
            challenge = f'Bearer resource_metadata="{where}"'.encode()
            await _answer(send, 401, {"error": "unauthorized"}, (b"www-authenticate", challenge))


class Served:
    """One MCP server over HTTP on this machine, on a thread of its own."""

    def __init__(self, how: str) -> None:
        self.port = _free_port()
        self.origin = f"http://127.0.0.1:{self.port}"
        self.url = f"{self.origin}/mcp"
        self.authority = Authority(self.origin)
        config = uvicorn.Config(
            Gate(_mcp_app(self.port), how, self.authority),
            host="127.0.0.1",
            port=self.port,
            log_level="critical",
            lifespan="on",
            timeout_graceful_shutdown=0,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 10
        while not self._server.started:
            assert time.monotonic() < deadline, "the MCP server did not start"
            time.sleep(0.02)

    def stop(self) -> None:
        self._server.should_exit = True
        self._server.force_exit = True
        self._thread.join(timeout=10)


def _served(how: str) -> Iterator[Served]:
    server = Served(how)
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="module")
def open_server() -> Iterator[Served]:
    yield from _served("open")


@pytest.fixture(scope="module")
def keyed_server() -> Iterator[Served]:
    yield from _served("token")


@pytest.fixture
def gated_server() -> Iterator[Served]:
    yield from _served("sign-in")


# ------------------------------------------------------- the person's side --


class AskingHost(RecordingHost):
    """A host that answers questions in order and can hide what is typed."""

    can_secret = True

    def __init__(self, *answers: str | None) -> None:
        super().__init__()
        self.script = list(answers)

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        self.questions.append(questions)
        answer = self.script.pop(0)
        return None if answer is None else [answer]

    def asked(self) -> list[Question]:
        return [questions[0] for questions in self.questions]

    def said(self) -> str:
        return json.dumps(self.notices)


class Unattended(RecordingHost):
    """A host with nobody at it: a script, or ``locus -p``."""

    can_ask = False


class Browser:
    """Stands in for the browser: follows the address it is given, as a person approving would."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.opened: list[str] = []
        monkeypatch.setattr(webbrowser, "open", self.open)

    def open(self, url: str) -> bool:
        self.opened.append(url)

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args: Any, **kwargs: Any) -> None:
                return None

        try:
            urllib.request.build_opener(Stay).open(url, timeout=10)
        except urllib.error.HTTPError as sent_back:
            # Back to this machine, where the session waits for the answer.
            with urllib.request.urlopen(sent_back.headers["Location"], timeout=10) as landed:
                landed.read()
        return True


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> Browser:
    return Browser(monkeypatch)


@pytest.fixture
def program(tmp_path: Path) -> str:
    """The command line of an MCP server that is a program, as a person would type it."""
    script = tmp_path / "notes_server.py"
    script.write_text(PROGRAM, encoding="utf-8")
    words = [sys.executable, str(script)]
    return " ".join(f'"{word}"' for word in words) if os.name == "nt" else shlex.join(words)


def user_servers(home: Path) -> dict[str, Any]:
    return json.loads((home / "settings.json").read_text(encoding="utf-8")).get("mcpServers", {})


async def started(project: Path, host: RecordingHost) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder")


def lines(host: RecordingHost) -> list[str]:
    """The last list of servers the host was shown, a line each."""
    return next(d for _, title, d in reversed(host.notices) if title == "MCP servers").split("\n")


EVERY = "For you, in every project"


# ------------------------------------------------------------------ adding --


async def test_mcp_adds_a_program_tries_it_and_its_tools_join_the_session(
    project: Path, home: Path, program: str
) -> None:
    host = AskingHost("notes", "A program on this machine", program, "None", EVERY)
    session = await started(project, host)
    try:
        assert "mcp" in {c.name for c in session.command_infos()}
        await session.prompt(say("/mcp add"))
        tools = session.status()["tools"]
        await session.prompt(say("/mcp list"))
    finally:
        await session.close()

    assert [q.header for q in host.asked()] == [
        "Name",
        "Server",
        "Command",
        "Environment",
        "Kept in",
    ]
    assert "mcp__notes__shout" in tools, "the server's tools are the session's at once"
    assert user_servers(home)["notes"]["args"][-1].endswith("notes_server.py")
    added = next(n for n in host.notices if n[1].startswith("Added notes"))
    assert added[1] == "Added notes: 1 tool" and "settings.json" in added[2]
    assert lines(host)[0].startswith("notes: connected, 1 tool · ")
    assert lines(host)[0].endswith("your settings")


async def test_what_a_program_needs_is_asked_for_hidden_and_kept_out_of_a_shared_file(
    project: Path, home: Path, program: str
) -> None:
    trust(project)
    host = AskingHost(
        "notes", "A program on this machine", program, "NOTES_DIR NOTES_KEY", "./notes", TOKEN,
        "For you, in this project",
    )  # fmt: skip
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    asked = host.asked()
    assert [q.secret for q in asked] == [False, False, False, False, True, True, False]
    assert [q.header for q in asked[4:6]] == ["NOTES_DIR", "NOTES_KEY"]
    offered = [option["label"] for option in asked[-1].options]
    assert offered == [EVERY, "For you, in this project"], "no token in a file the team shares"
    written = (project / ".locus" / "settings.local.json").read_text(encoding="utf-8")
    entry = json.loads(written)["mcpServers"]["notes"]
    # The entry names what was typed and holds none of it.
    assert "env" not in entry and entry["kept"] == {"env": ["NOTES_DIR", "NOTES_KEY"]}
    assert TOKEN not in written and "./notes" not in written
    filled = mcpservers.mcpfiles.filled("notes", entry)
    assert filled["env"] == {"NOTES_DIR": "./notes", "NOTES_KEY": TOKEN}
    assert TOKEN not in host.said() and not (home / "settings.json").exists()


async def test_an_address_that_answers_is_added_without_another_question(
    project: Path, home: Path, open_server: Served
) -> None:
    host = AskingHost("open", "An address", open_server.url, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        tools = session.status()["tools"]
    finally:
        await session.close()

    assert [q.header for q in host.asked()] == ["Name", "Server", "URL", "Kept in"]
    assert user_servers(home) == {"open": {"url": open_server.url}}
    assert "mcp__open__whisper" in tools
    assert len(host.asked()[-1].options) == 3, "nothing secret in it: the team's file is offered"


async def test_a_name_and_an_address_on_the_line_are_not_asked_for_again(
    project: Path, home: Path, open_server: Served
) -> None:
    host = AskingHost(EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say(f"/mcp add open {open_server.url}"))
    finally:
        await session.close()

    assert [q.header for q in host.asked()] == ["Kept in"]
    assert user_servers(home) == {"open": {"url": open_server.url}}


async def test_an_address_that_wants_a_token_is_sent_the_one_that_is_pasted(
    project: Path, home: Path, keyed_server: Served
) -> None:
    host = AskingHost("keyed", "An address", keyed_server.url, "With a token", TOKEN, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        tools = session.status()["tools"]
    finally:
        await session.close()

    asked = host.asked()
    assert [q.header for q in asked] == ["Name", "Server", "URL", "Sign-in", "Token", "Kept in"]
    assert asked[4].secret and not asked[3].secret
    entry = user_servers(home)["keyed"]
    assert entry == {"url": keyed_server.url, "kept": {"headers": ["Authorization"]}}
    assert "mcp__keyed__whisper" in tools
    # No settings file holds the token: it is beside the sign-ins, closed.
    assert TOKEN not in (home / "settings.json").read_text(encoding="utf-8")
    assert not (project / ".locus").exists()
    kept = mcpservers.mcpfiles.kept_file("keyed", entry)
    assert kept.parent == home / "mcp-tokens" and TOKEN in kept.read_text(encoding="utf-8")
    assert [path.name for path in kept.parent.iterdir()] == [kept.name]
    if os.name == "posix":
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600
        assert stat.S_IMODE(kept.parent.stat().st_mode) == 0o700
    assert TOKEN not in host.said() and TOKEN not in json.dumps([q.as_dict() for q in asked])
    assert "kept apart" in host.notices[-1][2]

    # A session that starts later is sent the token as well.
    later = RecordingHost()
    second = await started(project, later)
    try:
        status = second.status()
    finally:
        await second.close()
    assert "mcp__keyed__whisper" in status["tools"] and not status["problems"]


async def test_signing_out_and_removing_forget_a_token_that_was_pasted(
    project: Path, home: Path, keyed_server: Served
) -> None:
    host = AskingHost("keyed", "An address", keyed_server.url, "With a token", TOKEN, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        await session.prompt(say("/mcp logout keyed"))
        signed_out, after = host.notices[-1], session.status()
        host.script.extend(["Replace it", "With a token", TOKEN, EVERY])
        await session.prompt(say(f"/mcp add keyed {keyed_server.url}"))
        again = session.status()["tools"]
        await session.prompt(say("/mcp remove keyed"))
    finally:
        await session.close()

    assert signed_out[1] == "Signed out of keyed: the token kept for it was removed"
    assert after["problems"] == [
        "mcpServers.keyed: the value of Authorization is not kept on this machine: "
        "add the server again with /mcp add keyed"
    ]
    assert "mcp__keyed__whisper" not in after["tools"] and "mcp__keyed__whisper" in again
    assert "keyed" not in user_servers(home)
    assert not list((home / "mcp-tokens").iterdir())


async def test_a_server_the_team_shares_stays_in_its_file_when_a_token_is_typed_for_it(
    project: Path, home: Path, keyed_server: Served
) -> None:
    trust(project)
    shared = {"url": keyed_server.url, "kept": {"headers": ["Authorization"]}}
    team = mcpservers.add(project, mcpservers.PROJECT, "keyed", shared)
    line = f"/mcp add keyed {keyed_server.url}"
    # The place the team shares is not offered, and is not taken when it is typed.
    host = AskingHost("Replace it", "With a token", TOKEN, "project")
    session = await started(project, host)
    try:
        before = session.status()
        await session.prompt(say(line))
        typed, places = host.notices[-1], host.asked()[-1]
        host.script.extend(["Replace it", "With a token", TOKEN, "For you, in this project"])
        await session.prompt(say(line))
        after = session.status()
    finally:
        await session.close()

    # A teammate who was never asked for the token is told what is missing.
    assert before["problems"] == [
        "mcpServers.keyed: the value of Authorization is not kept on this machine: "
        "add the server again with /mcp add keyed"
    ]
    assert [option["label"] for option in places.options] == [EVERY, "For you, in this project"]
    assert typed[1] == "Nothing was changed"
    assert "mcp__keyed__whisper" in after["tools"] and not after["problems"]
    assert json.loads(team.read_text(encoding="utf-8")) == {"mcpServers": {"keyed": shared}}
    assert "left as they are" in host.notices[-1][2]
    for file in (team, team.with_name("settings.local.json")):
        assert TOKEN not in file.read_text(encoding="utf-8")


def test_what_was_typed_belongs_to_the_address_or_the_command_it_was_typed_for(
    project: Path, home: Path
) -> None:
    files = mcpservers.mcpfiles
    typed = mcpservers.address_spec("https://mcp.example.com/mcp", {"Authorization": TOKEN})
    mcpservers.store(project, mcpservers.USER, "tracker", typed)
    entry = user_servers(home)["tracker"]
    assert files.filled("tracker", entry)["headers"] == {"Authorization": TOKEN}
    assert files.has("tracker", entry)

    # An entry of the same name that leads elsewhere is not given it.
    elsewhere = {**entry, "url": "https://other.example.com/mcp"}
    with pytest.raises(ValueError, match="the value of Authorization is not kept"):
        files.filled("tracker", elsewhere)
    assert not files.has("tracker", elsewhere)
    with pytest.raises(ValueError, match="is not kept on this machine"):
        mcpservers.client_for("tracker", elsewhere)
    program = {"command": "notes", "args": ["--serve"], "kept": {"env": ["NOTES_KEY"]}}
    assert files.kept_file("notes", program) != files.kept_file("notes", {"command": "notes"})

    # A value a person wrote into the entry by hand is used as it is.
    by_hand = {"url": "https://mcp.example.com/mcp", "headers": {"X-Key": "written-by-hand"}}
    assert files.filled("tracker", by_hand) is by_hand
    assert files.apart(by_hand) == (
        {"url": "https://mcp.example.com/mcp", "kept": {"headers": ["X-Key"]}},
        {"headers": {"X-Key": "written-by-hand"}},
    )

    # Replaced by an entry that leads elsewhere: what the earlier one had is forgotten,
    # and what a server of that name has in another project is not.
    other = {"url": "https://third.example.com/mcp", "kept": {"headers": ["Authorization"]}}
    files.keep("tracker", other, {"headers": {"Authorization": "tk-of-another-project"}})
    moved = mcpservers.address_spec("https://other.example.com/mcp", {"Authorization": "tk-new"})
    mcpservers.store(project, mcpservers.USER, "tracker", moved)
    mcpservers.replaced("tracker", entry, files.apart(moved)[0])
    left = sorted(path.name for path in (home / "mcp-tokens").iterdir())
    assert left == sorted(files.kept_file("tracker", spec).name for spec in (moved, other))

    # Replaced by a token, a sign-in made in the browser is forgotten as well.
    signed = {"url": "https://other.example.com/mcp", "oauth": True}
    mcpservers.token_file("tracker", signed["url"]).write_text("{}", encoding="utf-8")
    mcpservers.replaced("tracker", signed, files.apart(moved)[0])
    assert not mcpservers.token_file("tracker", signed["url"]).exists()
    assert files.kept_file("tracker", moved).exists()


ODD = ["../../project/escape", "..\\..\\escape", "/tmp/escape", "C:\\escape"]


@pytest.mark.parametrize("name", ODD)
async def test_a_name_written_by_hand_never_becomes_part_of_a_path(
    project: Path, home: Path, browser: Browser, name: str
) -> None:
    trust(project)
    files = mcpservers.mcpfiles
    url = "https://mcp.example.com/mcp"
    signed, typed = {"url": url, "oauth": True}, {"url": url, "kept": {"headers": ["X-Key"]}}
    settings = project / ".locus" / "settings.json"
    settings.parent.mkdir(exist_ok=True)
    settings.write_text(json.dumps({"mcpServers": {name: signed}}), encoding="utf-8")
    mode = stat.S_IMODE(project.stat().st_mode)
    before = sorted(str(path) for path in project.rglob("*"))

    # No path is built from it: for a sign-in, or for a value that was typed.
    for refused in (
        lambda: mcpservers.token_file(name, url),
        lambda: mcpservers.sign_in(name, signed),
        lambda: files.kept_file(name, typed),
        lambda: files.keep(name, typed, {"headers": {"X-Key": TOKEN}}),
        lambda: files.filled(name, typed),
        lambda: mcpservers.client_for(name, typed),
        lambda: mcpservers.store(project, mcpservers.USER, name, signed),
    ):
        with pytest.raises(ValueError):
            refused()
    assert not mcpservers.signed_in(name, signed) and not files.has(name, typed)
    assert not mcpservers.sign_out(name, signed) and not files.forget(name, typed)
    assert mcpservers.needs_rename(name, signed) == mcpservers.needs_rename(name, typed)
    assert mcpservers.needs_rename(name, typed) == files.RENAME

    host = AskingHost()
    session = await started(project, host)
    try:
        problems = session.status()["problems"]
        await session.prompt(say(f"/mcp login {name}"))
        said = host.notices[-1]
        await session.prompt(say("/mcp list"))
        listed = lines(host)
        settings.write_text(json.dumps({"mcpServers": {name: typed}}), encoding="utf-8")
        await session.prompt(say("/mcp reconnect"))
        again = session.status()["problems"]
    finally:
        await session.close()

    assert problems == again == [f"mcpServers.{name}: {files.RENAME}"]
    assert said[1] == f"{name} cannot be signed in to" and "Rename the entry" in said[2]
    assert listed[0].startswith(f"{name}: its name cannot name a file")
    assert not browser.opened
    # Nothing was written for it, in the project or beside it, and the project's
    # folder is as open as it was.
    assert sorted(str(path) for path in project.rglob("*")) == before
    assert not list(project.parent.rglob("*escape*")) and not (home / "mcp-tokens").exists()
    assert stat.S_IMODE(project.stat().st_mode) == mode


async def test_a_name_no_file_is_named_after_still_connects_when_it_needs_none(
    project: Path, home: Path, open_server: Served
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"mcpServers": {"team.search": {"url": open_server.url}}}), encoding="utf-8"
    )
    assert mcpservers.needs_rename("team.search", {"url": open_server.url}) == ""
    host = RecordingHost()
    session = await started(project, host)
    try:
        status = session.status()
        await session.prompt(say("/mcp remove team.search"))
    finally:
        await session.close()

    assert "mcp__team.search__whisper" in status["tools"] and not status["problems"]
    assert host.notices[-1][1] == "Removed team.search" and not user_servers(home)


async def test_signing_out_of_a_program_is_refused_and_keeps_what_was_typed_for_it(
    project: Path, home: Path, program: str
) -> None:
    host = AskingHost("notes", "A program on this machine", program, "NOTES_KEY", TOKEN, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        await session.prompt(say("/mcp logout notes"))
        tools = session.status()["tools"]
    finally:
        await session.close()

    assert host.notices[-1][1] == "notes is a program on this machine"
    assert "/mcp remove notes" in host.notices[-1][2] and "mcp__notes__shout" in tools
    kept = mcpservers.mcpfiles.kept_file("notes", user_servers(home)["notes"])
    assert TOKEN in kept.read_text(encoding="utf-8")


@pytest.mark.parametrize("elsewhere", [False, True])
async def test_beside_a_team_s_entry_the_notice_says_which_entry_is_in_force(
    project: Path, home: Path, keyed_server: Served, open_server: Served, elsewhere: bool
) -> None:
    trust(project)
    # The team's entry: the same address as the one that is added, or another.
    theirs = open_server.url if elsewhere else keyed_server.url
    shared = {"url": theirs, "kept": {"headers": ["Authorization"]}}
    team = mcpservers.add(project, mcpservers.PROJECT, "keyed", shared)
    host = AskingHost("Replace it", "With a token", TOKEN, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say(f"/mcp add keyed {keyed_server.url}"))
        status = session.status()
    finally:
        await session.close()

    said = host.notices[-1][2]
    assert json.loads(team.read_text(encoding="utf-8")) == {"mcpServers": {"keyed": shared}}
    assert "left as they are" in said and "Their entry is the one in force" in said
    if elsewhere:
        # Theirs leads elsewhere, and is not given what was typed for this address.
        assert "keep yours for this project to use it here" in said
        assert status["problems"] == [
            "mcpServers.keyed: the value of Authorization is not kept on this machine: "
            "add the server again with /mcp add keyed"
        ]
    else:
        assert "and it uses what you typed" in said and "keep yours" not in said
        assert "mcp__keyed__whisper" in status["tools"] and not status["problems"]


@pytest.mark.skipif(os.name != "posix", reason="links as macOS and Linux have them")
async def test_an_earlier_entry_that_cannot_be_taken_out_is_said_and_the_new_one_is_added(
    project: Path, home: Path, tmp_path: Path, program: str
) -> None:
    trust(project)
    # The earlier entry is in the person's file for this project, which is a link.
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps({"mcpServers": {"notes": {"command": "old"}}}))
    (project / ".locus").mkdir(exist_ok=True)
    (project / ".locus" / "settings.local.json").symlink_to(elsewhere)
    host = AskingHost("Replace it", "None", EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say(f"/mcp add notes {program}"))
    finally:
        await session.close()

    severity, title, said = host.notices[-1]
    assert severity == "info" and title.startswith("Added notes")
    assert "The earlier entry is still in" in said and "not written through a link" in said
    assert "command" in user_servers(home)["notes"]
    assert json.loads(elsewhere.read_text())["mcpServers"] == {"notes": {"command": "old"}}


async def test_a_token_that_cannot_be_kept_closed_is_not_kept_and_that_is_said(
    project: Path, home: Path, keyed_server: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcpservers.mcpfiles, "closed_to_others", lambda path: False)
    host = AskingHost("keyed", "An address", keyed_server.url, "With a token", TOKEN, EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    severity, title, why = host.notices[-1]
    assert (severity, title) == ("warning", "keyed was not added")
    assert "could not be closed to the other accounts of this machine" in why
    assert not (home / "settings.json").exists()
    assert not list((home / "mcp-tokens").iterdir())

    # The same for what a sign-in in the browser returns.
    store = mcpservers._store(mcpservers.token_file("gated", "https://a.example/mcp"))
    with pytest.raises(OSError, match="could not be closed"):
        store._write({"tokens": {"access_token": "at-made-up"}})
    assert not list((home / "mcp-tokens").iterdir())


async def test_an_address_that_is_not_https_is_asked_about_before_a_sign_in_in_the_browser(
    project: Path, home: Path, browser: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcpservers, "probe", lambda url, headers=None: (mcpservers.SIGN_IN, ""))
    host = AskingHost("far", "An address", "http://mcp.example.com/mcp", "In the browser", "Cancel")
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    asked = host.asked()
    assert [q.header for q in asked] == ["Name", "Server", "URL", "Sign-in", "Not HTTPS"]
    assert "travel unprotected" in asked[-1].question
    assert host.notices[-1][1] == "Nothing was changed"
    assert not browser.opened and not (home / "settings.json").exists()


async def test_adding_can_be_left_at_any_question_and_nothing_is_stored(
    project: Path, home: Path, keyed_server: Served
) -> None:
    host = AskingHost(
        None,
        "notes", None,
        "keyed", "An address", keyed_server.url, None,
        "keyed", "An address", keyed_server.url, "With a token", "a-wrong-token-000000", "Cancel",
    )  # fmt: skip
    session = await started(project, host)
    try:
        for _ in range(4):
            await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    assert [title for _, title, _ in host.notices] == ["Nothing was changed"] * 4
    assert not (home / "settings.json").exists()
    assert "could not be connected" in host.asked()[-1].question


async def test_a_name_that_is_taken_is_replaced_only_on_request(
    project: Path, home: Path, program: str, open_server: Served
) -> None:
    mcpservers.add(project, mcpservers.USER, "notes", {"url": open_server.url})
    host = AskingHost(
        "not a name", "notes", "Cancel",
        "notes", "Replace it", "A program on this machine", program, "None", EVERY,
    )  # fmt: skip
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        kept = user_servers(home)
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    assert host.notices[0][:2] == ("warning", mcpservers.valid_name("not a name"))
    assert kept == {"notes": {"url": open_server.url}}
    assert "command" in user_servers(home)["notes"] and "url" not in user_servers(home)["notes"]


# ------------------------------------------------ a sign-in in the browser --


async def test_an_address_that_asks_for_a_sign_in_is_signed_in_to_in_the_browser(
    project: Path, home: Path, gated_server: Served, browser: Browser
) -> None:
    host = AskingHost("gated", "An address", gated_server.url, "In the browser", EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        tools = session.status()["tools"]
    finally:
        await session.close()

    assert [q.header for q in host.asked()] == ["Name", "Server", "URL", "Sign-in", "Kept in"]
    assert user_servers(home) == {"gated": {"url": gated_server.url, "oauth": True}}
    assert "mcp__gated__whisper" in tools
    # The person was told where to sign in, and the browser went there once.
    told = next(n for n in host.notices if n[1] == "Sign in to gated in the browser")
    assert len(browser.opened) == 1 and browser.opened[0] in told[2]
    assert browser.opened[0].startswith(f"{gated_server.origin}/auth/authorize?")
    (client,) = gated_server.authority.clients.values()
    assert client["client_name"] == "Locus Code"
    assert client["redirect_uris"][0].startswith("http://127.0.0.1:")
    # What came back is kept for its owner only, and is in no message.
    (kept,) = (home / "mcp-tokens").glob("gated-*.json")
    held = json.loads(kept.read_text(encoding="utf-8"))["tokens"]
    assert held["access_token"] in gated_server.authority.access
    if os.name == "posix":
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert held["access_token"] not in host.said() and held["refresh_token"] not in host.said()


async def test_a_session_uses_the_stored_sign_in_and_never_opens_a_browser_by_itself(
    project: Path, home: Path, gated_server: Served, browser: Browser
) -> None:
    first = AskingHost("gated", "An address", gated_server.url, "In the browser", EVERY)
    session = await started(project, first)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()
    assert len(browser.opened) == 1, (first.notices, [q.question for q in first.asked()])

    # The next session connects with what was stored.
    host = AskingHost()
    session = await started(project, host)
    try:
        again = session.status()
    finally:
        await session.close()
    assert "mcp__gated__whisper" in again["tools"] and not again["problems"]
    assert len(browser.opened) == 1 and gated_server.authority.visits == 1

    # The server withdraws the sign-in: the session says so, and waits to be asked.
    gated_server.authority.forget_everybody()
    session = await started(project, host)
    try:
        waiting = session.status()
        await session.prompt(say("/mcp list"))
        listed = lines(host)
        await session.prompt(say("/mcp login gated"))
        back = session.status()
    finally:
        await session.close()
    assert waiting["problems"] == [mcpservers.needs_sign_in("gated")]
    assert "mcp__gated__whisper" not in waiting["tools"]
    assert listed[0].startswith("gated: needs a sign-in in the browser: /mcp login gated · ")
    assert len(browser.opened) == 2, "only /mcp login opened it again"
    assert "mcp__gated__whisper" in back["tools"] and not back["problems"]
    assert host.notices[-1][1] == "Signed in to gated: 1 tool"


async def test_signing_out_forgets_the_sign_in_and_login_adds_it_to_an_entry_without_one(
    project: Path, home: Path, gated_server: Served, browser: Browser
) -> None:
    # Written by hand, without the line that says how it is signed in to.
    mcpservers.add(project, mcpservers.USER, "gated", {"url": gated_server.url})
    host = AskingHost()
    session = await started(project, host)
    try:
        before = session.status()
        await session.prompt(say("/mcp login gated"))
        tools = session.status()["tools"]
        await session.prompt(say("/mcp logout gated"))
        after = session.status()
        await session.prompt(say("/mcp logout gated"))
    finally:
        await session.close()

    assert any("could not connect" in problem for problem in before["problems"])
    assert "mcp__gated__whisper" in tools
    assert user_servers(home)["gated"] == {"url": gated_server.url, "oauth": True}
    assert not list((home / "mcp-tokens").glob("*.json"))
    assert after["problems"] == [mcpservers.needs_sign_in("gated")]
    assert "mcp__gated__whisper" not in after["tools"]
    assert host.notices[-1][1] == "Nothing to sign out of"


async def test_esc_stops_a_login_that_waits_for_the_browser_and_the_list_says_so(
    project: Path,
    home: Path,
    gated_server: Served,
    browser: Browser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = AskingHost("gated", "An address", gated_server.url, "In the browser", EVERY)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        assert mcpservers.signed_in("gated", {"url": gated_server.url})

        # Signing in again, with nobody finishing it in the browser.
        opened: list[str] = []
        monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or False)
        turn = asyncio.create_task(session.prompt(say("/mcp login gated")))
        for _ in range(500):
            if opened:
                break
            await asyncio.sleep(0.02)
        assert opened and not turn.done()

        started_at = time.monotonic()
        session.cancel()  # Esc
        result = await asyncio.wait_for(turn, 10)
        assert time.monotonic() - started_at < 5
        await session.prompt(say("/mcp list"))
        listed = lines(host)
        # The session goes on, and can sign in again.
        monkeypatch.setattr(webbrowser, "open", browser.open)
        await session.prompt(say("/mcp login gated"))
        tools = session.status()["tools"]
    finally:
        await session.close()

    assert result.stop_reason == "end_turn" and result.error is None
    titles = [title for _, title, _ in host.notices]
    assert "The sign-in to gated was stopped" in titles
    assert listed[0].startswith("gated: needs a sign-in in the browser: /mcp login gated · ")
    assert titles[-1] == "Signed in to gated: 1 tool" and "mcp__gated__whisper" in tools
    assert len(list((home / "mcp-tokens").glob("*.json"))) == 1


async def test_a_server_that_registers_no_new_client_is_said_in_plain_words(
    project: Path, home: Path, gated_server: Served, browser: Browser
) -> None:
    gated_server.authority.registers = False
    host = AskingHost("gated", "An address", gated_server.url, "In the browser", "Cancel")
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    asked = host.asked()[-1]
    assert asked.header == "Not connected"
    assert "does not let a new program register itself" in asked.question
    assert "Add it with a token it accepts instead" in asked.question
    assert host.notices[-1][1] == "Nothing was changed" and not browser.opened
    assert not (home / "settings.json").exists()
    assert not list((home / "mcp-tokens").glob("*.json"))


async def test_a_sign_in_that_is_not_finished_stores_nothing(
    project: Path, home: Path, gated_server: Served, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda url: False)  # nobody approves
    monkeypatch.setattr(mcpservers, "SIGN_IN_SECONDS", 0.5)
    host = AskingHost("gated", "An address", gated_server.url, "In the browser", "Cancel")
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
    finally:
        await session.close()

    assert host.notices[-1][1] == "Nothing was changed"
    assert not (home / "settings.json").exists()
    assert not list((home / "mcp-tokens").glob("*.json"))


async def test_with_nobody_there_a_server_is_added_from_one_line_and_no_browser_opens(
    project: Path, home: Path, program: str, gated_server: Served, browser: Browser
) -> None:
    host = Unattended()
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp add"))
        await session.prompt(say(f"/mcp add notes {program}"))
        await session.prompt(say(f"/mcp add gated {gated_server.url}"))
        status = session.status()
        await session.prompt(say("/mcp login gated"))
        await session.prompt(say("/mcp"))
    finally:
        await session.close()

    assert host.notices[0][1] == "Say what to add"
    assert set(user_servers(home)) == {"notes", "gated"}
    assert user_servers(home)["gated"] == {"url": gated_server.url, "oauth": True}
    assert "mcp__notes__shout" in status["tools"]
    assert status["problems"] == [mcpservers.needs_sign_in("gated")]
    assert host.notices[-2][1] == "Sign in from the interface"
    assert [line.partition(":")[0] for line in lines(host)] == ["gated", "notes"]
    assert not browser.opened and not host.questions and not gated_server.authority.clients


# ------------------------------------------------ listing, and taking out --


async def test_mcp_alone_offers_the_servers_and_what_can_be_done_with_one(
    project: Path, home: Path, program: str
) -> None:
    mcpservers.add(project, mcpservers.USER, "notes", mcpservers.program_spec(shlex.split(program)))
    host = AskingHost("notes", "Show its tools", "notes", "Remove", None)
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp"))
        await session.prompt(say("/mcp"))
        tools = session.status()["tools"]
        await session.prompt(say("/mcp"))
    finally:
        await session.close()

    first, actions = host.asked()[0], host.asked()[1]
    assert [o["label"] for o in first.options] == ["notes", "Add a server"]
    assert first.options[0]["description"].startswith("connected, 1 tool · ")
    assert [o["label"] for o in actions.options] == ["Show its tools", "Reconnect", "Remove"]
    assert ("info", "notes: 1 tool", "mcp__notes__shout") in host.notices
    assert host.notices[-1][1] == "Removed notes" and "mcp__notes__shout" not in tools
    assert user_servers(home) == {}
    assert host.asked()[-1].question == "No MCP server is set yet."


@pytest.mark.skipif(os.name == "nt", reason="the program's command line is written for a shell")
async def test_a_project_s_server_is_held_back_until_the_folder_is_trusted(
    project: Path, program: str
) -> None:
    mcpservers.add(
        project, mcpservers.PROJECT, "notes", mcpservers.program_spec(shlex.split(program))
    )
    host = AskingHost()
    session = await started(project, host)
    try:
        await session.prompt(say("/mcp list"))
        held = lines(host)
        await session.prompt(say("/trust"))
        await session.prompt(say("/mcp list"))
        await session.prompt(say("/mcp tools notes"))
        await session.prompt(say("/mcp nonsense"))
    finally:
        await session.close()

    assert held == [
        "notes: held back until this folder is trusted: /trust · "
        f"{program} · the project's settings"
    ]
    assert lines(host)[0].startswith("notes: connected, 1 tool · ")
    assert host.notices[-2] == ("info", "notes: 1 tool", "mcp__notes__shout")
    assert host.notices[-1][:2] == ("info", "/mcp") and "/mcp add" in host.notices[-1][2]


# --------------------------------------------------------- what is on disk --


def test_the_entry_in_force_is_the_one_of_the_last_file_that_is_not_held_back(
    project: Path, home: Path
) -> None:
    mcpservers.add(project, mcpservers.USER, "one", {"url": "https://user.example/mcp"})
    mcpservers.add(project, mcpservers.PROJECT, "one", {"url": "https://project.example/mcp"})
    mcpservers.add(project, mcpservers.LOCAL, "two", {"command": "two"})

    held = {s.name: s for s in mcpservers.listed(project, trusted=False)}
    assert (held["one"].place, held["one"].held) == (mcpservers.USER, False)
    assert (held["two"].place, held["two"].held) == (mcpservers.LOCAL, True)
    trusted = {s.name: s for s in mcpservers.listed(project, trusted=True)}
    assert trusted["one"].url == "https://project.example/mcp" and not trusted["two"].held

    mcpservers.remove(trusted["one"])
    left = json.loads((project / ".locus" / "settings.json").read_text(encoding="utf-8"))
    assert "mcpServers" not in left
    assert mcpservers.get(project, "one", trusted=True).place == mcpservers.USER  # type: ignore[union-attr]


def test_a_settings_file_that_cannot_be_read_is_never_written_over(
    project: Path, home: Path
) -> None:
    (home / "settings.json").write_text('{"model": "demo:coder", ', encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        mcpservers.add(project, mcpservers.USER, "notes", {"command": "notes"})
    assert (home / "settings.json").read_text(encoding="utf-8") == '{"model": "demo:coder", '

    (home / "settings.json").write_text('{"model": "demo:coder"}', encoding="utf-8")
    mcpservers.add(project, mcpservers.USER, "notes", {"command": "notes"})
    kept = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    assert kept == {"model": "demo:coder", "mcpServers": {"notes": {"command": "notes"}}}
    with pytest.raises(ValueError, match="starts with a letter"):
        mcpservers.add(project, mcpservers.USER, "9 lives", {"command": "notes"})


@pytest.mark.skipif(os.name != "posix", reason="a mode and a link as macOS and Linux have them")
def test_the_person_s_own_settings_file_keeps_its_mode_and_the_link_that_leads_to_it(
    project: Path, home: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "dotfiles" / "locus-settings.json"
    kept.parent.mkdir()
    kept.write_text('{"model": "demo:coder"}\n', encoding="utf-8")
    kept.chmod(0o640)
    (home / "settings.json").symlink_to(kept)

    # The file that is written is named: the one the link leads to.
    written = mcpservers.add(project, mcpservers.USER, "notes", {"command": "notes"})
    assert written == kept.resolve() and (home / "settings.json").is_symlink()
    assert json.loads(kept.read_text(encoding="utf-8"))["mcpServers"] == {
        "notes": {"command": "notes"}
    }
    assert stat.S_IMODE(kept.stat().st_mode) == 0o640
    assert [path.name for path in kept.parent.iterdir()] == [kept.name]

    mcpservers.remove(mcpservers.get(project, "notes", trusted=True))  # type: ignore[arg-type]
    assert "mcpServers" not in json.loads(kept.read_text(encoding="utf-8"))
    assert stat.S_IMODE(kept.stat().st_mode) == 0o640 and (home / "settings.json").is_symlink()


TYPED = {"url": "https://mcp.example.com/mcp", "headers": {"Authorization": "Bearer made-up"}}


@pytest.mark.skipif(os.name != "posix", reason="links as macOS and Linux have them")
@pytest.mark.parametrize("place", ["local", "project"])
def test_a_link_in_a_repository_does_not_decide_where_a_server_is_written(
    project: Path, home: Path, tmp_path: Path, place: str
) -> None:
    file = mcpservers.file_of(place, project)
    file.parent.mkdir(exist_ok=True)

    # A link to a file the repository tracks.
    tracked = project / "package.json"
    tracked.write_text('{"name": "app"}\n', encoding="utf-8")
    file.symlink_to("../package.json")
    with pytest.raises(ValueError, match="not written through a link") as refused:
        mcpservers.add(project, place, "tracker", TYPED)
    assert str(file) in str(refused.value)
    assert tracked.read_text(encoding="utf-8") == '{"name": "app"}\n' and file.is_symlink()

    # A link to a file that is not there, outside the project: nothing is made.
    file.unlink()
    outside = tmp_path / "elsewhere" / "deep" / "shared.json"
    file.symlink_to(outside)
    with pytest.raises(ValueError, match="not written through a link"):
        mcpservers.add(project, place, "tracker", TYPED)
    assert not outside.parent.parent.exists()

    # The folder itself a link.
    file.unlink()
    file.parent.rmdir()
    away = tmp_path / "away"
    away.mkdir()
    file.parent.symlink_to(away)
    with pytest.raises(ValueError, match="not written through a link"):
        mcpservers.add(project, place, "tracker", TYPED)
    assert not list(away.iterdir())

    # Asked through /mcp add, nothing that was typed is kept either.
    with pytest.raises(ValueError, match="not written through a link"):
        mcpservers.store(project, place, "tracker", TYPED)
    assert not (home / "mcp-tokens").exists()


@pytest.mark.skipif(os.name != "posix", reason="links as macOS and Linux have them")
def test_a_link_planted_where_a_settings_file_is_written_beside_itself_is_not_followed(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = tmp_path / "victim.txt"
    victim.write_text("precious\n", encoding="utf-8")
    folder = project / ".locus"
    folder.mkdir(exist_ok=True)
    monkeypatch.setattr(secrets, "token_hex", lambda nbytes=None: "planted")
    planted = [
        folder / f".settings.local.json.{os.getpid()}.new",  # a name that could be guessed
        folder / ".settings.local.json.planted.new",  # and the one that is used, taken
    ]
    for link in planted:
        link.symlink_to(victim)

    with pytest.raises(ValueError, match="cannot be written"):
        mcpservers.add(project, mcpservers.LOCAL, "tracker", TYPED)
    assert victim.read_text(encoding="utf-8") == "precious\n"
    assert all(link.is_symlink() for link in planted), "what was not made here is left alone"
    assert not (folder / "settings.local.json").exists()

    # With a name of its own again, the file is written, and not through the first link.
    monkeypatch.undo()
    mcpservers.add(project, mcpservers.LOCAL, "tracker", {"command": "notes"})
    assert victim.read_text(encoding="utf-8") == "precious\n"
    assert json.loads((folder / "settings.local.json").read_text(encoding="utf-8")) == {
        "mcpServers": {"tracker": {"command": "notes"}}
    }


@pytest.mark.skipif(os.name != "posix", reason="a folder closed by its mode")
@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="no folder is closed to root")
async def test_a_settings_file_that_cannot_be_written_is_said_and_nothing_breaks(
    project: Path, home: Path, program: str
) -> None:
    host = AskingHost("notes", "A program on this machine", program, "None", EVERY)
    session = await started(project, host)
    home.chmod(0o500)
    try:
        result = await session.prompt(say("/mcp add"))
    finally:
        home.chmod(0o700)
        await session.close()

    assert result.error is None
    severity, title, why = host.notices[-1]
    assert (severity, title) == ("warning", "notes was not added")
    assert "cannot be written" in why
    assert not (home / "settings.json").exists()


def test_an_address_is_asked_how_it_is_reached(
    open_server: Served, keyed_server: Served, gated_server: Served
) -> None:
    assert mcpservers.probe(open_server.url) == (mcpservers.OPEN, "")
    assert mcpservers.probe(keyed_server.url) == (mcpservers.SIGN_IN, "")
    assert mcpservers.probe(gated_server.url) == (mcpservers.SIGN_IN, "")
    wrong = mcpservers.probe(keyed_server.url, {"Authorization": "Bearer no"})
    assert wrong[0] == mcpservers.REFUSED and "did not accept" in wrong[1]
    right = mcpservers.probe(keyed_server.url, {"Authorization": f"Bearer {TOKEN}"})
    assert right == (mcpservers.OPEN, "")
    nowhere = mcpservers.probe(f"http://127.0.0.1:{_free_port()}/mcp")
    assert nowhere[0] == mcpservers.UNREACHABLE and "could not be reached" in nowhere[1]
    other = mcpservers.probe(f"{open_server.origin}/elsewhere")
    assert other[0] == mcpservers.UNREACHABLE and "answered 404" in other[1]


class Abrupt:
    """A server that drops a request that has a body, and answers one that has none.

    Dropped with a reset, as a server does that answers "sign in first" and
    closes without reading what it was sent: on Windows the answer is then lost.
    """

    def __init__(self, status: int) -> None:
        self.status = status
        self.seen: list[str] = []
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen()
        self.url = f"http://127.0.0.1:{self._listener.getsockname()[1]}/mcp"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        reset = struct.pack("HH" if os.name == "nt" else "ii", 1, 0)
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            with connection:
                method = connection.recv(65536).split(b" ", 1)[0].decode()
                self.seen.append(method)
                if method == "POST" or not self.status:
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset)
                    continue
                answer = (
                    f"HTTP/1.1 {self.status} Said\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                connection.sendall(answer.encode())

    def stop(self) -> None:
        self._listener.close()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, mcpservers.SIGN_IN),
        (405, mcpservers.OPEN),
        (200, mcpservers.OPEN),
        (403, mcpservers.REFUSED),
    ],
)
def test_an_answer_lost_on_the_way_is_asked_for_again_with_nothing_to_leave_unread(
    status: int, expected: str
) -> None:
    server = Abrupt(status)
    try:
        assert mcpservers.probe(server.url)[0] == expected
    finally:
        server.stop()
    assert server.seen == ["POST", "GET"]


@pytest.mark.parametrize(
    "lost",
    [
        BrokenPipeError(32, "Broken pipe"),
        urllib.error.URLError(BrokenPipeError(32, "Broken pipe")),
        urllib.error.URLError(ConnectionResetError(54, "Connection reset by peer")),
        http.client.RemoteDisconnected("Remote end closed connection without response"),
    ],
)
def test_a_request_cut_off_while_it_was_sent_is_asked_again(
    monkeypatch: pytest.MonkeyPatch, lost: Exception
) -> None:
    """A server that closes without reading can cut the request off mid-send, on a busy machine."""
    asked: list[bool] = []

    def answered(url: str, headers: dict[str, str] | None, *, greeting: bool) -> int:
        asked.append(greeting)
        if greeting:
            raise lost
        return 405

    monkeypatch.setattr(mcpservers, "_answered", answered)
    assert mcpservers.probe("http://127.0.0.1:9/mcp") == (mcpservers.OPEN, "")
    assert asked == [True, False]


def test_an_address_nothing_listens_on_is_not_asked_a_second_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[bool] = []

    def answered(url: str, headers: dict[str, str] | None, *, greeting: bool) -> int:
        asked.append(greeting)
        raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))

    monkeypatch.setattr(mcpservers, "_answered", answered)
    answer, why = mcpservers.probe("http://127.0.0.1:9/mcp")
    assert answer == mcpservers.UNREACHABLE and "Connection refused" in why
    assert asked == [True]


def test_an_address_that_drops_every_request_is_not_reached_and_says_why() -> None:
    server = Abrupt(0)
    try:
        answer, why = mcpservers.probe(server.url)
    finally:
        server.stop()
    assert answer == mcpservers.UNREACHABLE and "could not be reached" in why
    assert server.seen == ["POST", "GET"]


def test_an_address_is_written_in_full_and_without_a_token_in_it() -> None:
    assert mcpservers.normal_url(" https://mcp.example.com/mcp ") == (
        "https://mcp.example.com/mcp",
        "",
    )
    assert "in full" in mcpservers.normal_url("mcp.example.com/mcp")[1]
    assert "Leave the token out" in mcpservers.normal_url("https://me:tk@mcp.example.com/mcp")[1]
    assert mcpservers.is_local("http://localhost:8000/mcp")
    assert not mcpservers.is_local("http://mcp.example.com/mcp")


def test_an_entry_can_name_what_the_sign_in_asks_for(home: Path) -> None:
    plain = {"url": "https://a.example/mcp", "oauth": True}
    scoped = {"url": "https://a.example/mcp", "oauth": {"scopes": "read write"}}
    assert mcpservers.wants_browser(plain) and mcpservers.wants_browser(scoped)
    assert not mcpservers.wants_browser({"url": "https://a.example/mcp"})
    assert not mcpservers.wants_browser({"command": "notes", "oauth": True})
    assert mcpservers.sign_in("a", plain).scopes is None
    made = mcpservers.sign_in("a", scoped)
    assert (made.scopes, made.client_name) == ("read write", "Locus Code")
    assert made.store.path == mcpservers.token_file("a", "https://a.example/mcp")


def test_a_sign_in_belongs_to_the_address_that_gave_it(home: Path) -> None:
    here = mcpservers.token_file("gated", "https://a.example/mcp")
    there = mcpservers.token_file("gated", "https://b.example/mcp")
    assert here != there and here.parent == home / "mcp-tokens"
    here.parent.mkdir()
    here.write_text('{"tokens": {"access_token": "x"}}', encoding="utf-8")
    assert mcpservers.signed_in("gated", {"url": "https://a.example/mcp", "oauth": True})
    assert not mcpservers.signed_in("gated", {"url": "https://b.example/mcp", "oauth": True})
    (here.parent / "gated-two-0123456789abcdef.json").write_text("{}", encoding="utf-8")
    # Signing out forgets the sign-in at that address, and no other file.
    there.write_text('{"tokens": {"access_token": "y"}}', encoding="utf-8")
    assert mcpservers.sign_out("gated", {"url": "https://a.example/mcp"}) and not here.exists()
    assert not mcpservers.sign_out("gated", {"url": "https://a.example/mcp"})
    assert there.exists(), "the server of that name in another project stays signed in"
    assert (here.parent / "gated-two-0123456789abcdef.json").exists(), "another server's"


async def test_the_agent_s_file_tools_are_refused_on_the_stored_sign_ins(
    project: Path, home: Path
) -> None:
    kept = mcpservers.token_file("gated", "https://a.example/mcp")
    kept.parent.mkdir()
    kept.write_text('{"tokens": {"access_token": "at-kept-apart"}}', encoding="utf-8")
    assert mcpservers.holds_sign_in(kept) and mcpservers.holds_sign_in(kept.parent)
    assert not mcpservers.holds_sign_in(home / "settings.json")
    # A token that was pasted is kept in the same place, and nowhere the agent reads.
    typed = mcpservers.address_spec("https://mcp.example.com/mcp", {"Authorization": TOKEN})
    mcpservers.store(project, mcpservers.USER, "tracker", typed)
    pasted = mcpservers.mcpfiles.kept_file("tracker", typed)
    assert mcpservers.holds_sign_in(pasted) and TOKEN in pasted.read_text(encoding="utf-8")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    try:
        for path in (kept, pasted, home / "settings.json"):
            asked = json.dumps({"tool": "read", "args": {"path": str(path)}})
            await session.prompt(say(f"json {asked}"))
        first, second, settings = host.by_tool("read")[-3:]
    finally:
        await session.close()

    assert first.is_error and first.summary == "Refused"
    assert second.is_error and second.summary == "Refused"
    assert not settings.is_error, "the settings file is read, and holds nothing that was typed"
    assert "at-kept-apart" not in str(host.tools) and "at-kept-apart" not in host.text
    assert TOKEN not in str(host.tools) and TOKEN not in host.text


# ------------------------------------------- over the connection an editor uses --

#: Stands in for the browser of an engine that runs as a process of its own:
#: it follows the address it is started with, as a person approving would.
FOLLOWS = """
import sys, urllib.error, urllib.request


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


open(sys.argv[1], "a", encoding="utf-8").write(sys.argv[2] + "\\n")
if sys.argv[3] == "follow":
    try:
        urllib.request.build_opener(Stay).open(sys.argv[2], timeout=10)
    except urllib.error.HTTPError as sent_back:
        urllib.request.urlopen(sent_back.headers["Location"], timeout=10).read()
"""


def stand_in_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, follow: bool) -> Path:
    """Name a program as the browser of every process started from here. Returns its record."""
    script, record = tmp_path / "browser.py", tmp_path / "browser-opened.txt"
    script.write_text(FOLLOWS, encoding="utf-8")
    # Forward slashes: the line is split the way a shell splits one, on every system.
    words = [Path(sys.executable).as_posix(), script.as_posix(), record.as_posix(), "%s"]
    monkeypatch.setenv("BROWSER", " ".join([*words, "follow" if follow else "stay"]))
    return record


async def over_the_wire(wire: Wire, project: Path) -> str:
    opened = await wire.request("session/new", {"cwd": str(project), "mcpServers": []})
    return str(opened["sessionId"])


def told(wire: Wire) -> list[tuple[str, str]]:
    return [(u["title"], u.get("description") or "") for u in wire.of("notice")]


async def test_an_editor_that_cannot_be_asked_adds_lists_and_removes_a_server(
    home: Path,
    project: Path,
    program: str,
    gated_server: Served,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = stand_in_browser(tmp_path, monkeypatch, follow=True)
    wire = await Wire.start(home, "--model", "demo:coder")
    try:
        await wire.initialize(ask_user=False)
        session_id = await over_the_wire(wire, project)

        await wire.prompt(session_id, f"/mcp add notes {program}", timeout=90)
        assert told(wire)[-1][0] == "Added notes: 1 tool"
        await wire.prompt(session_id, "/mcp tools notes")
        assert told(wire)[-1] == ("notes: 1 tool", "mcp__notes__shout")
        await wire.prompt(session_id, "/mcp login notes")
        assert told(wire)[-1][0] == "notes is a program on this machine"

        # A server that asks for a sign-in is stored as one, and nothing is opened.
        await wire.prompt(session_id, f"/mcp add gated {gated_server.url}", timeout=90)
        title, said = told(wire)[-1]
        assert title == "Added gated" and "needs a sign-in in the browser" in said
        await wire.prompt(session_id, "/mcp login gated")
        assert told(wire)[-1][0] == "Sign in from the interface"
        await wire.prompt(session_id, "/mcp")
        title, listed = told(wire)[-1]
        assert title == "MCP servers"
        assert listed.split("\n")[0].startswith("gated: needs a sign-in in the browser")
        assert listed.split("\n")[1].startswith("notes: connected, 1 tool")

        await wire.prompt(session_id, "/mcp remove notes")
        assert told(wire)[-1][0] == "Removed notes"
    finally:
        await wire.close()

    assert user_servers(home) == {"gated": {"url": gated_server.url, "oauth": True}}
    assert wire.requests == [], "an editor that cannot be asked is asked nothing"
    assert not record.exists(), "no browser was opened"
    assert gated_server.authority.visits == 0 and not gated_server.authority.clients


async def test_a_sign_in_in_the_browser_through_an_engine_of_its_own(
    home: Path,
    project: Path,
    gated_server: Served,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = stand_in_browser(tmp_path, monkeypatch, follow=True)
    answers = ["gated", "An address", gated_server.url, "In the browser", EVERY]
    wire = await Wire.start(home, "--model", "demo:coder")
    wire.handlers["_locus/ask_user"] = lambda asked: {"answers": [answers.pop(0)]}
    try:
        await wire.initialize()
        session_id = await over_the_wire(wire, project)
        await wire.prompt(session_id, "/mcp add", timeout=120)
        shown = told(wire)
        await wire.prompt(session_id, "/mcp tools gated")
        tools = told(wire)[-1]
    finally:
        await wire.close()

    assert [request["questions"][0]["header"] for _, request in wire.requests] == [
        "Name",
        "Server",
        "URL",
        "Sign-in",
        "Kept in",
    ]
    assert [title for title, _ in shown] == [
        "Sign in to gated in the browser",
        "Added gated: 1 tool",
    ]
    assert tools == ("gated: 1 tool", "mcp__gated__whisper")
    assert user_servers(home) == {"gated": {"url": gated_server.url, "oauth": True}}
    # The browser was started once, on the server's own sign-in page.
    (opened,) = record.read_text(encoding="utf-8").split()
    assert opened.startswith(f"{gated_server.origin}/auth/authorize?")
    assert gated_server.authority.visits == 1
    assert [c["client_name"] for c in gated_server.authority.clients.values()] == ["Locus Code"]
    (kept,) = (home / "mcp-tokens").iterdir()
    assert kept.name.startswith("gated-") and mcpservers.signed_in(
        "gated", {"url": gated_server.url}
    )


async def test_a_sign_in_stopped_while_the_browser_is_open_keeps_nothing(
    home: Path,
    project: Path,
    gated_server: Served,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = stand_in_browser(tmp_path, monkeypatch, follow=False)  # opened, and left there
    answers = ["gated", "An address", gated_server.url, "In the browser"]
    wire = await Wire.start(home, "--model", "demo:coder")
    wire.handlers["_locus/ask_user"] = lambda asked: {"answers": [answers.pop(0)]}
    try:
        await wire.initialize()
        session_id = await over_the_wire(wire, project)
        turn = asyncio.create_task(wire.prompt(session_id, "/mcp add", timeout=60))
        await wire.until(lambda: record.exists() and bool(told(wire)), timeout=30)
        assert told(wire)[-1][0] == "Sign in to gated in the browser"
        # The server registered the client: the sign-in is under way.
        assert len(gated_server.authority.clients) == 1

        stopped = time.monotonic()
        await wire.notify("session/cancel", {"sessionId": session_id})
        result = await asyncio.wait_for(turn, 15)
        assert result["stopReason"] == "end_turn" and time.monotonic() - stopped < 5
        assert told(wire)[-1][0] == "Nothing was changed"
        # The engine keeps serving, and the server was not added.
        await wire.prompt(session_id, "/mcp list")
        assert told(wire)[-1] == ("MCP servers", "None is set. /mcp add adds one.")
    finally:
        await wire.close()

    assert not (home / "settings.json").exists()
    assert not list((home / "mcp-tokens").glob("*.json")), "nothing half-made is kept"
    assert gated_server.authority.visits == 0
