# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a command prints, shown while it runs.

The ``bash`` tool returns when its command ends, and until then the call's row
says nothing: a build of ten minutes looks like a program that hangs. The
command runs as a job of the workspace, and a job can be read while it runs.
So each ``bash`` call of a turn is followed here: a few times a second the new
output is read, and the end of it goes to the host as the call's content. The
call's own result replaces it when the command ends.

Only a person is shown this. The model reads the result, as before.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from locus.harness import JobError

from locus_code.engine import connections, mcpfiles
from locus_code.engine.views import ToolView

#: How long between two looks at a running command. The first look comes one
#: tick after the call starts: a command that is quick shows only its result.
TICK_SECONDS = 0.5
#: How much of the output is kept to choose from.
KEPT_CHARS = 16_000
#: How much of it is shown: the end, from the start of a line.
SHOWN_CHARS = 4_000

Show = Callable[[ToolView], Awaitable[None]]


def tail(text: str, limit: int = SHOWN_CHARS) -> str:
    """The end of ``text``, at most ``limit`` characters, starting at a line.

    A line longer than ``limit`` is cut where the limit falls: half a line is
    more than nothing.
    """
    text = text.strip("\n")
    if len(text) <= limit:
        return text
    cut = text[-limit:]
    first = cut.find("\n")
    return cut[first + 1 :] if 0 <= first < len(cut) - 1 else cut


class Following:
    """The commands of a session whose output is shown as it comes."""

    def __init__(self, workspaces: Callable[[], Sequence[Any]], show: Show) -> None:
        #: Every workspace a command of this session may run in: its own, and
        #: the worktree of each subagent that was given one.
        self._workspaces = workspaces
        self._show = show
        self._tasks: dict[str, asyncio.Task[None]] = {}
        #: Jobs some call was matched with. A job belongs to one call, also
        #: after the call ended and left it running in the background.
        self._taken: set[tuple[int, str]] = set()

    def start(self, view: ToolView) -> None:
        """Follow the command of ``view`` until :meth:`stop`."""
        if view.id in self._tasks:
            return
        self._tasks[view.id] = asyncio.get_running_loop().create_task(self._follow(view))

    async def stop(self, call_id: str) -> None:
        """The call ended: nothing more is shown for it. Returns once that holds."""
        task = self._tasks.pop(call_id, None)
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task

    def stop_all(self) -> None:
        """The turn ended: every call that is still followed is let go."""
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()

    def __len__(self) -> int:
        return len(self._tasks)

    def _job(self, command: str) -> tuple[Any, str] | None:
        """A command the agent waits on that is ``command`` and that no call has."""
        for workspace in self._workspaces():
            for handle, started in workspace.waited():
                key = (id(workspace), handle)
                if started == command and key not in self._taken:
                    self._taken.add(key)
                    return workspace, handle
        return None

    async def _follow(self, view: ToolView) -> None:
        command = str(view.raw_input.get("command") or "")
        job: tuple[Any, str] | None = None
        seen = 0
        kept = ""
        # Output is read in pieces, and a piece can end inside a character.
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            await asyncio.sleep(TICK_SECONDS)
            if job is None:
                job = self._job(command)
                if job is None:
                    continue
            workspace, handle = job
            try:
                read = await asyncio.to_thread(workspace.read_background, handle, seen)
            except JobError:
                return  # collected: the call's result is on its way
            if not read.data:
                continue
            seen = read.offset
            kept = (kept + decoder.decode(read.data))[-KEPT_CHARS:]
            # A key a command prints is shown to nobody, here as in its result.
            shown = tail(str(mcpfiles.scrub(connections.scrub(kept))))
            if not shown or shown == view.text:
                continue
            view.text = shown
            view.live = True
            await self._show(view)
