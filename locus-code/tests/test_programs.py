# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``run_code``: a program the model writes that calls the session's tools."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import codemode, confine, render
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, trust
from locus_code.engine.views import PermissionReply

#: Whether this machine has a sandbox that holds: a few tests are about it.
SANDBOX = confine.confined() is not None
needs_sandbox = pytest.mark.skipif(not SANDBOX, reason="this machine has no sandbox to try")


def program(code: str) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": "run_code", "args": {"code": code}}))


def returned(session: Session) -> dict[str, Any]:
    """What the model was handed back by the program it ran."""
    sent = session.agent.model.received_messages[-1]
    results = [m.content or "" for m in sent if getattr(m.role, "value", m.role) == "tool"]
    return codemode.parts(results[-1])


@pytest.fixture
def no_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """A machine with no sandbox, whatever this one has."""
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")


async def unconfined(project: Path, host: RecordingHost, **more: Any) -> Session:
    """A session that offers programs on a machine with no sandbox."""
    settings = Settings(programs={"unconfined": True})
    return await Session.create(
        cwd=project, host=host, model="demo:coder", settings=settings, **more
    )


COUNT = """
total = 0
for name in ("README.md", "src/calc.py"):
    total += len(tools.call("read", path=name).splitlines())
result = total
print("counted", total)
"""


# ------------------------------------------------------------ the calls --


async def test_a_program_calls_tools_and_every_call_is_shown_under_it(
    project: Path, no_sandbox: None
) -> None:
    host = RecordingHost()
    session = await unconfined(project, host)

    await session.prompt(program(COUNT))

    (ran,) = host.by_tool("run_code")
    assert ran.title == "Program(5 lines)" and ran.status == "completed" and not ran.is_error
    assert ran.summary.startswith("2 tool calls")
    assert ran.text == "counted 5\nresult = 5"
    reads = host.by_tool("read")
    assert [view.id for view in reads] == [f"{ran.id}.1", f"{ran.id}.2"], "an id of its own each"
    assert all(view.parent_id == ran.id and view.status == "completed" for view in reads)
    assert [view.title for view in reads] == ["Read(README.md)", "Read(src/calc.py)"]
    assert returned(session) == {
        "stdout": "counted 5\n",
        "result": "5",
        "tool_calls": [{"name": "read", "refused": False}, {"name": "read", "refused": False}],
    }
    await session.close()


async def test_a_call_a_program_makes_is_asked_for_like_any_other(
    project: Path, no_sandbox: None
) -> None:
    code = """
try:
    tools.call("write", path="notes.txt", content="from a program\\n")
    result = "written"
except ToolRefused as refusal:
    result = "refused: " + str(refusal)[:40]
"""

    def answer(request: Any) -> PermissionReply:
        if request.view.tool == "write":
            return PermissionReply(option="reject_once", feedback="not that file")
        return PermissionReply(option="allow_once")

    host = RecordingHost(answer=answer)
    session = await unconfined(project, host)

    await session.prompt(program(code))

    assert [request.view.tool for request in host.requests] == ["run_code", "write"]
    asked = host.requests[1]
    (ran,) = host.by_tool("run_code")
    assert asked.view.id == f"{ran.id}.1" and asked.reason == "changes a file"
    assert asked.view.diffs and asked.view.diffs[0].new == "from a program\n"
    assert not (project / "notes.txt").exists()
    (write,) = host.by_tool("write")
    assert write.status == "failed" and write.parent_id == ran.id
    said = returned(session)
    assert said["result"].startswith("'refused: ") and said["tool_calls"][0]["refused"] is True

    host.answer = "allow_once"
    await session.prompt(program(code))

    assert (project / "notes.txt").read_text(encoding="utf-8") == "from a program\n"
    written = host.by_tool("write")[-1]
    assert written.status == "completed" and written.diffs[0].new == "from a program\n"
    assert returned(session)["result"] == "'written'"
    await session.close()


async def test_a_program_reaches_what_a_subagent_could_and_not_itself(
    project: Path, no_sandbox: None
) -> None:
    code = """
found = {}
for name in ("run_code", "task", "ask_user", "remember", "enter_plan_mode", "no_such_tool"):
    try:
        tools.call(name)
        found[name] = "ran"
    except Exception as problem:
        found[name] = str(problem)
result = found
"""
    session = await unconfined(project, RecordingHost())
    tool = next(t for t in session.agent.config.tools if t.name == "run_code")
    assert "the calls you can make are: " in tool.description
    reach = tool.description.split("the calls you can make are: ")[1].split(". Each call")[0]
    assert {"read", "grep", "bash", "write", "web_fetch"} <= set(reach.split(", "))
    assert not {"run_code", "task", "ask_user", "remember"} & set(reach.split(", "))

    await session.prompt(program(code))

    said = returned(session)["result"]
    for name in ("run_code", "task", "ask_user", "remember", "enter_plan_mode", "no_such_tool"):
        assert f"'{name}': \"unknown tool: '{name}'\"" in said
    await session.close()


async def test_a_program_that_fails_says_where(project: Path, no_sandbox: None) -> None:
    host = RecordingHost()
    session = await unconfined(project, host)

    await session.prompt(program("print('before')\nresult = 1 / 0\n"))

    (ran,) = host.by_tool("run_code")
    assert ran.is_error and "failed: ZeroDivisionError: division by zero" in ran.summary
    assert ran.text == "before\nerror: ZeroDivisionError: division by zero"
    await session.close()


async def test_a_hook_sees_the_calls_a_program_makes(project: Path, no_sandbox: None) -> None:
    guard = project / "guard.py"
    guard.write_text(
        "import json, sys\n"
        "event = json.load(sys.stdin)\n"
        "path = (event.get('tool_input') or {}).get('path', '')\n"
        "if path.endswith('.lock'):\n"
        "    print('lock files are generated', file=sys.stderr)\n"
        "    sys.exit(2)\n",
        encoding="utf-8",
    )
    (project / ".locus").mkdir()
    hooks = {
        "PreToolUse": [
            {
                "matcher": "write",
                "hooks": [{"type": "command", "command": f"{sys.executable} {guard}"}],
            }
        ]
    }
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"hooks": hooks, "programs": {"unconfined": True}}), encoding="utf-8"
    )
    trust(project)
    code = """
kept = []
for name in ("deps.lock", "notes.txt"):
    try:
        tools.call("write", path=name, content="x")
        kept.append(name)
    except ToolRefused as refusal:
        kept.append("refused " + name + ": " + str(refusal))
result = kept
"""
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    assert "run_code" in session._tool_names

    await session.prompt(program(code))

    assert not (project / "deps.lock").exists(), "the hook's refusal holds inside a program"
    assert (project / "notes.txt").exists()
    said = returned(session)["result"]
    assert "refused deps.lock: " in said and "lock files are generated" in said
    await session.close()


# ------------------------------------------------- with and without a sandbox --


async def test_without_a_sandbox_programs_are_not_offered(project: Path, no_sandbox: None) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "run_code" not in session._tool_names and session.sandbox is None
    await session.close()


async def test_without_a_sandbox_every_run_is_put_to_the_person(
    project: Path, no_sandbox: None
) -> None:
    host = RecordingHost(
        answer=lambda request: PermissionReply(option="reject_once", feedback="not now")
    )
    session = await unconfined(project, host, mode="auto")
    tool = next(t for t in session.agent.config.tools if t.name == "run_code")
    assert "does not run in a sandbox on this machine" in tool.description

    await session.prompt(program(COUNT))

    (asked,) = host.requests
    assert asked.view.tool == "run_code", "auto mode does not answer for it"
    assert asked.reason == "it is a program that runs outside a sandbox, like a command"
    assert asked.view.text == COUNT, "the person reads the program itself"
    assert [option.id for option in asked.options] == ["allow_once", "reject_once"]
    assert asked.rule is None, "no way to stop being asked"
    assert host.by_tool("read") == [], "nothing of it ran"
    await session.close()


async def test_nobody_to_ask_means_no_program_without_a_sandbox(
    project: Path, no_sandbox: None
) -> None:
    class Unattended(RecordingHost):
        can_approve = False

    host = Unattended()
    session = await unconfined(project, host, mode="auto")

    await session.prompt(program(COUNT))

    (ran,) = host.by_tool("run_code")
    assert ran.status == "failed" and host.by_tool("read") == []
    await session.close()


async def test_programs_can_be_turned_off(project: Path) -> None:
    session = await Session.create(
        cwd=project,
        host=RecordingHost(),
        model="demo:coder",
        settings=Settings(programs={"enabled": False, "unconfined": True}),
    )

    assert "run_code" not in session._tool_names
    await session.close()


def test_how_long_a_program_may_run_comes_from_the_settings() -> None:
    assert codemode.timeout_of({}) == codemode.DEFAULT_TIMEOUT
    assert codemode.timeout_of({"timeout": 30}) == 30
    assert codemode.timeout_of({"timeout": 10**9}) == codemode.MAX_TIMEOUT
    for wrong in (0, -5, "60", True, None):
        assert codemode.timeout_of({"timeout": wrong}) == codemode.DEFAULT_TIMEOUT


@needs_sandbox
async def test_in_a_sandbox_a_program_runs_without_a_question(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.sandbox is not None and "run_code" in session._tool_names
    tool = next(t for t in session.agent.config.tools if t.name == "run_code")
    assert "runs in a sandbox" in tool.description

    await session.prompt(program(COUNT))

    assert host.requests == [], "the program only computes, and reads ask nobody"
    (ran,) = host.by_tool("run_code")
    assert ran.status == "completed" and ran.text == "counted 5\nresult = 5"
    assert len(host.by_tool("read")) == 2
    await session.close()


@needs_sandbox
async def test_in_a_sandbox_a_program_can_do_nothing_by_itself(project: Path) -> None:
    secret = project / "secret.txt"
    secret.write_text("do not read me\n", encoding="utf-8")
    code = f"""
import os, socket
tried = {{}}
def attempt(name, action):
    try:
        action()
        tried[name] = "went through"
    except BaseException as problem:
        tried[name] = type(problem).__name__
attempt("read", lambda: open({str(secret)!r}).read())
attempt("look", lambda: os.stat({str(secret)!r}))
attempt("list", lambda: os.listdir({str(project)!r}))
attempt("write", lambda: open({str(project / "made.txt")!r}, "w").write("x"))
attempt("network", lambda: socket.create_connection(("127.0.0.1", 9), timeout=1))
attempt("command", lambda: os.system("touch {project / "made-by-command.txt"}") and None)
attempt("process", lambda: os.fork())
attempt("environment", lambda: os.environ["HOME"])
result = tried
"""
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(program(code))

    tried = returned(session)["result"]
    # macOS refuses each one. On Linux the program has a file system and a
    # network of its own, in which the project and this machine are not there.
    refused = ["PermissionError"]
    if sys.platform != "darwin":
        refused += ["FileNotFoundError", "ConnectionRefusedError", "OSError"]
    for name in ("read", "look", "list", "write", "network", "process"):
        assert any(f"'{name}': '{kind}'" in tried for kind in refused), tried
    assert "'environment': 'KeyError'" in tried, "it is not given the person's environment"
    assert not (project / "made.txt").exists()
    assert not (project / "made-by-command.txt").exists()
    await session.close()


@needs_sandbox
async def test_plan_mode_lets_a_program_read_and_refuses_what_it_would_change(
    project: Path,
) -> None:
    code = """
lines = len(tools.call("read", path="README.md").splitlines())
try:
    tools.call("write", path="notes.txt", content="x")
    wrote = "written"
except ToolRefused as refusal:
    wrote = "refused"
result = (lines, wrote)
"""
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    await session.prompt(program(code))

    assert returned(session)["result"] == "(3, 'refused')"
    assert not (project / "notes.txt").exists() and host.requests == []
    await session.close()


# ------------------------------------------------------------ the sandbox --


def test_no_sandbox_is_claimed_where_none_was_tried(
    monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")
    assert confine.confined() is None
    monkeypatch.delenv("LOCUS_CODE_NO_SANDBOX")
    monkeypatch.setattr(sys, "platform", "win32")
    assert confine.confined() is None


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the made-up launcher is a shell script, which Windows does not start as a program",
)
def test_a_sandbox_that_lets_something_through_is_not_used(
    monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    launcher = home / "run-code" / "python"

    def write() -> tuple[Path, str, str]:
        # A "sandbox" that is the interpreter itself: everything goes through.
        launcher.parent.mkdir(parents=True, exist_ok=True)
        launcher.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding="utf-8")
        launcher.chmod(0o700)
        return launcher, "nothing at all", "mark-of-a-leaky-one"

    monkeypatch.setattr(confine, "_write", write)

    did = confine.probe(write()[0])
    assert did is not None and did["write"] and did["read"] and did["look"] and did["process"]
    assert confine.confined() is None
    assert not (launcher.parent / "proven.json").exists(), "a failure is not remembered as held"
    assert not (launcher.parent / "probe-written").exists(), "the probe cleans up after itself"


def test_a_launcher_that_does_not_run_is_not_used(
    monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    launcher = home / "run-code" / "python"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    launcher.chmod(0o700)
    monkeypatch.setattr(confine, "_write", lambda: (launcher, "broken", "mark-of-a-broken-one"))

    assert confine.probe(launcher) is None
    assert confine.confined() is None


@needs_sandbox
def test_the_sandbox_is_tried_once_and_the_result_is_kept(home: Path) -> None:
    confine._found.clear()
    found = confine.confined()
    assert found is not None and found.python == home / "run-code" / "python"
    kept = json.loads((home / "run-code" / "proven.json").read_text(encoding="utf-8"))
    assert kept["held"] is True

    confine._found.clear()
    calls: list[Path] = []
    original = confine.probe
    try:
        confine.probe = lambda launcher: calls.append(launcher) or original(launcher)  # type: ignore[assignment]
        assert confine.confined() is not None
    finally:
        confine.probe = original  # type: ignore[assignment]
    assert calls == [], "the kept result answers"

    done = subprocess.run(
        [str(found.python), "-I", "-c", "print(6 * 7)"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert done.stdout.strip() == "42"


@pytest.mark.skipif(sys.platform != "darwin", reason="the macOS profile")
def test_the_macos_profile_names_what_is_denied() -> None:
    profile = confine.mac_profile()

    for rule in (
        "(deny network*)",
        "(deny file-write*)",
        "(deny process-fork)",
        "(deny process-exec*)",
        '(deny file-read* (subpath "/"))',
        "(deny mach-lookup)",
    ):
        assert rule in profile
    # The last word on reading is an allow for the interpreter's own folders only.
    allowed = profile.split('(allow file-read* (literal "/") ')[1].split("\n")[0]
    assert f'(subpath "{sys.prefix}")' in allowed and '(subpath "/System")' in allowed
    assert f'(subpath "{Path.home()}")' not in allowed


ALLOW, REFUSE, ABSENT, KILL = 0x7FFF0000, 0x00050001, 0x00050026, 0x80000000


def judged(rules: bytes, machine: int, call: int, first: int = 0) -> int:
    """What the filter answers for one system call, read the way the kernel reads it."""
    steps = [struct.unpack_from("=HBBI", rules, at) for at in range(0, len(rules), 8)]
    seen = struct.pack("=iIQ6Q", call, machine, 0, first, 0, 0, 0, 0, 0)
    held = at = 0
    while True:
        code, yes, no, value = steps[at]
        at += 1
        if code == 0x20:
            held = struct.unpack_from("=I", seen, value)[0]
        elif code == 0x15:
            at += yes if held == value else no
        elif code == 0x45:
            at += yes if held & value else no
        elif code == 0x35:
            at += yes if held >= value else no
        elif code == 0x06:
            return value
        else:
            raise AssertionError(f"a step the filter should not have: {code:#x}")


@pytest.mark.parametrize(
    ("name", "machine", "calls"),
    [
        (
            "x86_64",
            0xC000003E,
            {"read": 0, "execve": 59, "clone": 56, "fork": 57, "vfork": 58, "clone3": 435},
        ),
        ("aarch64", 0xC00000B7, {"read": 63, "execve": 221, "clone": 220, "clone3": 435}),
    ],
)
def test_the_linux_filter_lets_a_thread_start_and_no_process(
    name: str, machine: int, calls: dict[str, int]
) -> None:
    rules = confine.linux_filter(name)
    assert rules and len(rules) % 8 == 0

    def answer(call: int, first: int = 0) -> int:
        return judged(rules, machine, call, first)

    assert answer(calls["read"]) == ALLOW
    # The interpreter itself is started after the filter is in place.
    assert answer(calls["execve"]) == ALLOW
    thread = 0x00010000 | 0x00000100 | 0x00000800
    assert answer(calls["clone"], thread) == ALLOW
    # A fork is a clone with a signal and no flag; a vfork shares the memory until it ends.
    assert answer(calls["clone"], 17) == REFUSE
    assert answer(calls["clone"], 0x00004000 | 0x00000100 | 17) == REFUSE
    # Its flags cannot be looked at, so it is not there: the C library falls back to clone.
    assert answer(calls["clone3"]) == ABSENT
    for other in ("fork", "vfork"):
        if other in calls:
            assert answer(calls[other]) == REFUSE
    # The calls of another kind of machine are numbered differently.
    assert judged(rules, 0x40000003, calls["read"]) == KILL
    if name == "x86_64":
        assert answer(0x40000000 + calls["clone"]) == REFUSE


def test_a_machine_whose_calls_are_not_known_has_no_filter() -> None:
    assert confine.linux_filter("riscv64") == b""
    assert confine.linux_filter("AMD64") == confine.linux_filter("x86_64")
    assert confine.linux_filter("arm64") == confine.linux_filter("aarch64")


def test_the_linux_launcher_hands_the_filter_to_bubblewrap(tmp_path: Path) -> None:
    rules = tmp_path / "it's here" / "no-process.bpf"
    script = confine._linux_launcher("/usr/bin/bwrap", rules)
    last = script.splitlines()[-1]
    assert last.startswith("exec '/usr/bin/bwrap' '--unshare-all' ")
    assert "'--seccomp' '9'" in last
    # The shell opens the file for it, under the number the option names.
    assert last.endswith('"$@" 9<\'' + str(rules).replace("'", "'\\''") + "'")
    plain = confine._linux_launcher("/usr/bin/bwrap")
    assert "--seccomp" not in plain and plain.rstrip().endswith('"$@"')


# ---------------------------------------------------------------- showing --


def test_a_program_is_summed_up_by_its_calls() -> None:
    went = json.dumps(
        {
            "stdout": "a\nb\n",
            "result": "[1, 2]",
            "tool_calls": [{"name": "read", "refused": False}, {"name": "write", "refused": True}],
        }
    )
    assert codemode.summary(went) == "2 tool calls, 1 refused or failed"
    assert codemode.shown(went) == "a\nb\nresult = [1, 2]"
    assert render.summarize("run_code", {}, went, [], 1500).startswith("2 tool calls, 1 refused")
    assert render.shown_text("run_code", went, []) == "a\nb\nresult = [1, 2]"
    assert not render.looks_like_failure("run_code", went)

    failed = json.dumps({"error": "NameError: name 'x' is not defined", "tool_calls": []})
    assert codemode.summary(failed) == "0 tool calls · failed: NameError: name 'x' is not defined"
    assert render.looks_like_failure("run_code", failed)
    assert codemode.summary("not json") == "" and codemode.shown("plain words") == "plain words"
    assert render.tool_title("run_code", {"code": "a = 1\n\nb = 2\n"}) == "Program(2 lines)"
