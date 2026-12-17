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
import subprocess
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from locus.harness import SKIP_DIRS, JobError, JobStatus, LocalBackend


class Workspace(LocalBackend):
    """A :class:`LocalBackend` whose foreground commands can be interrupted."""

    def __init__(self, root: Path, *, env: Mapping[str, str] | None = None) -> None:
        super().__init__(root, env=env, label="your machine, in the project directory")
        self._foreground: set[str] = set()
        self._foreground_lock = threading.Lock()

    def start_background(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        foreground: bool = False,
    ) -> JobStatus:
        job = super().start_background(command, cwd=cwd, env=env, foreground=foreground)
        if foreground:
            with self._foreground_lock:
                self._foreground.add(job.handle)
        return job

    def release_background(self, handle: str) -> None:
        with self._foreground_lock:
            self._foreground.discard(handle)
        super().release_background(handle)

    def interrupt(self) -> int:
        """Stop every command the agent is waiting on. Returns how many."""
        with self._foreground_lock:
            handles = list(self._foreground)
            self._foreground.clear()
        stopped = 0
        for handle in handles:
            with contextlib.suppress(JobError):
                self.kill_background(handle)
                stopped += 1
        return stopped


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
                ["git", "ls-files", "-co", "--exclude-standard"],
                cwd=self._root,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return [line for line in done.stdout.splitlines() if line][: self._limit]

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
