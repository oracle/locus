# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Finished commands: a background command that ends while the agent is idle is reported once."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass


class ShellWatch:
    """Notices when a command left in the background has exited.

    The harness tells nobody: the agent finds out the next time it reads the
    command's output. This remembers which commands were running, and
    :meth:`finished` names the ones that have ended since it last looked.
    """

    def __init__(self, backend: Any) -> None:
        self.backend = backend
        self._running: dict[str, str] = {}

    def look(self) -> list[Any]:
        """The background commands that ended since the last look."""
        try:
            jobs = list(self.backend.list_background())
        except Exception:
            return []
        ended = []
        now: dict[str, str] = {}
        for job in jobs:
            if job.running:
                now[job.handle] = job.command
            elif job.handle in self._running:
                ended.append(job)
        self._running = now
        return ended

    @property
    def watching(self) -> bool:
        return bool(self._running)
