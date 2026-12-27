# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The workspace a session works in: the user's own machine, interruptible.

The SDK's :class:`~locus.harness.LocalBackend` runs commands in the project
directory. A terminal agent needs one thing more: when the person presses Esc,
the command that is running stops now, while a server they asked to keep in
the background does not. The backend here remembers which commands the agent
is waiting on, so :meth:`interrupt` can stop exactly those.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.harness import SKIP_DIRS, JobError, JobStatus, LocalBackend
from locus.harness.backend import ExecResult, ExecUnsupportedError
from locus.harness.local import Shell

from locus_code.engine import connections, onpath, powershell, shells, telemetry, winproc
from locus_code.engine.instructions import git_command
from locus_code.engine.sandbox import Sandbox, SandboxError, Wrapped
from locus_code.engine.winpaths import on_windows


def command_environment() -> dict[str, str]:
    """This process's environment, without the model credentials.

    The credentials are the keys the engine itself reads from the environment
    to reach a model: the key variable of every provider that can be
    connected (:func:`~locus_code.engine.connections.key_variables`). A
    command the agent runs does not get them, and neither does a language
    server: what they print is read by whichever model the session is on,
    which may be another provider's. ``env`` in the settings passes one to a
    project's commands on purpose.
    """
    # And not what signs the session in to a collector of its traces.
    withheld = connections.key_variables() | telemetry.CREDENTIALS
    return {name: value for name, value in os.environ.items() if name not in withheld}


@dataclass
class Call:
    """How one command is started, said by whoever starts it."""

    #: Run outside the sandbox: the person said yes to that for this call, or
    #: the command is their own.
    outside: bool = False
    #: What the sandbox made of the command, when it ran inside.
    wrapped: Wrapped | None = None


#: The call a command is started for. Unset means nobody said anything about
#: it, and such a command runs inside the sandbox when there is one.
CALL: ContextVar[Call | None] = ContextVar("locus_code_shell_call", default=None)


#: How long what a stopped command had started gets to end quietly. The SDK
#: gives a killed process group the same time before it is killed outright.
STOP_GRACE_SECONDS = 2.0


def _group_alive(group: int) -> bool:
    """Whether a process of this group can still be signalled."""
    killpg = getattr(os, "killpg", None)
    if killpg is None:
        # Windows has no process groups: a command is held by a job there.
        return False
    try:
        killpg(group, 0)
    except OSError:
        # No such group, or (macOS) a group of finished processes only.
        return False
    return True


@dataclass
class _JobShell(Shell):
    """A command on Windows: what it started is found through its job, not a process group."""

    job: winproc.Job | None = None

    def drain(self) -> None:
        super().drain()
        if self.job is not None:
            winproc.ended(self.job)

    def kill(self) -> None:
        # The SDK ends the shell alone there. What it started would run on and
        # hold the output open, and the command would never be seen to end.
        winproc.kill_tree(self.proc.pid, self.job)
        super().kill()


class Workspace(LocalBackend):
    """A :class:`LocalBackend` whose foreground commands can be interrupted.

    With a :class:`~locus_code.engine.sandbox.Sandbox` in :attr:`box`, every
    command it starts runs inside it, unless :data:`CALL` says this one runs
    outside. The harness's own file search goes through ``exec`` and is not
    confined: it reads, and the gate has weighed where.

    Because it is not confined, the program that search names (``rg``) is
    never one the agent's commands could have written. ``exec`` looks for it
    on a ``PATH`` without the project and, with the sandbox on, without any
    folder a command may write. Where no ``rg`` is installed elsewhere the
    harness searches by itself.
    """

    #: The sandbox commands run in, when the session has one.
    box: Sandbox | None = None

    def __init__(
        self,
        root: Path,
        *,
        env: Mapping[str, str] | None = None,
        shell: shells.Choice | None = None,
    ) -> None:
        #: The shell commands run in, and so the language a command is read as.
        self.shell = shell if shell is not None else shells.choose()
        super().__init__(
            root,
            env=env,
            base_env=command_environment(),
            label="your machine, in the project directory",
        )
        self._capabilities = dataclasses.replace(self._capabilities, has_rg=self._has_rg())
        self._foreground: set[str] = set()
        #: The same commands with what the agent wrote, in the order they started.
        self._waited: dict[str, str] = {}
        self._foreground_lock = threading.Lock()
        #: Set by :meth:`interrupt` until :meth:`resume`: nothing the agent
        #: waits on may start in between. An approval and an Esc can cross,
        #: and the command approved a moment ago must not start after it.
        self._halted = threading.Event()

    def move(self, root: Path) -> None:
        """Work in ``root`` from now on: the session went into a worktree, or left one.

        Paths and new commands resolve there. A command left running in the
        background goes on where it was started.
        """
        self._root = Path(root).resolve()
        self._capabilities = dataclasses.replace(
            self._capabilities, root=str(self._root), has_rg=self._has_rg()
        )

    @property
    def root(self) -> Path:
        return self._root

    def _kept_out(self) -> list[str]:
        """The folders none of the harness's own programs is taken from."""
        folders = onpath.project(self._root)
        box = self.box
        if box is not None and box.on:
            # What a confined command may write: the temp folders, and the
            # folders the settings open to it.
            with contextlib.suppress(OSError, ValueError, SandboxError):
                folders += [str(path) for path in box.policy.layout(self._root).writable]
        return folders

    @property
    def rg_program(self) -> str | None:
        """The ``rg`` the search tools start: one installed where the agent's commands do not write.

        Looked for each time it is asked. A session moves into a worktree,
        and gets its sandbox after this is made: either changes the answer.
        """
        return onpath.find("rg", outside=self._kept_out(), environ=self._merged(None))

    def _has_rg(self) -> bool:
        """Whether there is such a ``rg``."""
        return self.rg_program is not None

    def exec(
        self,
        command: str,
        *,
        timeout: float,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
        on_output: Callable[[bytes], None] | None = None,
    ) -> ExecResult:
        """Run a command of the harness's own: its file search. Not confined.

        The agent's commands do not come this way: they are started in the
        background and waited on. So the names in this one are looked for on
        a ``PATH`` that holds no folder those commands write.
        """
        kept = self._kept_out()
        own = dict(env or {})
        for name, value in self._merged(env).items():
            if onpath.names_path(name):
                own[name] = onpath.without(value, kept)
        return super().exec(command, timeout=timeout, env=own, cwd=cwd, on_output=on_output)

    def _spawn(
        self,
        command: str,
        *,
        cwd: str | None,
        env: Mapping[str, str] | None,
        stdin: bool,
        foreground: bool,
        on_output: Callable[[bytes], None] | None = None,
    ) -> Shell:
        """Start ``command``. On Windows that is this module's work, not the SDK's.

        The SDK hands the line to ``cmd.exe`` there, which reads it by other
        rules than the safety check did, and keeps the command on the client's
        console. :mod:`~locus_code.engine.winproc` starts it in Git Bash.
        """
        if self.shell.language == shells.POWERSHELL:
            return self._spawn_powershell(
                command, cwd=cwd, env=env, stdin=stdin, foreground=foreground, on_output=on_output
            )
        if not on_windows():
            return super()._spawn(
                command, cwd=cwd, env=env, stdin=stdin, foreground=foreground, on_output=on_output
            )
        proc, job = winproc.start(
            command, cwd=self._workdir(cwd), env=self._merged(env), stdin=stdin
        )
        return self._tracked(_JobShell, command, proc, foreground, on_output, job=job)

    def _workdir(self, cwd: str | None) -> str | Path:
        return self._path(cwd) if cwd else self._root

    def _merged(self, env: Mapping[str, str] | None) -> dict[str, str]:
        base = os.environ if self._base_env is None else self._base_env
        return {**base, **self._env, **(env or {})}

    def _tracked(
        self,
        kind: type[Shell],
        command: str,
        proc: subprocess.Popen[bytes],
        foreground: bool,
        on_output: Callable[[bytes], None] | None,
        **more: Any,
    ) -> Shell:
        """The record of a started command, with the thread that reads what it prints."""
        shell = kind(
            id=f"sh{next(self._ids)}",
            command=command,
            proc=proc,
            foreground=foreground,
            on_output=on_output,
            **more,
        )
        shell._reader = threading.Thread(
            target=shell.drain, name=f"locus-harness-{shell.id}", daemon=True
        )
        return shell

    def _spawn_powershell(
        self,
        command: str,
        *,
        cwd: str | None,
        env: Mapping[str, str] | None,
        stdin: bool,
        foreground: bool,
        on_output: Callable[[bytes], None] | None,
    ) -> Shell:
        """Start ``command`` in PowerShell, on whichever system this is."""
        found = self.shell.found
        if found is None:
            raise winproc.CommandNotStarted(powershell.NOT_FOUND)
        if len(command) > powershell.MAX_COMMAND:
            raise winproc.CommandNotStarted(powershell.TOO_LONG)
        argv = powershell.argv(found)
        merged = powershell.environment(self._merged(env), command, found)
        if on_windows():
            proc, job = winproc.start_program(argv, cwd=self._workdir(cwd), env=merged, stdin=stdin)
            return self._tracked(_JobShell, command, proc, foreground, on_output, job=job)
        try:
            proc = subprocess.Popen(
                argv,
                cwd=self._workdir(cwd),
                env=merged,
                stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                # Its own process group, so a stop ends what it started.
                start_new_session=True,
            )
        except OSError as exc:
            raise winproc.CommandNotStarted(
                f"No command was run: PowerShell ({found.program}) could not be started: {exc}"
            ) from exc
        return self._tracked(Shell, command, proc, foreground, on_output)

    def _stop(self) -> None:
        if on_windows():
            # The SDK ends each shell alone there; the job ends what it started.
            for shell in list(getattr(self, "_shells", {}).values()):
                if shell.running:
                    winproc.kill_tree(shell.proc.pid, getattr(shell, "job", None))
        super()._stop()

    def start_background(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        foreground: bool = False,
    ) -> JobStatus:
        if foreground and self._halted.is_set():
            # The one error the bash tool reports as its result instead of raising.
            raise ExecUnsupportedError("Interrupted: the turn was stopped before this command ran.")
        line, env = self._confined(command, cwd, env)
        job = super().start_background(line, cwd=cwd, env=env, foreground=foreground)
        if line is not command:
            job = self._named(job, command)
        if foreground:
            with self._foreground_lock:
                self._foreground.add(job.handle)
                self._waited[job.handle] = command
            if self._halted.is_set():  # stopped while it was starting
                self.interrupt()
        return job

    def _confined(
        self, command: str, cwd: str | None, env: Mapping[str, str] | None
    ) -> tuple[str, Mapping[str, str] | None]:
        """The line to start for ``command`` and what it is started with.

        Raises:
            ExecUnsupportedError: The sandbox is on and cannot be used. Nothing
                runs outside it by accident.
        """
        box = self.box
        call = CALL.get()
        if box is None or (call is not None and call.outside):
            return command, env
        if box.on and self.shell.language == shells.POWERSHELL:
            raise ExecUnsupportedError(
                "Nothing was run: the sandbox is on, and it does not confine commands that "
                'run in PowerShell. Turn the sandbox off, or set "shell" to "bash".'
            )
        try:
            wrapped = box.wrap(command, self._root, cwd=Path(self._path(cwd)) if cwd else None)
        except SandboxError as exc:
            raise ExecUnsupportedError(str(exc)) from exc
        if wrapped is None:
            return command, env
        if call is not None:
            call.wrapped = wrapped
        return wrapped.line, {**(env or {}), **wrapped.env}

    def _named(self, job: JobStatus, command: str) -> JobStatus:
        """``job`` under the command the agent wrote, not the line the sandbox made of it."""
        shell = getattr(self, "_shells", {}).get(job.handle)
        if shell is not None:
            shell.command = command
        return dataclasses.replace(job, command=command)

    def release_background(self, handle: str) -> None:
        with self._foreground_lock:
            self._foreground.discard(handle)
            self._waited.pop(handle, None)
        super().release_background(handle)

    def waited(self) -> list[tuple[str, str]]:
        """The commands the agent started and waited on, oldest first: handle and command.

        One that outlived its time limit stays in the list until it is
        collected: it runs on in the background under the same handle.
        """
        with self._foreground_lock:
            return list(self._waited.items())

    def run(self, command: str, *, timeout: float, outside: bool = False) -> ExecResult:
        """Run ``command`` and wait for it, in a way :meth:`interrupt` can stop.

        ``outside`` runs it outside the sandbox: the person's own command.
        """
        token = CALL.set(Call(outside=True)) if outside else None
        try:
            job = self.start_background(command, foreground=True)
        finally:
            if token is not None:
                CALL.reset(token)
        try:
            status = self.wait_background(job.handle, timeout)
            if status.running:
                status = self.kill_background(job.handle)
                timed_out = True
            else:
                timed_out = False
            read = self.read_background(job.handle, 0)
        finally:
            with contextlib.suppress(JobError):
                self.release_background(job.handle)
        return ExecResult(
            exit_code=None if timed_out else status.exit_code,
            output=read.data,
            truncated=read.lost > 0,
            timed_out=timed_out,
            duration_s=status.elapsed_s,
        )

    def kill_background(self, handle: str) -> JobStatus:
        """End a command and what it started.

        A command line that was waited on has its shell killed first, as a
        stop does (:meth:`_halt_shell`): the person's own command that passed
        its time limit, and one of the agent's that ran on past its limit and
        is ended with ``kill_shell``. Ending it must not start the step after
        the one it was in. A command started in the background, a server, is
        asked to end as before and gets the time to.

        Ending a command does not fail because the system refused a signal to
        a group in which only finished processes are left, as macOS does: the
        command is over, which is what was asked for.
        """
        key = handle.strip()
        with self._foreground_lock:
            waited_on = key in self._foreground
        if waited_on:
            self._halt_shell(key)
        try:
            return super().kill_background(handle)
        except OSError:
            shell = self._get(handle)
            if shell.proc.poll() is None:
                raise  # the shell itself still runs: the command was not ended
            shell.wait(STOP_GRACE_SECONDS)
            return shell.status()

    def interrupt(self) -> int:
        """Stop every command the agent is waiting on. Returns how many."""
        self._halted.set()
        with self._foreground_lock:
            handles = list(self._foreground)
            self._foreground.clear()
        stopped = 0
        for handle in handles:
            halted = self._halt_shell(handle)
            try:
                self.kill_background(handle)
            except JobError:
                # Gone already. When its shell was killed a moment ago, the
                # call that waited on it has collected it meanwhile.
                if not halted:
                    continue
            except OSError:
                # macOS refuses the last signal to a group in which only
                # finished processes are left. The command is stopped all the
                # same, and a stop must not fail.
                pass
            stopped += 1
        return stopped

    def _halt_shell(self, handle: str) -> bool:
        """Kill the shell of a running command outright, then end what it started.

        A stop signals the whole process group of the command. On macOS the
        shell sometimes outlives that signal for a moment, sees its step end
        and starts the next one: of ``make test; git push``, the push. A shell
        that was killed starts nothing. What it had started is asked to end,
        gets the time to do so quietly that it had before, and is killed after
        that. True when a shell was running and was killed.
        """
        shell = getattr(self, "_shells", {}).get(handle)
        proc = getattr(shell, "proc", None)
        if proc is None or proc.poll() is not None:
            return False
        if sys.platform == "win32":
            # No signal to send and no group to send it to: the job ends the
            # shell and all it started in one step, so no next step is begun.
            winproc.kill_tree(proc.pid, getattr(shell, "job", None))
            return True
        group = proc.pid
        with contextlib.suppress(OSError):
            os.kill(group, signal.SIGKILL)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=STOP_GRACE_SECONDS)
        with contextlib.suppress(OSError):
            os.killpg(group, signal.SIGTERM)
        deadline = time.monotonic() + STOP_GRACE_SECONDS
        while time.monotonic() < deadline and _group_alive(group):
            time.sleep(0.01)
        with contextlib.suppress(OSError):
            os.killpg(group, signal.SIGKILL)
        return True

    def resume(self) -> None:
        """Let commands start again: a new turn, or the person's own command."""
        self._halted.clear()


class FileIndex:
    """The project's files, for ``@`` completion. Listed once, then cached."""

    def __init__(self, root: Path, *, ttl: float = 5.0, limit: int = 50_000) -> None:
        self._root = root
        self._ttl = ttl
        self._limit = limit
        self._files: list[str] = []
        self._at = 0.0

    def _git(self) -> list[str] | None:
        try:
            git = git_command(self._root)
            done = subprocess.run(
                # -z: names as they are. Without it git quotes and escapes any
                # name that is not plain ASCII.
                [*git, "ls-files", "-z", "-co", "--exclude-standard"],
                cwd=self._root,
                capture_output=True,
                timeout=10,
                check=False,
            )
            # Tracked files that are gone from disk are still listed above.
            gone = subprocess.run(
                [*git, "ls-files", "-z", "-d"],
                cwd=self._root,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        deleted = set(gone.stdout.split(b"\0")) if gone.returncode == 0 else set()
        names: list[str] = []
        for raw in done.stdout.split(b"\0"):
            if not raw or raw in deleted:
                continue
            try:
                names.append(raw.decode("utf-8"))
            except UnicodeDecodeError:
                continue  # a name that cannot be sent as text cannot be mentioned
            if len(names) >= self._limit:
                break
        return names

    def _walk(self) -> list[str]:
        found: list[str] = []
        stack = [self._root]
        while stack and len(found) < self._limit:
            directory = stack.pop()
            try:
                entries = sorted(directory.iterdir(), key=lambda p: p.name)
            except OSError:
                continue
            for entry in entries:
                if entry.name in SKIP_DIRS or entry.is_symlink():
                    continue
                if entry.is_dir():
                    stack.append(entry)
                elif entry.is_file():
                    found.append(entry.relative_to(self._root).as_posix())
        return found

    def files(self) -> list[str]:
        now = time.monotonic()
        if not self._files or now - self._at > self._ttl:
            listed = self._git()
            self._files = listed if listed is not None else self._walk()
            self._at = now
        return self._files

    def search(self, query: str, limit: int = 20) -> list[str]:
        """Paths matching ``query`` as a subsequence, best first."""
        files = self.files()
        needle = query.strip().lower()
        if not needle:
            return sorted(files, key=lambda p: (p.count("/"), p))[:limit]
        scored: list[tuple[float, str]] = []
        for path in files:
            score = _score(needle, path.lower())
            if score is not None:
                scored.append((score, path))
        scored.sort(key=lambda item: (-item[0], len(item[1]), item[1]))
        return [path for _, path in scored[:limit]]


def _score(needle: str, path: str) -> float | None:
    """How well ``needle`` matches ``path``; ``None`` when it does not."""
    base = path.rsplit("/", 1)[-1]
    if needle in base:
        # The file's own name: best when it starts with the query.
        return 1000.0 - base.index(needle) * 2 + (50 if base.startswith(needle) else 0)
    if needle in path:
        return 600.0 - path.index(needle)
    # A subsequence, scored by how tightly its characters sit together.
    position = -1
    gaps = 0
    for char in needle:
        found = path.find(char, position + 1)
        if found < 0:
            return None
        gaps += found - position - 1
        position = found
    return 300.0 - gaps


def describe(backend: Any) -> str:
    """How the workspace is named to the person."""
    label = getattr(getattr(backend, "capabilities", None), "label", "") or "workspace"
    shell = getattr(backend, "shell", None)
    if shell is not None and (shell.language == shells.POWERSHELL or on_windows()):
        # Named where it is not the `sh` every command line is written for.
        return f"{label}, in {shell.label}"
    return str(label)
