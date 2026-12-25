# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows: the shell a command runs in, and stopping a command with everything it started.

On macOS and Linux the SDK starts a command with ``/bin/sh`` in a process group
of its own, and stops it by signalling the group. Windows has no ``/bin/sh``, no
process groups to signal and no signal to send. What takes their place:

**The shell is Git Bash.** The command safety check reads POSIX shell, so the
shell that runs a command has to be one. ``cmd.exe`` reads the same line
differently, and a check that reads one language while another runs it is no
check. :func:`git_bash` finds the ``bash.exe`` of Git for Windows and never
takes the one in ``System32``, which opens a Linux system (WSL) with other
files and other programs.

**The command travels in the environment.** Between this process and the shell
the command line is taken apart again, by rules that are not the shell's own
and differ between the programs that apply them. The command line is therefore
one fixed script, and the shell evaluates the text it finds in a variable:
exactly the text the safety check read.

**No console is shared.** A command gets no window and none of the client's
console, so it cannot read the keys typed into the client or write over its
screen.

**A job holds what the command starts.** The shell is created suspended, put
into a job object and only then resumed, so every process it starts is in the
job from its first instruction. Ending the job ends them all at once, and the
system ends the job when this process is gone, however it went. Where the job
cannot be used, ``taskkill /T /F`` ends the process tree instead.

Nothing here is reached on another system: callers ask
:func:`~locus_code.engine.winpaths.on_windows` first.
"""

from __future__ import annotations

import contextlib
import ctypes
import ntpath
import os
import subprocess
import sys
import threading
from collections.abc import Iterator, Mapping
from ctypes import wintypes
from functools import lru_cache
from typing import Any, Protocol

from locus.harness.backend import ExecUnsupportedError

from locus_code.engine import onpath

#: A process started with these has no console window and is not in the console
#: group of the client, so a Ctrl+C typed there is not sent to it.
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

#: Started, but not running yet: nothing happens in it until it is resumed.
CREATE_SUSPENDED = 0x00000004

#: The variable that names the person's Git Bash when it is where nothing below looks.
GIT_BASH_VARIABLE = "LOCUS_CODE_GIT_BASH"

#: The variable the command is handed to the shell in.
COMMAND_VARIABLE = "LOCUS_CODE_COMMAND"

#: What the shell is started with. The variable is taken out of the environment
#: first, so that the command and the programs it starts do not inherit it.
RUN_FROM_ENVIRONMENT = (
    f'__locus_command=${COMMAND_VARIABLE}; unset {COMMAND_VARIABLE}; eval "$__locus_command"'
)

#: How long ``taskkill`` gets to end a process tree.
TASKKILL_SECONDS = 10.0

NO_GIT_BASH = (
    "No command was run. Commands are set to run in Git Bash, and no Git Bash was found on "
    "this machine. Install Git for Windows (https://gitforwindows.org) and start Locus Code "
    f"again, set {GIT_BASH_VARIABLE} to the full path of its bash.exe, or run commands in "
    'PowerShell with "shell": "powershell" in the settings. The file tools work without it. '
    "Tell the user; do not try another way to run commands."
)


class CommandNotStarted(ExecUnsupportedError):
    """A command could not be started. The message is written for the model and the person.

    The one kind of error the ``bash`` tool gives back as its result.
    """

    def __str__(self) -> str:
        return str(self.label)


# ---------------------------------------------------------------- Git Bash --


def _is_file(path: str) -> bool:
    return os.path.isfile(path)


def _path_folders(environ: Mapping[str, str]) -> Iterator[str]:
    """The folders on ``PATH`` that are named in full and lie outside the project.

    A folder named relative to the current directory is skipped, and so is
    one named in full that lies inside it: the current directory is the
    project, and a project must not choose the shell.
    """
    for entry in environ.get("PATH", "").split(";"):
        folder = entry.strip().strip('"')
        if not (folder and ntpath.isabs(folder) and ntpath.splitdrive(folder)[0]):
            continue
        if onpath.inside(folder):
            continue
        yield folder


def _opens_wsl(path: str, environ: Mapping[str, str]) -> bool:
    r"""Whether ``path`` is the ``bash.exe`` Windows itself comes with.

    That one starts a Linux system (WSL): another file tree, other programs,
    and none of what the safety check knows about this machine.
    """
    folded = ntpath.normcase(ntpath.normpath(path))
    system = ntpath.normcase(ntpath.normpath(environ.get("SYSTEMROOT") or r"C:\Windows"))
    return folded.startswith(system + "\\") or "\\windowsapps\\" in folded


def _candidates(environ: Mapping[str, str]) -> Iterator[str]:
    """Where the Git Bash may be, the likeliest place first."""
    # The Git on PATH is the one the person uses. Its git.exe is in <Git>\cmd,
    # <Git>\bin or <Git>\mingw64\bin, and the shell is <Git>\bin\bash.exe.
    for folder in _path_folders(environ):
        if _is_file(ntpath.join(folder, "git.exe")):
            parent = ntpath.dirname(folder)
            yield ntpath.join(parent, "bin", "bash.exe")
            yield ntpath.join(ntpath.dirname(parent), "bin", "bash.exe")
    # Where its installer puts it: for everyone, or for this person alone.
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        if environ.get(variable):
            yield ntpath.join(environ[variable], "Git", "bin", "bash.exe")
    if environ.get("LOCALAPPDATA"):
        yield ntpath.join(environ["LOCALAPPDATA"], "Programs", "Git", "bin", "bash.exe")
    # A bash somebody put on PATH: another POSIX shell (MSYS2, Cygwin).
    for folder in _path_folders(environ):
        yield ntpath.join(folder, "bash.exe")


@lru_cache(maxsize=1)
def git_bash() -> str:
    """The ``bash.exe`` commands run in.

    Raises:
        CommandNotStarted: None was found. The message names Git for Windows
            and says what to install or set.
    """
    environ = os.environ
    named = environ.get(GIT_BASH_VARIABLE, "").strip().strip('"')
    if named:
        if ntpath.isabs(named) and _is_file(named) and not _opens_wsl(named, environ):
            return named
        raise CommandNotStarted(
            f"No command was run. {GIT_BASH_VARIABLE} is set to {named}, which is not the "
            "bash.exe of Git for Windows: it has to be the full path of that file, and the "
            "bash.exe in the Windows folder starts WSL instead. Tell the user to correct "
            "the variable or to unset it."
        )
    for candidate in _candidates(environ):
        if not _opens_wsl(candidate, environ) and _is_file(candidate):
            return candidate
    raise CommandNotStarted(NO_GIT_BASH)


# ---------------------------------------------------------------- the job --


class Api(Protocol):
    """The Windows calls a job takes. Each raises ``OSError`` when the system refuses."""

    def create_job(self) -> int:
        """A new job that the system ends when its last handle is closed."""

    def assign(self, job: int, pid: int) -> None:
        """Put the process ``pid`` into ``job``."""

    def resume(self, pid: int) -> None:
        """Let a process that was created suspended run."""

    def terminate(self, job: int) -> None:
        """End every process in ``job`` now."""

    def active(self, job: int) -> int:
        """How many processes in ``job`` are still alive."""

    def close(self, job: int) -> None:
        """Give the handle back. The system ends what is still in the job."""


_KILL_ON_JOB_CLOSE = 0x00002000
_EXTENDED_LIMIT_INFORMATION = 9
_BASIC_ACCOUNTING_INFORMATION = 1
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_SUSPEND_RESUME = 0x0800


class _BasicLimits(ctypes.Structure):
    """``JOBOBJECT_BASIC_LIMIT_INFORMATION``."""

    _fields_ = (
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    )


class _IoCounters(ctypes.Structure):
    """``IO_COUNTERS``."""

    _fields_ = (
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    )


class _ExtendedLimits(ctypes.Structure):
    """``JOBOBJECT_EXTENDED_LIMIT_INFORMATION``."""

    _fields_ = (
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )


class _Accounting(ctypes.Structure):
    """``JOBOBJECT_BASIC_ACCOUNTING_INFORMATION``."""

    _fields_ = (
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", ctypes.c_uint32),
        ("TotalProcesses", ctypes.c_uint32),
        ("ActiveProcesses", ctypes.c_uint32),
        ("TotalTerminatedProcesses", ctypes.c_uint32),
    )


class _Kernel:
    """The calls, made through ``ctypes``. Nothing in here exists on another system."""

    _kernel: Any
    _resume: Any

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("job objects are a Windows facility")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle, dword, pointer = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p
        signatures: dict[str, tuple[Any, tuple[Any, ...]]] = {
            "CreateJobObjectW": (handle, (pointer, wintypes.LPCWSTR)),
            "SetInformationJobObject": (wintypes.BOOL, (handle, ctypes.c_int, pointer, dword)),
            "QueryInformationJobObject": (
                wintypes.BOOL,
                (handle, ctypes.c_int, pointer, dword, pointer),
            ),
            "AssignProcessToJobObject": (wintypes.BOOL, (handle, handle)),
            "TerminateJobObject": (wintypes.BOOL, (handle, wintypes.UINT)),
            "OpenProcess": (handle, (dword, wintypes.BOOL, dword)),
            "CloseHandle": (wintypes.BOOL, (handle,)),
        }
        for name, (result, arguments) in signatures.items():
            function = getattr(kernel, name)
            function.restype, function.argtypes = result, arguments
        # Resuming a whole process is a call of the layer below: the documented
        # one resumes a thread, and the thread of a new process is not kept.
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.restype, resume.argtypes = ctypes.c_long, (handle,)
        self._kernel = kernel
        self._resume = resume

    def _refused(self) -> OSError:
        if sys.platform != "win32":
            return OSError("job objects are a Windows facility")
        return ctypes.WinError(ctypes.get_last_error())

    def _process(self, pid: int, rights: int) -> int:
        process = self._kernel.OpenProcess(rights, False, pid)
        if not process:
            raise self._refused()
        return int(process)

    def create_job(self) -> int:
        job = self._kernel.CreateJobObjectW(None, None)
        if not job:
            raise self._refused()
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not self._kernel.SetInformationJobObject(
            job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            refused = self._refused()
            self._kernel.CloseHandle(job)
            raise refused
        return int(job)

    def assign(self, job: int, pid: int) -> None:
        process = self._process(pid, _PROCESS_SET_QUOTA | _PROCESS_TERMINATE)
        try:
            if not self._kernel.AssignProcessToJobObject(job, process):
                raise self._refused()
        finally:
            self._kernel.CloseHandle(process)

    def resume(self, pid: int) -> None:
        process = self._process(pid, _PROCESS_SUSPEND_RESUME)
        try:
            status = int(self._resume(process))
        finally:
            self._kernel.CloseHandle(process)
        if status < 0:
            raise OSError(f"the process was not resumed (status {status & 0xFFFFFFFF:#010x})")

    def terminate(self, job: int) -> None:
        if not self._kernel.TerminateJobObject(job, 1):
            raise self._refused()

    def active(self, job: int) -> int:
        counts = _Accounting()
        if not self._kernel.QueryInformationJobObject(
            job, _BASIC_ACCOUNTING_INFORMATION, ctypes.byref(counts), ctypes.sizeof(counts), None
        ):
            raise self._refused()
        return int(counts.ActiveProcesses)

    def close(self, job: int) -> None:
        self._kernel.CloseHandle(job)


@lru_cache(maxsize=1)
def _api() -> Api | None:
    """The Windows calls, or ``None`` where they cannot be reached."""
    try:
        return _Kernel()
    except (OSError, AttributeError):
        return None


class Job:
    """The job a command and everything it started are in."""

    def __init__(self, api: Api, handle: int) -> None:
        self._api = api
        self._handle = handle
        self._closed = False
        # A handle that was given back is given out again by the system: no
        # call may be made on it after that, from whichever thread.
        self._lock = threading.Lock()

    def take(self, pid: int) -> bool:
        """Put the process ``pid`` into the job. False when the system refused."""
        with self._lock:
            try:
                self._api.assign(self._handle, pid)
            except OSError:
                return False
            return True

    def resume(self, pid: int) -> None:
        """Let the process ``pid``, created suspended, run. Raises ``OSError`` when refused."""
        self._api.resume(pid)

    def end(self) -> bool:
        """End every process in the job now. False when the system refused."""
        with self._lock:
            if self._closed:
                return True  # nothing was left in it
            try:
                self._api.terminate(self._handle)
            except OSError:
                return False
            return True

    def settle(self) -> bool:
        """Give the handle back if nothing is left in the job. Whether it has been given back.

        A command may leave a server behind (``server &``). It stays in the
        job, and the job stays open for it, so the server runs on until this
        process ends: then the system ends it.
        """
        with self._lock:
            if self._closed:
                return True
            try:
                if self._api.active(self._handle):
                    return False
            except OSError:
                return False
            self._close()
            return True

    def drop(self) -> None:
        """Give the handle back now: the job was never used."""
        with self._lock:
            if not self._closed:
                self._close()

    def _close(self) -> None:
        self._closed = True
        with contextlib.suppress(OSError):
            self._api.close(self._handle)


#: The jobs whose command has ended with something still in them.
_left_open: list[Job] = []
_left_open_lock = threading.Lock()


def ended(job: Job) -> None:
    """The command of ``job`` has ended: give the job back, now or once it is empty."""
    if not job.settle():
        with _left_open_lock:
            _left_open.append(job)


def _sweep() -> None:
    """Give back the jobs that have emptied since their command ended."""
    with _left_open_lock:
        _left_open[:] = [job for job in _left_open if not job.settle()]


# ------------------------------------------------------- start and stop --


def _popen(argv: list[str], **options: Any) -> subprocess.Popen[bytes]:
    return subprocess.Popen(argv, **options)


#: Set once the system would not let a suspended shell run. No job is used after that.
_resume_refused = False


def _new_job() -> Job | None:
    api = None if _resume_refused else _api()
    if api is None:
        return None
    try:
        return Job(api, api.create_job())
    except OSError:
        return None


def _shell(
    argv: list[str],
    *,
    cwd: str | os.PathLike[str],
    env: Mapping[str, str],
    stdin: bool,
    suspended: bool,
) -> subprocess.Popen[bytes]:
    """Start the shell ``argv`` with one pipe for all it prints."""
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    try:
        return _popen(
            argv,
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=flags | (CREATE_SUSPENDED if suspended else 0),
        )
    except OSError as exc:
        raise CommandNotStarted(
            f"No command was run: the shell ({argv[0]}) could not be started: {exc}"
        ) from exc


def start(
    command: str, *, cwd: str | os.PathLike[str], env: Mapping[str, str], stdin: bool
) -> tuple[subprocess.Popen[bytes], Job | None]:
    """Start ``command`` in Git Bash.

    Returns the shell and the job it is in. The job is ``None`` when the
    system gave none: the command runs all the same, and is stopped by its
    process tree.

    Raises:
        CommandNotStarted: There is no Git Bash, or the shell did not start.
    """
    argv = [git_bash(), "-c", RUN_FROM_ENVIRONMENT]
    return start_program(argv, cwd=cwd, env={**env, COMMAND_VARIABLE: command}, stdin=stdin)


def start_program(
    argv: list[str], *, cwd: str | os.PathLike[str], env: Mapping[str, str], stdin: bool
) -> tuple[subprocess.Popen[bytes], Job | None]:
    """Start the shell ``argv``, which finds its command in ``env``, inside a job.

    Raises:
        CommandNotStarted: The shell did not start.
    """
    global _resume_refused
    _sweep()
    job = _new_job()
    if job is None:
        return _shell(argv, cwd=cwd, env=env, stdin=stdin, suspended=False), None
    try:
        # Suspended, so that it is in the job before it runs.
        proc = _shell(argv, cwd=cwd, env=env, stdin=stdin, suspended=True)
    except CommandNotStarted:
        job.drop()
        raise
    try:
        return proc, _released(proc, job)
    except OSError:
        # It would wait for ever, and nothing has run in it. The command is
        # started again the plain way, and so is every command after it.
        _resume_refused = True
        _discard(proc)
        job.drop()
    return _shell(argv, cwd=cwd, env=env, stdin=stdin, suspended=False), None


def _released(proc: subprocess.Popen[bytes], job: Job) -> Job | None:
    """Put the suspended shell into ``job`` and let it run. The job, when it holds the shell.

    Raises:
        OSError: The system would not let the shell run.
    """
    held: Job | None = job
    if not job.take(proc.pid):
        # Without the job the command still runs. It is stopped by its process tree.
        job.drop()
        held = None
    job.resume(proc.pid)
    return held


def _discard(proc: subprocess.Popen[bytes]) -> None:
    """End a shell that never ran, and give back what was opened for it."""
    with contextlib.suppress(OSError):
        proc.kill()
    for pipe in (proc.stdin, proc.stdout):
        if pipe is not None:
            with contextlib.suppress(OSError):
                pipe.close()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        proc.wait(timeout=TASKKILL_SECONDS)


def _taskkill() -> str:
    """``taskkill.exe`` by its full path: a program of that name in the project is not it."""
    return ntpath.join(os.environ.get("SYSTEMROOT") or r"C:\Windows", "System32", "taskkill.exe")


def _run(argv: list[str], **options: Any) -> None:
    subprocess.run(argv, check=False, **options)


def kill_tree(pid: int, job: Job | None = None) -> None:
    """End the process ``pid`` and everything it started, now. A stop must not fail.

    Windows has nothing like ``SIGTERM`` for a program without a console, so
    nothing is asked to end quietly first.
    """
    if job is not None and job.end():
        return
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        _run(
            [_taskkill(), "/T", "/F", "/PID", str(pid)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=TASKKILL_SECONDS,
            creationflags=CREATE_NO_WINDOW,
        )
