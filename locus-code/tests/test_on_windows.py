# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows itself: what ``test_windows.py`` imitates elsewhere, asked of a machine that is one.

Every test here starts real programs (Git Bash, git, the Python the tests run
in) or asks the system itself (a job, an access list, the registry), in
made-up folders. They need Git for Windows, as commands do there.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC, RecordingHost
from locus_code.engine import connections, instructions, lsp, winacl, winpaths, winproc
from locus_code.engine import settings as settings_mod
from locus_code.engine import worktree as worktrees
from locus_code.engine.connections import Connection
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.store import valid_session_id
from locus_code.engine.workspace import Workspace

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="asks Windows itself: runs on a Windows machine only"
)

#: The real one: every test is given a made-up file in its place.
MANAGED_FILE = settings_mod.managed_file

#: The Python the tests run in, as a command in Git Bash names it.
PYTHON = winpaths.bash_path(sys.executable)


def worker(mark: str) -> str:
    """A command that starts a program which writes who it is into ``mark`` and then waits."""
    code = (
        "import os, pathlib, time; "
        f"pathlib.Path('{mark}').write_text(str(os.getpid())); time.sleep(300)"
    )
    return f"'{PYTHON}' -c \"{code}\""


def started(file: Path, seconds: float = 30.0) -> int:
    """The process that wrote who it is into ``file``, once it has."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        text = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
        if text.isdigit():
            return int(text)
        time.sleep(0.05)
    raise AssertionError(f"nothing wrote {file.name}")


def alive(pid: int) -> bool:
    """Whether the process ``pid`` is running, as the system lists it."""
    listed = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False
    )
    # One line for the process, with its number as a word; a sentence when there is none.
    return str(pid) in listed.stdout.split()


def gone(pid: int, seconds: float = 15.0) -> bool:
    """Whether the process ``pid`` ends within ``seconds``."""
    deadline = time.monotonic() + seconds
    while alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def put_away(proc: subprocess.Popen[bytes], job: winproc.Job | None) -> None:
    """End what a test started, however the test went."""
    winproc.kill_tree(proc.pid, job)
    proc.wait(timeout=20)
    for pipe in (proc.stdin, proc.stdout):
        if pipe is not None:
            pipe.close()
    if job is not None:
        winproc.ended(job)


# ----------------------------------------------- the job, and the stop --


def test_a_command_runs_in_a_job_and_the_job_ends_all_it_started(tmp_path: Path) -> None:
    line = f"{worker('child.pid')} & wait; echo finished"
    proc, job = winproc.start(line, cwd=tmp_path, env=dict(os.environ), stdin=False)
    try:
        assert job is not None, "this system gives a job to put the command in"
        child = started(tmp_path / "child.pid")
        assert alive(child) and child != proc.pid

        winproc.kill_tree(proc.pid, job)

        # 1 is what the system leaves as the exit code of what a job ended.
        assert proc.wait(timeout=15) == 1
        assert gone(child), "what the command started ended with it"
        assert proc.stdout is not None
        assert b"finished" not in proc.stdout.read(), "no next step was begun"
    finally:
        put_away(proc, job)


def test_without_a_job_a_command_is_ended_by_its_process_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(winproc, "_api", lambda: None)
    proc, job = winproc.start(
        f"{worker('child.pid')} & wait", cwd=tmp_path, env=dict(os.environ), stdin=False
    )
    try:
        assert job is None
        child = started(tmp_path / "child.pid")

        winproc.kill_tree(proc.pid)

        proc.wait(timeout=15)
        assert gone(child)
    finally:
        put_away(proc, job)


def test_a_job_stays_open_for_what_a_command_left_running(tmp_path: Path) -> None:
    # The command itself ends at once; the program it started in the background goes on.
    proc, job = winproc.start(
        f"{worker('server.pid')} >/dev/null 2>&1 &", cwd=tmp_path, env=dict(os.environ), stdin=False
    )
    try:
        assert job is not None
        assert proc.wait(timeout=30) == 0
        server = started(tmp_path / "server.pid")

        assert not job.settle(), "something is still running in it"
        assert alive(server)
        assert job.end()
        assert gone(server)
        deadline = time.monotonic() + 10
        while not job.settle() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert job.settle(), "an empty job is given back"
    finally:
        put_away(proc, job)


def test_a_command_past_its_time_is_ended_with_what_it_started(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)

    result = workspace.run(f"{worker('late.pid')} & wait; echo finished", timeout=6)

    assert result.timed_out and result.exit_code is None
    assert b"finished" not in result.output
    assert gone(started(tmp_path / "late.pid"))


def test_a_stop_ends_the_command_the_agent_waits_on_and_what_it_started(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    results: list[Any] = []
    line = f"{worker('waited.pid')} & wait; echo finished"
    thread = threading.Thread(target=lambda: results.append(workspace.run(line, timeout=120)))
    thread.start()
    child = started(tmp_path / "waited.pid")

    began = time.monotonic()
    assert workspace.interrupt() == 1
    thread.join(20)

    assert not thread.is_alive() and time.monotonic() - began < 10
    assert gone(child)
    assert b"finished" not in results[0].output


def test_a_background_command_is_typed_into_and_stopped_with_what_it_started(
    tmp_path: Path,
) -> None:
    workspace = Workspace(tmp_path)
    asked = workspace.start_background("read line; echo got:$line")
    assert asked.has_stdin
    workspace.write_background(asked.handle, b"hello\n")
    status = workspace.wait_background(asked.handle, 30)
    assert not status.running and status.exit_code == 0
    assert b"got:hello" in workspace.read_background(asked.handle).data

    serving = workspace.start_background(f"{worker('served.pid')} & wait")
    child = started(tmp_path / "served.pid")
    assert workspace.wait_background(serving.handle, 0.5).running
    assert not workspace.kill_background(serving.handle).running
    assert gone(child)


# -------------------------------- the engine's own input is not handed on --

#: A process spoken to on its standard input, as the engine is: one thread waits there,
#: and then a program is started without an input of its own.
WAITS_ON_ITS_INPUT = """
import os, subprocess, threading, time
from locus_code.engine import winstdin

threading.Thread(target=os.read, args=(0, 1), daemon=True).start()
time.sleep(0.5)
print("withheld", winstdin.withhold(), flush=True)
done = subprocess.run(["git", "--version"], capture_output=True, timeout=60)
print("git", done.returncode, flush=True)
print("again", winstdin.withhold(), flush=True)
os._exit(0)  # the thread is still waiting: nothing is tidied up around it
"""


def test_a_program_started_while_the_engine_waits_for_its_client_does_start(
    tmp_path: Path,
) -> None:
    said = tmp_path / "said.txt"
    with said.open("wb") as sink:
        proc = subprocess.Popen(
            [sys.executable, "-c", WAITS_ON_ITS_INPUT],
            stdin=subprocess.PIPE,  # and nothing is ever written to it
            stdout=sink,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, PYTHONPATH=str(SRC)),
        )
        try:
            code = proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None
        finally:
            assert proc.stdin is not None
            proc.stdin.close()
    lines = said.read_text(encoding="utf-8", errors="replace").split()
    assert code == 0, lines
    assert lines == ["withheld", "True", "git", "0", "again", "True"]


# -------------------------------------------------- a file closed to others --


def let_everybody_read(path: Path, *, what_is_made_in_it: bool = False) -> None:
    # S-1-1-0 is everybody, in whichever language the system speaks.
    grant = "*S-1-1-0:(OI)(CI)R" if what_is_made_in_it else "*S-1-1-0:R"
    subprocess.run(["icacls", str(path), "/grant", grant], check=True, capture_output=True)


def test_a_file_is_closed_to_everybody_but_its_owner(tmp_path: Path) -> None:
    file = tmp_path / "kept.json"
    file.write_text("{}", encoding="utf-8")
    let_everybody_read(file)
    assert not winacl.is_owner_only(file)

    assert winacl.owner_only(file)

    assert winacl.is_owner_only(file)
    assert file.read_text(encoding="utf-8") == "{}", "its owner still reads it"
    listed = subprocess.run(["icacls", str(file)], capture_output=True, text=True, check=True)
    assert "Everyone" not in listed.stdout and "(I)" not in listed.stdout
    assert winacl.owner_only(file), "closing a closed file changes nothing"


def test_a_file_that_is_not_there_is_not_said_to_be_closed(tmp_path: Path) -> None:
    assert not winacl.owner_only(tmp_path / "nothing.json")


def test_sign_ins_in_a_folder_others_can_read_are_stored_closed(home: Path) -> None:
    # A home on a shared drive: what is made in it can be read by everybody.
    let_everybody_read(home, what_is_made_in_it=True)
    probe = home / "probe.txt"
    probe.write_text("x", encoding="utf-8")
    assert not winacl.is_owner_only(probe), "a new file there is open, as the folder is"

    made_up = "sk-" + "test" * 6
    connections.save(Connection("anthropic", "anthropic", api="anthropic", api_key=made_up))

    assert winacl.is_owner_only(home / "credentials.json")
    assert connections.load()["anthropic"].api_key == made_up
    assert connections.problems() == []


def test_a_store_that_cannot_be_closed_is_a_problem_doctor_reports(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key="sk-" + "test" * 6))
    monkeypatch.setattr(winacl, "owner_only", lambda path: False)

    (problem,) = connections.problems()
    assert "may be open to other users" in problem and "Properties, Security" in problem
    assert "anthropic" in connections.load(), "the sign-in is still used"


# ----------------------------------------------- names that are not the file --


def pending(session: Session, tool: str, **args: Any) -> Pending:
    """The call as the SDK labels it, before the gate reads it. Never run."""
    action = session.harness.specs[tool](tool, args)
    return Pending(
        tool=tool,
        arguments=args,
        kind=str(action.kind),
        tags=frozenset(action.tags),
        asset=str(action.asset),
    )


@pytest.mark.parametrize(
    "path",
    [
        "README.md::$DATA",
        "README.md:hidden",
        "README.md.",
        "README.md ",
        "nul",
        "src/CON",
        "aux.txt",
        "COM1",
        r"\\.\C:\Windows\win.ini",
        r"\\?\C:\Windows\win.ini",
    ],
)
async def test_a_name_windows_reads_as_something_else_is_refused(project: Path, path: str) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    for tool, more in (("read", {}), ("write", {"content": "x"})):
        decision = session.gate.decide(pending(session, tool, path=path, **more))
        assert (decision.outcome, decision.by) == ("deny", "guard"), (tool, path)
        assert "Windows would open something else" in (decision.say or "")
    await session.close()


async def test_a_file_by_its_own_name_is_read_as_before(project: Path) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    for path in ("README.md", str(project / "src" / "calc.py"), "src\\calc.py", "console.txt"):
        decision = session.gate.decide(pending(session, "read", path=path))
        assert (decision.outcome, decision.by) == ("allow", "mode"), path
    await session.close()


def test_a_device_name_is_no_worktree_and_no_session() -> None:
    for name in ("nul", "CON", "com1", "aux.old"):
        with pytest.raises(worktrees.WorktreeError, match="Windows keeps it for a device"):
            worktrees.check_name(name)
    assert worktrees.check_name("console") == "console"
    assert not valid_session_id("nul") and not valid_session_id("COM3")
    assert valid_session_id("null") and valid_session_id("a1b2c3")


# ------------------------------------------------- the administrator's file --


def test_the_administrators_settings_are_read_from_program_files() -> None:
    file = MANAGED_FILE()

    folder = Path(os.environ.get("PROGRAMW6432") or os.environ["PROGRAMFILES"])
    assert file == folder / "LocusCode" / "managed-settings.json"
    # Only an administrator can make a folder there, as only root can in /etc.
    assert winpaths.program_files() == str(folder)


# ------------------------------------------------------------ git's hooks --


def test_git_as_the_engine_runs_it_starts_no_hook(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    who = [
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_bytes(b"#!/bin/sh\ntouch hook-ran\n")
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)

    assert not Path(instructions.NO_HOOKS).exists()
    done = subprocess.run(
        [*instructions.GIT, *who, "commit", "-qm", "first"], cwd=repo, capture_output=True
    )
    assert done.returncode == 0, done.stderr
    assert not (repo / "hook-ran").exists()

    # The hook is one git would run: without the engine's settings it does.
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", *who, "commit", "-qm", "second"], cwd=repo, check=True)
    assert (repo / "hook-ran").exists()


# ------------------------------------------- a language server that is a .cmd --

#: A server that answers the first request and ends: enough to see that it started.
SERVER = """
import json, sys

def read():
    length = 0
    while True:
        line = sys.stdin.buffer.readline()
        if not line.strip():
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":")[1])
    return json.loads(sys.stdin.buffer.read(length))

def send(message):
    body = json.dumps(message).encode()
    sys.stdout.buffer.write(b"Content-Length: %d\\r\\n\\r\\n" % len(body) + body)
    sys.stdout.buffer.flush()

while True:
    message = read()
    if "id" in message:
        send({"jsonrpc": "2.0", "id": message["id"], "result": {"capabilities": {}}})
    if message.get("method") == "exit":
        break
"""


async def test_a_language_server_installed_as_a_cmd_file_is_started(tmp_path: Path) -> None:
    # npm's folder of installed programs is beside the project, not in it: a
    # server found only inside the project is not started by its name.
    project = tmp_path / "project"
    project.mkdir()
    tools = tmp_path / "npm"
    tools.mkdir()
    (tools / "server.py").write_text(SERVER, encoding="utf-8")
    # What npm writes beside a program it installs: a .cmd of the program's name.
    (tools / "made-up-language-server.cmd").write_text(
        f'@echo off\r\n"{sys.executable}" "%~dp0server.py" %*\r\n', encoding="utf-8"
    )
    env = dict(os.environ, PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
    spec = lsp.ServerSpec("python", ("made-up-language-server", "--stdio"))
    client = lsp.Client(spec, project, env)

    await client.start()

    assert client.spec.command[0] == "made-up-language-server", "it is named as it was"
    await client.close()
