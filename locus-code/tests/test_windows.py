# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows, imitated: what the engine does where there is no ``/bin/sh``, no signal, no slash.

None of this runs on Windows. Each test tells the code that it is on Windows
(``sys.platform``), takes away what Windows does not have (``os.killpg``,
``signal.SIGHUP``, ``select`` on a pipe) and stands in for what only Windows
has (job objects, ``bash.exe`` under ``Program Files``). What is checked is
the branch the engine takes there, not Windows itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import io
import json
import ntpath
import os
import select
import signal
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Callable, Iterator
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from typing import Any, cast

import pytest
from locus.harness.backend import ExecUnsupportedError

from conftest import SRC, RecordingHost, Wire
from locus_code.cli import entry, node
from locus_code.engine import (
    evals,
    headless,
    instructions,
    lsp,
    onpath,
    prompt,
    winpaths,
    winproc,
    zoom,
)
from locus_code.engine import worktree as worktrees
from locus_code.engine.acp_agent import content, stdio
from locus_code.engine.login import oci
from locus_code.engine.permissions import (
    Pending,
    always_rule_for_command,
    base,
    rules_from_settings,
    rulesets,
    targets,
)
from locus_code.engine.permissions import shell as shell_rules
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.shellguard import inspect, scan
from locus_code.engine.workspace import Workspace, _group_alive

#: These tests imitate Windows, which takes a system that is not Windows.
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="imitates Windows elsewhere")

#: Taken before any test removes them, as Windows has neither.
KILLPG: Any = getattr(os, "killpg", None)
SIGKILL: Any = getattr(signal, "SIGKILL", None)

BASH = "/bin/bash"
needs_bash = pytest.mark.skipif(not Path(BASH).is_file(), reason="runs a real bash")

GIT = r"C:\Program Files\Git"
WSL_BASH = r"C:\Windows\System32\bash.exe"


#: What the engine remembers of the system it runs on; named here before a test replaces any.
REMEMBERED = (
    scan._inspect,
    shell_rules._read_cached,
    rulesets._ignores_case,
    winproc.git_bash,
    winproc._api,
)


def _forget() -> None:
    """What was read as one system is not to be remembered as the other."""
    for remembered in REMEMBERED:
        remembered.cache_clear()


@contextlib.contextmanager
def as_windows(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """Inside, the code is told it runs on Windows."""
    with monkeypatch.context() as patch:
        _forget()
        patch.setattr(sys, "platform", "win32")
        try:
            yield patch
        finally:
            _forget()


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    with as_windows(monkeypatch) as patch:
        yield patch


# ------------------------------------------------- 1: the engine starts --

#: The engine, started the way Windows leaves it: no ``SIGHUP`` to name, and an
#: event loop that takes no signal handler.
ENGINE_WITHOUT_SIGNALS = """
import asyncio, signal, sys
del signal.SIGHUP
def refuse(self, *args):
    raise NotImplementedError
asyncio.SelectorEventLoop.add_signal_handler = refuse
from locus_code.engine.__main__ import main
raise SystemExit(main(["--model", "demo:coder"]))
"""


async def test_the_engine_starts_without_sighup_and_leaves_when_its_input_ends(home: Path) -> None:
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
    )
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        ENGINE_WITHOUT_SIGNALS,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=2**24,
    )
    wire = Wire(proc)
    try:
        answer = await wire.request("initialize", {"protocolVersion": 1}, timeout=20)
        assert answer["agentInfo"]["name"] == "locus-code"
    finally:
        # The client on Windows stops the engine this way: it closes the input and waits.
        code, said = await wire.close()
    assert code == 0, said
    assert "AttributeError" not in said


def test_the_signals_that_end_the_engine_are_the_ones_the_system_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert stdio._ending_signals() == [signal.SIGTERM, signal.SIGHUP, signal.SIGINT]
    monkeypatch.delattr(signal, "SIGHUP")
    assert stdio._ending_signals() == [signal.SIGTERM, signal.SIGINT]


# ------------------------------------------------------ 2: finding Git Bash --


def machine(monkeypatch: pytest.MonkeyPatch, path: list[str], files: list[str]) -> None:
    """A Windows machine with these folders on ``PATH`` and these files on its disk."""
    there = {ntpath.normcase(name) for name in files}
    monkeypatch.setattr(winproc, "_is_file", lambda name: ntpath.normcase(name) in there)
    monkeypatch.setenv("PATH", ";".join(path))
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("ProgramFiles", r"C:\Program Files")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\me\AppData\Local")
    for name in ("ProgramW6432", "ProgramFiles(x86)", winproc.GIT_BASH_VARIABLE):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("path", "files", "found"),
    [
        # The Git on PATH, wherever it was installed.
        ([r"D:\Tools\Git\cmd"], [r"D:\Tools\Git\cmd\git.exe", r"D:\Tools\Git\bin\bash.exe"], None),
        (
            [r"D:\Tools\Git\mingw64\bin"],
            [r"D:\Tools\Git\mingw64\bin\git.exe", r"D:\Tools\Git\bin\bash.exe"],
            r"D:\Tools\Git\bin\bash.exe",
        ),
        # Not on PATH at all: where the installer puts it.
        ([r"C:\Windows\System32"], [GIT + r"\bin\bash.exe", WSL_BASH], GIT + r"\bin\bash.exe"),
        (
            [],
            [r"C:\Users\me\AppData\Local\Programs\Git\bin\bash.exe"],
            r"C:\Users\me\AppData\Local\Programs\Git\bin\bash.exe",
        ),
        # Another POSIX bash, put on PATH after the one of Windows.
        (
            [r"C:\Windows\System32", r"C:\msys64\usr\bin"],
            [WSL_BASH, r"C:\msys64\usr\bin\bash.exe"],
            r"C:\msys64\usr\bin\bash.exe",
        ),
    ],
)
def test_git_bash_is_found_where_git_for_windows_puts_it(
    windows: pytest.MonkeyPatch, path: list[str], files: list[str], found: str | None
) -> None:
    machine(windows, path, files)
    assert winproc.git_bash() == (found or r"D:\Tools\Git\bin\bash.exe")


def test_the_bash_of_windows_itself_is_never_taken(windows: pytest.MonkeyPatch) -> None:
    # It is first on PATH and it is the only bash there is: it starts WSL.
    system = [WSL_BASH, r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\bash.exe"]
    machine(
        windows,
        [r"C:\Windows\System32", r"C:\Users\me\AppData\Local\Microsoft\WindowsApps"],
        system,
    )
    with pytest.raises(winproc.CommandNotStarted) as refused:
        winproc.git_bash()

    said = str(refused.value)
    assert "Git for Windows" in said and winproc.GIT_BASH_VARIABLE in said
    assert "No command was run" in said
    # The bash tool gives this one kind of error back as its result.
    assert isinstance(refused.value, ExecUnsupportedError)


def test_a_folder_named_relative_to_the_project_is_not_searched(
    windows: pytest.MonkeyPatch,
) -> None:
    # The current directory is the project: it must not be the one to choose the shell.
    machine(windows, [".", "tools", r"\bin"], [r".\bash.exe", r"tools\bash.exe", r"\bin\bash.exe"])
    with pytest.raises(winproc.CommandNotStarted):
        winproc.git_bash()


def test_the_person_can_name_their_git_bash(windows: pytest.MonkeyPatch) -> None:
    machine(windows, [], [r"E:\portable\git\bin\bash.exe", WSL_BASH])
    windows.setenv(winproc.GIT_BASH_VARIABLE, r"E:\portable\git\bin\bash.exe")
    assert winproc.git_bash() == r"E:\portable\git\bin\bash.exe"

    for wrong in (r"E:\nothing\bash.exe", WSL_BASH, "bash.exe"):
        winproc.git_bash.cache_clear()
        windows.setenv(winproc.GIT_BASH_VARIABLE, wrong)
        with pytest.raises(winproc.CommandNotStarted, match="LOCUS_CODE_GIT_BASH is set to"):
            winproc.git_bash()


# ------------------------------------------------ 2: starting a command --


class FakeApi:
    """Stands in for the Windows calls: keeps what was asked, and ends real processes."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.members: dict[int, list[int]] = {}
        self.refuse: set[str] = set()
        self._jobs = iter(range(100, 10_000))

    def _asked(self, name: str, *given: int) -> None:
        self.calls.append((name, *given))
        if name in self.refuse:
            raise OSError(f"{name} was refused")

    def named(self, name: str) -> list[tuple[Any, ...]]:
        return [call for call in self.calls if call[0] == name]

    def create_job(self) -> int:
        self._asked("create_job")
        job = next(self._jobs)
        self.members[job] = []
        return job

    def assign(self, job: int, pid: int) -> None:
        self._asked("assign", job, pid)
        self.members[job].append(pid)

    def resume(self, pid: int) -> None:
        self._asked("resume", pid)

    def terminate(self, job: int) -> None:
        self._asked("terminate", job)
        for pid in self.members[job]:
            # A job ends the shell and all it started in one step. A signal to a
            # process group of this machine does not: on a busy Mac the shell
            # outlives it for a moment often enough to start its next step. So
            # the shell is killed first, and then what it started.
            with contextlib.suppress(OSError):
                os.kill(pid, SIGKILL)
            with contextlib.suppress(OSError):
                KILLPG(pid, SIGKILL)

    def active(self, job: int) -> int:
        self._asked("active", job)
        alive = 0
        for pid in self.members[job]:
            with contextlib.suppress(OSError):
                KILLPG(pid, 0)
                alive += 1
        return alive

    def close(self, job: int) -> None:
        self._asked("close", job)


class FakeProcess:
    stdin = None

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.killed = False
        self.stdout = io.BytesIO()

    def kill(self) -> None:
        self.killed = True

    def wait(self, timeout: float | None = None) -> int:
        return 1


def started_with(
    patch: pytest.MonkeyPatch, api: FakeApi | None
) -> tuple[list[tuple[list[str], dict[str, Any]]], list[FakeProcess]]:
    """Git Bash is found, the Windows calls are ``api``, and nothing is really started.

    Returns what each shell was started with, and the shells: the first has pid 4242.
    """
    seen: list[tuple[list[str], dict[str, Any]]] = []
    processes: list[FakeProcess] = []

    def popen(argv: list[str], **options: Any) -> FakeProcess:
        seen.append((argv, options))
        if api is not None:
            api.calls.append(("popen",))
        processes.append(FakeProcess(4242 + len(processes)))
        return processes[-1]

    patch.setattr(winproc, "git_bash", lambda: GIT + r"\bin\bash.exe")
    patch.setattr(winproc, "_api", lambda: api)
    patch.setattr(winproc, "_popen", popen)
    patch.setattr(winproc, "_resume_refused", False)
    patch.setattr(winproc, "_left_open", [])
    return seen, processes


def test_a_command_starts_in_git_bash_apart_from_the_console_inside_a_job(
    windows: pytest.MonkeyPatch,
) -> None:
    api = FakeApi()
    seen, processes = started_with(windows, api)

    proc, job = winproc.start("echo 'a & del /q *'", cwd=r"C:\proj", env={"A": "1"}, stdin=False)

    assert [proc] == processes and job is not None
    ((argv, options),) = seen
    # bash -c, never cmd.exe; and the line is one fixed script, with the command beside it.
    assert argv == [GIT + r"\bin\bash.exe", "-c", winproc.RUN_FROM_ENVIRONMENT]
    assert "del" not in " ".join(argv)
    assert options["env"] == {"A": "1", winproc.COMMAND_VARIABLE: "echo 'a & del /q *'"}
    assert "shell" not in options
    assert options["cwd"] == r"C:\proj"
    assert options["stdin"] == subprocess.DEVNULL and options["stderr"] == subprocess.STDOUT
    # No window, not in the console group of the client, and not running yet.
    assert options["creationflags"] == 0x08000000 | 0x00000200 | 0x00000004
    # It is in the job before it runs its first instruction.
    assert api.calls == [("create_job",), ("popen",), ("assign", 100, 4242), ("resume", 4242)]


def test_without_a_job_the_command_starts_running_and_is_stopped_by_its_tree(
    windows: pytest.MonkeyPatch,
) -> None:
    killed: list[tuple[list[str], dict[str, Any]]] = []
    windows.setattr(winproc, "_run", lambda argv, **options: killed.append((argv, options)))
    windows.setenv("SYSTEMROOT", r"C:\Windows")

    for api in (None, FakeApi()):
        if api is not None:
            api.refuse.add("create_job")
        seen, _ = started_with(windows, api)
        proc, job = winproc.start("sleep 30", cwd=r"C:\proj", env={}, stdin=True)
        assert job is None
        # Not suspended: nothing would resume it.
        assert seen[0][1]["creationflags"] == 0x08000000 | 0x00000200
        assert seen[0][1]["stdin"] == subprocess.PIPE
        winproc.kill_tree(proc.pid, job)

    # By its full path: a taskkill.exe in the project is not the one that is run.
    taskkill = [r"C:\Windows\System32\taskkill.exe", "/T", "/F", "/PID", "4242"]
    assert [argv for argv, _ in killed] == [taskkill, taskkill]
    assert killed[0][1]["creationflags"] == 0x08000000


def test_a_shell_the_job_refuses_runs_without_it(windows: pytest.MonkeyPatch) -> None:
    api = FakeApi()
    api.refuse.add("assign")
    _, processes = started_with(windows, api)

    proc, job = winproc.start("true", cwd=r"C:\proj", env={}, stdin=False)

    assert job is None and [proc] == processes and not processes[0].killed
    assert api.calls[-2:] == [("close", 100), ("resume", 4242)]


def test_a_shell_that_cannot_be_let_run_is_ended_and_the_command_started_plainly(
    windows: pytest.MonkeyPatch,
) -> None:
    api = FakeApi()
    api.refuse.add("resume")
    seen, processes = started_with(windows, api)

    proc, job = winproc.start("true", cwd=r"C:\proj", env={"A": "1"}, stdin=False)

    # Left suspended the first would wait for ever, and hold the handles made for it.
    first, second = processes
    assert first.killed and first.stdout.closed and api.named("close") == [("close", 100)]
    assert proc is second and job is None and not second.killed
    assert [options["creationflags"] & 0x4 for _, options in seen] == [0x4, 0]
    assert seen[1][1]["env"] == {"A": "1", winproc.COMMAND_VARIABLE: "true"}

    # What was learned holds for the commands after it: no shell is ended to find it out again.
    api.calls.clear()
    proc, job = winproc.start("true", cwd=r"C:\proj", env={}, stdin=False)
    assert job is None and len(processes) == 3 and not processes[2].killed
    assert api.calls == [("popen",)]
    assert seen[2][1]["creationflags"] == 0x08000000 | 0x00000200


def test_a_shell_that_does_not_start_says_so_as_the_result_of_the_command(
    windows: pytest.MonkeyPatch,
) -> None:
    api = FakeApi()
    started_with(windows, api)

    def fails(argv: list[str], **options: Any) -> None:
        raise OSError(193, "%1 is not a valid Win32 application")

    windows.setattr(winproc, "_popen", fails)
    with pytest.raises(winproc.CommandNotStarted) as refused:
        winproc.start("true", cwd=r"C:\proj", env={}, stdin=False)
    assert "could not be started" in str(refused.value) and "bash.exe" in str(refused.value)
    assert api.named("close") == [("close", 100)], "the job made for it is given back"


def test_a_job_is_given_back_once_empty_and_is_not_touched_after_that() -> None:
    api = FakeApi()
    job = winproc.Job(api, api.create_job())
    api.members[100] = [os.getpgid(0)]  # something still runs in it: a server left behind

    assert job.settle() is False
    assert api.named("close") == []

    api.members[100] = []
    assert job.settle() is True
    assert job.settle() is True
    assert api.named("close") == [("close", 100)]
    # The system gives the same handle to another job: ending "it" would end that one.
    assert job.end() is True
    assert api.named("terminate") == []


@needs_bash
def test_the_shell_reads_the_command_from_the_environment_exactly_as_written() -> None:
    lines = [
        "printf '%s\\n' 'a\\\\b' \"c\\\\d\" e\\\\f",
        "echo \"it's\" 'a \"quoted\" word' $'tab\\there'",
        "echo one; echo two &&\n  echo three",
        "echo ${LOCUS_CODE_COMMAND-not inherited}; env | grep -c LOCUS_CODE_COMMAND; true",
        "exit 7",
    ]
    for line in lines:
        direct = subprocess.run([BASH, "-c", line], capture_output=True, check=False)
        through = subprocess.run(
            [BASH, "-c", winproc.RUN_FROM_ENVIRONMENT],
            env={**os.environ, winproc.COMMAND_VARIABLE: line},
            capture_output=True,
            check=False,
        )
        assert (through.returncode, through.stdout) == (direct.returncode, direct.stdout), line
    assert through.returncode == 7
    assert (
        b"not inherited\n0\n"
        in subprocess.run(
            [BASH, "-c", winproc.RUN_FROM_ENVIRONMENT],
            env={**os.environ, winproc.COMMAND_VARIABLE: lines[3]},
            capture_output=True,
            check=False,
        ).stdout
    )


# --------------------------------------------- 2: the calls themselves --


class FakeDll:
    """A library whose functions keep what they were called with."""

    def __init__(self, log: list[tuple[Any, ...]], answers: dict[str, Any]) -> None:
        self._log = log
        self._answers = answers
        self._functions: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        def function(*given: Any) -> Any:
            self._log.append((name, *given))
            answer = self._answers.get(name, 1)
            return answer(*given) if callable(answer) else answer

        return self._functions.setdefault(name, function)


def test_the_job_calls_are_the_ones_windows_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    log: list[tuple[Any, ...]] = []
    answers: dict[str, Any] = {"CreateJobObjectW": 77, "OpenProcess": 55, "NtResumeProcess": 0}

    def counted(job: int, kind: int, counts: Any, size: int, written: Any) -> int:
        counts._obj.ActiveProcesses = 3
        return 1

    answers["QueryInformationJobObject"] = counted
    dll = FakeDll(log, answers)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **options: dll, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: OSError(code, "denied"), raising=False)
    kernel = winproc._Kernel()

    assert kernel.create_job() == 77
    made, limited = log
    assert made == ("CreateJobObjectW", None, None)
    name, job, kind, limits, size = limited
    assert (name, job, kind) == ("SetInformationJobObject", 77, 9)
    # Everything in the job ends when the engine does, however the engine went.
    assert limits._obj.BasicLimitInformation.LimitFlags == 0x2000
    assert size == ctypes.sizeof(winproc._ExtendedLimits)

    log.clear()
    kernel.assign(77, 4242)
    kernel.resume(4242)
    kernel.terminate(77)
    assert kernel.active(77) == 3
    kernel.close(77)
    assert [call[:3] for call in log] == [
        ("OpenProcess", 0x0100 | 0x0001, False),
        ("AssignProcessToJobObject", 77, 55),
        ("CloseHandle", 55),
        ("OpenProcess", 0x0800, False),
        ("NtResumeProcess", 55),
        ("CloseHandle", 55),
        ("TerminateJobObject", 77, 1),
        ("QueryInformationJobObject", 77, 1),
        ("CloseHandle", 77),
    ]
    assert log[0][3] == 4242 and log[7][4] == ctypes.sizeof(winproc._Accounting)

    # A call the system refuses is an OSError, and the handle opened for it is given back.
    for refused, attempt in (
        ("AssignProcessToJobObject", lambda: kernel.assign(77, 4242)),
        ("TerminateJobObject", lambda: kernel.terminate(77)),
        ("OpenProcess", lambda: kernel.resume(4242)),
        ("CreateJobObjectW", kernel.create_job),
    ):
        answers[refused], kept = 0, answers.get(refused, 1)
        log.clear()
        with pytest.raises(OSError, match="denied"):
            attempt()
        answers[refused] = kept
        if refused == "AssignProcessToJobObject":
            assert log[-1] == ("CloseHandle", 55)
    answers["NtResumeProcess"] = -1073741790  # STATUS_ACCESS_DENIED
    with pytest.raises(OSError, match="0xc0000022"):
        kernel.resume(4242)


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="the sizes of a 64-bit system")
def test_the_structures_have_the_sizes_windows_gives_them() -> None:
    assert ctypes.sizeof(winproc._BasicLimits) == 64
    assert ctypes.sizeof(winproc._ExtendedLimits) == 144
    assert ctypes.sizeof(winproc._Accounting) == 48
    assert winproc._ExtendedLimits.BasicLimitInformation.offset == 0
    assert winproc._BasicLimits.LimitFlags.offset == 16
    assert winproc._Accounting.ActiveProcesses.offset == 40


def test_off_windows_there_are_no_job_calls_and_nothing_fails_for_it() -> None:
    assert winproc._api() is None
    with pytest.raises(OSError, match="Windows"):
        winproc._Kernel()


# --------------------------- 2 and 3: a command, from start to Esc, for real --


def with_real_bash(
    patch: pytest.MonkeyPatch,
) -> tuple[FakeApi, list[tuple[list[str], dict[str, Any]]]]:
    """The Windows branch end to end, with this machine's bash for Git Bash.

    A job is imitated by a process group, which is what the fake ends; the
    engine is left without ``os.killpg``, as on Windows.
    """
    api = FakeApi()
    seen: list[tuple[list[str], dict[str, Any]]] = []

    def popen(argv: list[str], **options: Any) -> subprocess.Popen[bytes]:
        seen.append((argv, dict(options)))
        options.pop("creationflags")
        return subprocess.Popen(argv, start_new_session=True, **options)

    patch.setattr(winproc, "git_bash", lambda: BASH)
    # The search path stays as this machine writes it: it is not a Windows one.
    patch.setattr(onpath, "without", lambda value, outside=None: value)
    patch.setattr(winproc, "_api", lambda: api)
    patch.setattr(winproc, "_popen", popen)
    patch.setattr(winproc, "_resume_refused", False)
    patch.setattr(winproc, "_left_open", [])
    patch.delattr(os, "killpg")
    return api, seen


def emptied(group: int, within: float = 5.0) -> bool:
    """Whether the process group ``group`` is empty within ``within`` seconds.

    Not asked once, at once: a member that was killed counts until its parent
    has collected it, and what a killed shell had started is collected by the
    machine's first process, a moment later.
    """
    deadline = time.monotonic() + within
    while time.monotonic() < deadline:
        try:
            KILLPG(group, 0)
        except OSError:
            return True
        time.sleep(0.01)
    return False


def waited_on(workspace: Workspace, command: str) -> tuple[threading.Thread, list[Any]]:
    """Run ``command`` as the agent's tool does, and return once it is running."""
    results: list[Any] = []
    thread = threading.Thread(target=lambda: results.append(workspace.run(command, timeout=30)))
    thread.start()
    deadline = time.monotonic() + 10
    while not workspace.waited() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert workspace.waited(), "the command started"
    time.sleep(0.3)
    return thread, results


@needs_bash
def test_a_command_runs_through_the_windows_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path, env={"FROM_SETTINGS": "yes"})
    (tmp_path / "sub").mkdir()
    with as_windows(monkeypatch) as patch:
        api, seen = with_real_bash(patch)

        line = 'echo "in $(basename "$PWD") with $FROM_SETTINGS"; echo \'a\\\\b\' >&2; exit 3'
        done = workspace.run(line, timeout=20)
        listed = workspace.exec("pwd", timeout=20, cwd="sub")

    assert (done.exit_code, done.timed_out) == (3, False)
    assert done.output == f"in {tmp_path.name} with yes\na\\\\b\n".encode()
    assert listed.output.strip().endswith(b"/sub")
    argv, options = seen[0]
    assert argv == [BASH, "-c", winproc.RUN_FROM_ENVIRONMENT]
    assert options["env"][winproc.COMMAND_VARIABLE] == line
    assert options["creationflags"] == 0x08000000 | 0x00000200 | 0x00000004
    assert len(api.named("assign")) == len(api.named("resume")) == 2
    # Nothing was left in either job, so both handles were given back.
    assert [call[1] for call in api.named("close")] == [100, 101]


@needs_bash
def test_esc_stops_a_command_and_what_it_started_where_there_are_no_signals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    mark = tmp_path / "second-step-ran"
    with as_windows(monkeypatch) as patch:
        api, _ = with_real_bash(patch)
        thread, results = waited_on(workspace, f"sleep 30; touch {mark}; echo finished")
        (handle, _) = workspace.waited()[0]
        child = workspace._shells[handle].proc

        began = time.monotonic()
        assert workspace.interrupt() == 1
        thread.join(10)

        assert not thread.is_alive()
        assert time.monotonic() - began < 5
    # Through the job: the shell and the sleep it had started went in one step.
    assert api.named("terminate")[0] == ("terminate", 100)
    assert child.poll() is not None
    assert not mark.exists()
    assert b"finished" not in results[0].output
    assert emptied(child.pid), "nothing of the group is left"


@needs_bash
def test_a_command_past_its_time_and_a_closed_session_end_what_was_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    with as_windows(monkeypatch) as patch:
        api, _ = with_real_bash(patch)

        late = workspace.exec("sleep 30 & sleep 30; echo late", timeout=0.5)
        assert late.timed_out and b"late" not in late.output
        assert api.named("terminate") == [("terminate", 100)]

        job = workspace.start_background("sleep 30 & wait")
        time.sleep(0.3)
        workspace._stop()
        assert ("terminate", 101) in api.calls
        deadline = time.monotonic() + 5
        while workspace._shells[job.handle].running and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not workspace._shells[job.handle].running


@needs_bash
def test_a_server_left_behind_keeps_its_job_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    with as_windows(monkeypatch) as patch:
        api, _ = with_real_bash(patch)
        done = workspace.run("sleep 30 >/dev/null 2>&1 & echo started", timeout=20)
        assert done.output == b"started\n"
        # The command is over and the server runs on: closing the job would end it.
        assert api.named("close") == []
        workspace.run("true", timeout=20)
        assert [call[1] for call in api.named("close")] == [101]

        # Once the server is gone its job is given back, when the next command starts.
        api.terminate(100)
        deadline = time.monotonic() + 5
        while api.active(100) and time.monotonic() < deadline:
            time.sleep(0.01)
        workspace.run("true", timeout=20)
        assert [call[1] for call in api.named("close")] == [101, 100, 102]
        assert winproc._left_open == []


def test_without_git_bash_the_command_is_not_run_and_the_person_is_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    with as_windows(monkeypatch) as patch:
        machine(patch, [r"C:\Windows\System32"], [WSL_BASH])
        with pytest.raises(ExecUnsupportedError) as refused:
            workspace.run("echo hi", timeout=5)
    assert "Install Git for Windows" in str(refused.value)
    assert workspace.waited() == []


@needs_bash
async def test_the_bash_tool_runs_the_command_or_says_what_to_install(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="bypass"
    )
    try:
        bash = next(tool for tool in session.harness.tools if tool.name == "bash")
        with as_windows(monkeypatch) as patch:
            machine(patch, [r"C:\Windows\System32"], [WSL_BASH])
            refused = await bash.fn(command="echo hi")
        with as_windows(monkeypatch) as patch:
            api, _ = with_real_bash(patch)
            ran = await bash.fn(command='echo "in $(basename "$PWD")"; exit 4')
    finally:
        await session.close()

    # The model reads this as the result of its command, and can tell the person.
    assert refused.startswith("No command was run.") and "Install Git for Windows" in refused
    assert "in project" in ran and "4" in ran
    assert api.named("assign") and api.named("resume")


def test_a_group_is_not_asked_after_where_there_are_none(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _group_alive(os.getpgid(0)) is True
    monkeypatch.delattr(os, "killpg")
    assert _group_alive(os.getpgid(0)) is False


@needs_bash
async def test_a_check_of_a_suite_runs_in_git_bash_and_is_ended_by_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with as_windows(monkeypatch) as patch:
        api, seen = with_real_bash(patch)
        # Written for a POSIX shell, as a suite's checks are: cmd.exe would not read it so.
        passed = await evals._shell('test -n "$LOCUS_PYTHON" && echo seen', tmp_path, 10)
        failed = await evals._shell("echo seen; echo wrong >&2; exit 3", tmp_path, 10)
        late = await evals._shell("sleep 30", tmp_path, 0.3)

    assert passed.passed and passed.output == ""
    assert not failed.passed and failed.output == "seen\nwrong\nexit 3"
    assert not late.passed and "still running after 0.3 seconds" in late.output
    # Each in the shell the agent's own commands run in, and the late one ended with its job.
    assert [argv for argv, _ in seen] == [[BASH, "-c", winproc.RUN_FROM_ENVIRONMENT]] * 3
    assert len(api.named("terminate")) == 1


async def test_a_check_says_so_where_there_is_no_git_bash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def none() -> str:
        raise winproc.CommandNotStarted(winproc.NO_GIT_BASH)

    with as_windows(monkeypatch) as patch:
        patch.setattr(winproc, "git_bash", none)
        done = await evals._shell("true", tmp_path, 5)

    assert not done.passed
    assert "Install Git for Windows" in done.output and done.output.endswith("not started")


# ------------------------------------------- 5: the command safety check --

WINDOWS_NAMES = [
    ("git.exe push origin main", "git push origin main"),
    ("GIT push origin main", "git push origin main"),
    ("Git.EXE push origin main", "git push origin main"),
    ('"C:\\Program Files\\Git\\cmd\\git.exe" push origin main', "git push origin main"),
    ("C:/Git/cmd/git.exe push origin main", "git push origin main"),
    ("/c/Git/cmd/git push origin main", "git push origin main"),
    ("npm.cmd install left-pad", "npm install left-pad"),
    ("build.bat --all", "build --all"),
    ("echo hi && TOUCH.COM x", "touch x"),
    ('"git. " push origin main', "git push origin main"),
]

#: Handed to a wrapper or to ``find -exec``: a deny rule and the floor must still find them.
WRAPPED_WINDOWS_NAMES = [
    ("env FOO=1 RM.EXE -rf build", "rm -rf build"),
    ("timeout 5 'C:\\Program Files\\Git\\cmd\\git.exe' push", "git push"),
    ("find . -exec 'C:\\tools\\Shred.exe' {} ;", "shred '{}'"),
    ("xargs Curl.EXE -O", "curl -O"),
]


@pytest.mark.parametrize(("line", "found"), WINDOWS_NAMES)
def test_a_program_is_found_by_its_bare_name_however_windows_spells_it(
    windows: pytest.MonkeyPatch, line: str, found: str
) -> None:
    read = inspect(line)
    assert found in read.candidates, read.candidates
    # Spelled another way than by its bare name, the line is not approved by itself.
    assert not read.plain


@pytest.mark.parametrize(("line", "found"), WRAPPED_WINDOWS_NAMES)
def test_a_program_handed_to_a_wrapper_is_found_by_its_bare_name_too(
    windows: pytest.MonkeyPatch, line: str, found: str
) -> None:
    assert found in inspect(line).candidates


def test_plain_names_stay_plain_and_the_shell_s_own_words_keep_their_meaning(
    windows: pytest.MonkeyPatch,
) -> None:
    for line in ("git status", "ls -la src", "echo hi; pwd", "[ -f x ]"):
        assert inspect(line).plain, line
    assert "which evaluates text" in inspect(". ./setup.sh").why
    assert "which evaluates text" in inspect("EVAL ls").why


OPAQUE_ON_WINDOWS = [
    "cmd /c del x",
    "cmd.exe /c del /q *",
    "CMD /C rd /s /q build",
    "powershell -Command Remove-Item x",
    "PowerShell.exe -NoProfile -Command Remove-Item x",
    "pwsh -c 'rm x'",
    "wsl rm -rf x",
    "winpty python",
    "start notepad",
    '"C:\\Windows\\System32\\cmd.exe" /c del x',
    "env cmd /c del x",
    "timeout 5 powershell -Command Remove-Item x",
    "find . -exec cmd /c del {} ;",
    "bash -c 'cmd /c del x'",
    "sh -c \"bash -c 'wsl rm x'\"",
    "ls; cmd /c del x",
]


@pytest.mark.parametrize("line", OPAQUE_ON_WINDOWS)
def test_a_program_that_runs_another_command_language_is_not_read_past(
    windows: pytest.MonkeyPatch, line: str
) -> None:
    read = inspect(line)
    assert not read.accountable
    assert any("a language this check does not read" in why for why in read.opaque), read.opaque


def test_elsewhere_these_lines_read_as_they_did() -> None:
    _forget()
    for line in ("cmd /c del x", "start notepad", "wsl rm -rf x", "winpty python"):
        assert inspect(line).plain, line
    assert inspect("git.exe push").candidates == ("git.exe push",)
    assert inspect("GIT push").plain
    assert always_rule_for_command("start server") == ("Bash(start:*)", "start commands")
    assert not base.runs_anything("cmd") and base.runs_anything("powershell")


def settings(project: Path, **data: Any) -> None:
    directory = project / ".locus"
    directory.mkdir(exist_ok=True)
    (directory / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    trust(project)


def decided(session: Session, command: str) -> tuple[str, str]:
    """What the gate makes of a command line. Nothing is run."""
    action = session.harness.specs["bash"]("bash", {"command": command})
    call = Pending(
        tool="bash",
        arguments={"command": command},
        kind=str(action.kind),
        tags=frozenset(action.tags),
        asset=str(action.asset),
    )
    decision = session.gate.decide(call)
    return decision.outcome, decision.by


async def test_the_rules_and_the_floor_hold_for_windows_names_and_shells(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings(project, permissions={"deny": ["Bash(git push:*)"], "allow": ["Bash(npm:*)"]})
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    try:
        with as_windows(monkeypatch):
            for line in ("git.exe push", "GIT push origin", '"C:\\Git\\cmd\\git.exe" push'):
                assert decided(session, line) == ("deny", "rule"), line
            # What cmd or PowerShell is told to run cannot be held against the deny rule.
            for line in ('cmd /c "git push"', "powershell -Command git push", "wsl git push"):
                assert decided(session, line) == ("ask", "guard"), line
            # Never run, by any name; and a pattern does not cover a name it did not spell.
            assert decided(session, "RM.EXE -rf /") == ("deny", "floor")
            assert decided(session, "env RM.EXE -rf /") == ("deny", "floor")
            assert decided(session, "timeout 9 GIT.EXE push") == ("deny", "rule")
            assert decided(session, "npm install") == ("allow", "rule")
            assert decided(session, "NPM.CMD install") != ("allow", "rule")
    finally:
        await session.close()


def test_dont_ask_again_covers_the_exact_line_only_for_these(windows: pytest.MonkeyPatch) -> None:
    for line in ("cmd /c dir", "CMD.EXE /c dir", "start notepad", "wsl ls", "git.exe status"):
        assert always_rule_for_command(line) == (f"Bash({line})", "this exact command"), line
    assert always_rule_for_command("git status") == ("Bash(git status:*)", "git status commands")
    for program in ("cmd", "CMD.EXE", "Start", "wsl.exe", "winpty", "PowerShell.exe", "RM.EXE"):
        assert base.runs_anything(program), program
    assert not base.runs_anything("git.exe")


# ---------------------------------------------------------- 6: path rules --

PROJECT = cast("Path", PureWindowsPath(r"C:\proj"))


def windows_rules(patch: pytest.MonkeyPatch, **lists: list[str]) -> rulesets._Paths:
    """Rules of a project at ``C:\\proj``, prepared as the gate prepares them."""
    # Nothing is a link on this imitated disk.
    patch.setattr(os.path, "realpath", lambda path, **options: ntpath.normpath(path))
    patch.setattr(Path, "home", classmethod(lambda cls: PureWindowsPath(r"C:\Users\me")))
    problems: list[str] = []
    rules = rules_from_settings(lists, PROJECT, problems)
    assert not problems
    return rulesets._Paths.of(rules, PROJECT)


def asked(paths: rulesets._Paths, tool: str, path: str) -> str | None:
    """What the rules say about ``path``, through the gate's own weighing of its names."""
    gate = SimpleNamespace(_names=lambda name: ([name], [rulesets._fold(name)]))
    match = targets._path_match(cast("Any", gate), paths, tool, path)
    return None if match is None else f"{match.outcome}: {match.rule}"


@pytest.mark.parametrize(
    "rule",
    [
        "Read(./secrets/**)",
        "Read(secrets/**)",
        "Read(/secrets/**)",
        "Read(.\\secrets\\**)",
        "Read(//C:/proj/secrets/**)",
        "Read(C:/proj/secrets/**)",
        "Read(C:\\proj\\secrets\\**)",
        "Read(//proj/secrets/**)",
        "Read(**/key.pem)",
        "Read(*.pem)",
        "Read(secrets/*.pem)",
    ],
)
def test_a_path_rule_with_a_folder_in_it_covers_a_windows_path(
    windows: pytest.MonkeyPatch, rule: str
) -> None:
    paths = windows_rules(windows, deny=[rule])
    for path in (
        r"C:\proj\secrets\key.pem",
        r"c:\PROJ\Secrets\KEY.PEM",
        "C:/proj/secrets/key.pem",
        r"C:\proj\src\..\secrets\key.pem",
    ):
        assert asked(paths, "read", path) == f"deny: {rule}", path
    assert asked(paths, "read", r"C:\proj\src\app.py") is None
    assert asked(paths, "read", r"D:\proj\secrets\notes.txt") is None


def test_a_pattern_is_read_on_windows_as_it_is_everywhere_else(
    windows: pytest.MonkeyPatch,
) -> None:
    paths = windows_rules(
        windows,
        allow=["Edit(src/*.py)", "Read(~/notes/**)"],
        ask=["Edit(docs/**)"],
        deny=["Edit(src/gen?.py)", "Bash(rm:*)", "WebFetch(domain:example.com)"],
    )
    assert asked(paths, "edit", r"C:\proj\src\app.py") == "allow: Edit(src/*.py)"
    # ``*`` stays inside one folder, and the strongest outcome wins.
    assert asked(paths, "edit", r"C:\proj\src\deep\app.py") is None
    assert asked(paths, "edit", r"C:\proj\src\gen1.py") == "deny: Edit(src/gen?.py)"
    assert asked(paths, "write", r"C:\proj\docs\a\b.md") == "ask: Edit(docs/**)"
    assert asked(paths, "edit", r"C:\proj\docs") == "ask: Edit(docs/**)"
    assert asked(paths, "read", r"C:\Users\me\notes\todo.md") == "allow: Read(~/notes/**)"
    assert asked(paths, "read", r"C:\Users\you\notes\todo.md") is None


def test_an_allow_rule_must_hold_under_the_name_the_file_was_given(
    windows: pytest.MonkeyPatch,
) -> None:
    # As on a Mac: a rule for ``Src`` is not taken to allow ``src``, but a deny is.
    allowed = windows_rules(windows, allow=["Read(Src/**)"])
    assert asked(allowed, "read", r"C:\proj\Src\a.py") == "allow: Read(Src/**)"
    assert asked(allowed, "read", r"C:\proj\src\a.py") is None
    denied = windows_rules(windows, deny=["Read(Src/**)"])
    assert asked(denied, "read", r"C:\proj\src\a.py") == "deny: Read(Src/**)"
    # The drive letter is no part of that: it has one spelling.
    assert asked(allowed, "read", r"c:\proj\Src\a.py") == "allow: Read(Src/**)"


def test_case_is_always_set_aside_on_windows(windows: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Asking the disk would say otherwise here, and is not what settles it there.
    windows.setattr(os.path, "samefile", lambda one, other: False)
    assert rulesets._ignores_case(str(tmp_path / "Secrets")) is True


# ---------------------------------------------------------- 7: file addresses --


def windows_addresses(patch: pytest.MonkeyPatch) -> None:
    """``url2pathname`` as ``urllib.request`` has it on Windows."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        import nturl2path
    patch.setattr(winpaths, "url2pathname", nturl2path.url2pathname)


def test_a_file_address_with_a_drive_is_a_windows_path(windows: pytest.MonkeyPatch) -> None:
    windows_addresses(windows)
    assert winpaths.uri_path("file:///C:/proj/src/app.py") == r"C:\proj\src\app.py"
    assert winpaths.uri_path("file:///c:/My%20Project/a%23b.py") == r"C:\My Project\a#b.py"
    assert winpaths.uri_path("file://server/share/app.py") == r"\\server\share\app.py"
    assert winpaths.uri_path("file://localhost/C:/proj/app.py") == r"C:\proj\app.py"
    # No Windows path has a second colon: taken as text, never an error.
    assert winpaths.uri_path("file:///C:/proj/a:b.py") == "/C:/proj/a:b.py"

    link = SimpleNamespace(type="resource_link", uri="file:///C:/proj/src/app.py", name="app.py")
    assert content._block(link) == {"type": "file", "path": r"C:\proj\src\app.py", "name": "app.py"}
    embedded = SimpleNamespace(
        type="resource", resource=SimpleNamespace(text="x = 1", uri="file:///C:/proj/a%20b.py")
    )
    assert content._block(embedded)["name"] == r"C:\proj\a b.py"
    assert lsp._path_of("file:///C:/proj/src/app.py") == r"C:\proj\src\app.py"


def test_a_file_address_elsewhere_reads_as_it_did() -> None:
    assert winpaths.uri_path("file:///proj/My%20Project/app.py") == "/proj/My Project/app.py"
    assert lsp._path_of("file:///C:/proj/app.py") == "/C:/proj/app.py"
    assert lsp._path_of("untitled:Untitled-1") == "untitled:Untitled-1"


# ------------------------------------------------------- 8: piped input --


@contextlib.contextmanager
def piped(monkeypatch: pytest.MonkeyPatch, encoding: str = "utf-8") -> Iterator[int]:
    """Standard input is a pipe, which ``select`` refuses as on Windows; yields its other end."""
    read_end, write_end = os.pipe()
    stream = os.fdopen(read_end, "r", encoding=encoding)

    def refuses(*given: Any) -> None:
        raise OSError(10038, "An operation was attempted on something that is not a socket")

    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(select, "select", refuses)
    try:
        yield write_end
    finally:
        with contextlib.suppress(OSError):
            os.close(write_end)
        stream.close()


def test_piped_input_is_read_on_windows_without_asking_the_pipe(
    windows: pytest.MonkeyPatch,
) -> None:
    with piped(windows) as pipe:

        def writes() -> None:
            os.write(pipe, "diff --git a/café b/café\r\n".encode())
            time.sleep(0.2)
            os.write(pipe, b"+one more line\r\n")
            os.close(pipe)

        threading.Thread(target=writes).start()
        # All of it, however long the rest takes, with the line ends of a text stream.
        assert entry._piped_input(wait=False) == "diff --git a/café b/café\n+one more line"


def test_a_pipe_that_stays_silent_does_not_hang_the_run_on_windows(
    windows: pytest.MonkeyPatch,
) -> None:
    windows.setattr(entry, "PIPE_WAIT_SECONDS", 0.2)
    with piped(windows):
        began = time.monotonic()
        assert entry._piped_input(wait=False) == ""
        assert time.monotonic() - began < 2


def test_a_pipe_closed_without_a_word_is_no_input_on_windows(windows: pytest.MonkeyPatch) -> None:
    with piped(windows) as pipe:
        os.close(pipe)
        assert entry._piped_input(wait=False) == ""


# ------------------------------------------- 9: text in and out, as UTF-8 --


def test_output_is_utf8_on_windows_whatever_the_code_page(windows: pytest.MonkeyPatch) -> None:
    raw_out, raw_in = io.BytesIO(), io.BytesIO("naïve → ✓\n".encode())
    windows.setattr(sys, "stdout", io.TextIOWrapper(raw_out, encoding="cp1252"))
    windows.setattr(sys, "stdin", io.TextIOWrapper(raw_in, encoding="cp1252"))

    entry._utf8_streams()
    sys.stdout.write("résumé ✓ 日本語\n")
    sys.stdout.flush()

    assert raw_out.getvalue().decode("utf-8") == "résumé ✓ 日本語\n"
    assert sys.stdin.read() == "naïve → ✓\n"


def test_elsewhere_the_streams_are_left_as_they_are(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.TextIOWrapper(io.BytesIO(), encoding="latin-1")
    monkeypatch.setattr(sys, "stdout", stream)
    entry._utf8_streams()
    assert stream.encoding == "latin-1"


def program(folder: Path, name: str, printed: bytes) -> str:
    """A program that prints these bytes, whatever it is asked."""
    path = folder / name
    octal = "".join(f"\\{byte:03o}" for byte in printed)
    path.write_text(f"#!/bin/sh\nprintf '{octal}'\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_what_git_and_other_programs_print_is_read_as_utf8_and_never_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Bytes that are no UTF-8, as a name in another code page is.
    program(tmp_path, "git", b"topic\xe9-branch\n")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    # The project is another folder than the one git is installed in.
    project = tmp_path / "project"
    project.mkdir()

    assert instructions.git_branch(project) == "topic\ufffd-branch"
    assert instructions.git_root(project) == Path("topic\ufffd-branch")
    assert worktrees._run(project, "status").stdout == "topic\ufffd-branch\n"

    node.node_version.cache_clear()
    assert node.node_version(program(tmp_path, "node", b"v22.14.0 \xff\n")) == (22, 14)
    node.node_version.cache_clear()
    assert zoom._run([program(tmp_path, "magick", b"640x480 \xff\n")]) == "640x480 \ufffd\n"


# --------------------------------------------------- 9: Ctrl+C without -p's loop --


class LoopWithoutSignals:
    """The event loop of Windows, as far as signals go."""

    def __init__(self) -> None:
        self.scheduled: list[Callable[[], None]] = []

    def add_signal_handler(self, signum: int, callback: Callable[[], None]) -> None:
        raise NotImplementedError

    def call_soon_threadsafe(self, callback: Callable[[], None]) -> None:
        self.scheduled.append(callback)


def test_ctrl_c_reaches_a_run_whose_event_loop_takes_no_signal_handlers() -> None:
    loop = LoopWithoutSignals()
    interrupted: list[bool] = []
    before = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)

    undo = headless._on_signals(cast("Any", loop), lambda: interrupted.append(True))
    try:
        assert signal.getsignal(signal.SIGINT) not in (before[0], signal.SIG_DFL, signal.SIG_IGN)
        # Ctrl+C: no KeyboardInterrupt ends the run; the loop is told to cancel the turn.
        signal.raise_signal(signal.SIGINT)
        assert len(loop.scheduled) == 1
        loop.scheduled[0]()
        assert interrupted == [True]
    finally:
        undo()
    assert (signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)) == before


async def test_a_loop_that_takes_signal_handlers_is_given_them_as_before() -> None:
    loop = asyncio.get_running_loop()
    before = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    called: list[bool] = []

    undo = headless._on_signals(loop, lambda: called.append(True))
    try:
        signal.raise_signal(signal.SIGINT)
        await asyncio.sleep(0.05)
        assert called == [True]
        undo()  # nothing of Python's own was replaced, so nothing is put back
        signal.raise_signal(signal.SIGINT)
        await asyncio.sleep(0.05)
        assert called == [True, True]
    finally:
        loop.remove_signal_handler(signal.SIGINT)
        loop.remove_signal_handler(signal.SIGTERM)
        signal.signal(signal.SIGINT, before[0])
        signal.signal(signal.SIGTERM, before[1])


def test_the_launcher_waits_for_the_client_through_a_ctrl_c(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = signal.getsignal(signal.SIGINT)
    during: list[Any] = []

    def client(command: list[str]) -> int:
        during.append(signal.getsignal(signal.SIGINT))
        return 3

    monkeypatch.setattr(subprocess, "call", client)
    assert entry._wait_for_client(["node", "cli.js"]) == 3
    assert during == [signal.SIG_IGN]
    assert signal.getsignal(signal.SIGINT) is before


# ------------------------------------------------- 9: the oci program --


async def test_the_oci_program_is_started_by_the_path_it_was_found_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[tuple[str, ...]] = []

    class Done:
        returncode = 0

        async def communicate(self) -> tuple[bytes, None]:
            return b"ok\n", None

    async def start(*command: str, **options: Any) -> Done:
        started.append(command)
        return Done()

    shim = r"C:\Users\me\AppData\Roaming\Python\Scripts\oci.cmd"
    monkeypatch.setattr(onpath, "find", lambda name, **_: shim if name == "oci" else None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)

    assert await oci.oci_session_valid("WORK") is True
    assert started[0][0] == shim and started[0][1:3] == ("session", "validate")
    # A program that is not on PATH is not started by its name alone.
    assert await oci._run(["oci-missing", "x"], 5) == (127, "oci-missing was not found on PATH")
    assert len(started) == 1


# ------------------------------------------------- 9: what the model is told --


def test_the_model_is_told_the_shell_and_how_paths_are_written_on_windows(
    windows: pytest.MonkeyPatch,
) -> None:
    cwd = cast("Path", PureWindowsPath(r"C:\Users\me\My Project"))
    block = prompt.environment_block(
        cwd=cwd, model="demo:coder", branch="main", is_git=True, workspace_label="your machine"
    )
    assert r"- Working directory: C:\Users\me\My Project" in block
    assert "Git Bash" in block and "not in cmd or PowerShell syntax" in block
    assert "`/c/Users/me/My Project`" in block
    assert "the file tools take Windows paths" in block


def test_elsewhere_the_model_is_told_nothing_about_windows(tmp_path: Path) -> None:
    block = prompt.environment_block(
        cwd=tmp_path, model="demo:coder", branch=None, is_git=False, workspace_label="your machine"
    )
    assert "Git Bash" not in block and "Windows" not in block
    assert block.splitlines()[-1] == "- Commands run in: your machine"


def test_how_windows_writes_a_path_and_a_program() -> None:
    assert winpaths.slashed(r"c:\Proj\a b.py") == "C:/Proj/a b.py"
    assert winpaths.slashed(r"\\server\share\x") == "//server/share/x"
    assert winpaths.bash_path(r"C:\Users\me\project") == "/c/Users/me/project"
    assert winpaths.bash_path(r"\\server\share\x") == "//server/share/x"
    for word, name in (
        (r"C:\Git\cmd\GIT.EXE", "git"),
        ("C:cmd.exe", "cmd"),
        ("/usr/bin/rm", "rm"),
        ("Deploy.CMD", "deploy"),
        ("cmd.exe.", "cmd"),
        ("script.sh", "script.sh"),
        (".exe", ".exe"),
        (".", "."),
        ("[", "["),
    ):
        assert winpaths.program_name(word) == name, word
    assert winpaths.names_folder(r"tools\x") and winpaths.names_folder("C:x")
    assert not winpaths.names_folder("git") and not winpaths.names_folder(":")
