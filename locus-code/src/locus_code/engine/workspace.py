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
import os
import subprocess
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from locus.harness import SKIP_DIRS, JobError, JobStatus, LocalBackend
from locus.harness.backend import ExecResult, ExecUnsupportedError

from locus_code.engine.instructions import GIT

#: The credentials the engine itself reads from the environment to reach a
#: model. A command the agent runs does not get them: its output is read by
#: whichever model the session is on, which may be another provider's.
#: ``env`` in the settings passes one to a project's commands on purpose.
MODEL_CREDENTIALS = frozenset({"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY"})


def command_environment() -> dict[str, str]:
    """This process's environment, without the model credentials."""
    return {name: value for name, value in os.environ.items() if name not in MODEL_CREDENTIALS}


class Workspace(LocalBackend):
    """A :class:`LocalBackend` whose foreground commands can be interrupted."""

    def __init__(self, root: Path, *, env: Mapping[str, str] | None = None) -> None:
        super().__init__(
            root,
            env=env,
            base_env=command_environment(),
            label="your machine, in the project directory",
        )
        self._foreground: set[str] = set()
        self._foreground_lock = threading.Lock()
        #: Set by :meth:`interrupt` until :meth:`resume`: nothing the agent
        #: waits on may start in between. An approval and an Esc can cross,
        #: and the command approved a moment ago must not start after it.
        self._halted = threading.Event()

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
        job = super().start_background(command, cwd=cwd, env=env, foreground=foreground)
        if foreground:
            with self._foreground_lock:
                self._foreground.add(job.handle)
            if self._halted.is_set():  # stopped while it was starting
                self.interrupt()
        return job

    def release_background(self, handle: str) -> None:
        with self._foreground_lock:
            self._foreground.discard(handle)
        super().release_background(handle)

    def run(self, command: str, *, timeout: float) -> ExecResult:
        """Run ``command`` and wait for it, in a way :meth:`interrupt` can stop."""
        job = self.start_background(command, foreground=True)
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

    def interrupt(self) -> int:
        """Stop every command the agent is waiting on. Returns how many."""
        self._halted.set()
        with self._foreground_lock:
            handles = list(self._foreground)
            self._foreground.clear()
        stopped = 0
        for handle in handles:
            with contextlib.suppress(JobError):
                self.kill_background(handle)
                stopped += 1
        return stopped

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
            done = subprocess.run(
                # -z: names as they are. Without it git quotes and escapes any
                # name that is not plain ASCII.
                [*GIT, "ls-files", "-z", "-co", "--exclude-standard"],
                cwd=self._root,
                capture_output=True,
                timeout=10,
                check=False,
            )
            # Tracked files that are gone from disk are still listed above.
            gone = subprocess.run(
                [*GIT, "ls-files", "-z", "-d"],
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
    return str(label)
