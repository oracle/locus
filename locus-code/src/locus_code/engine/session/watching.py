# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Background work as the session sees it: what it used, what it reports, and waking the
session when it ends.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus_code.engine import (
    background,
    render,
)
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.session.common import _tokens

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: How often an idle session looks whether a background command has exited.
WATCH_SECONDS = 1.0


#: The most of one background subagent's report the next turn is told.
REPORT_NOTE_CHARS = 20_000


def _shell_note(ended: Any) -> str:
    """What the next turn is told about a background command that has exited."""
    return prompt_mod.SHELL_EXITED.format(
        handle=ended.handle,
        command=render.one_line(ended.command, 160),
        code=ended.exit_code,
        seconds=ended.elapsed_s,
    )


def _background_usage(self: Session, usage: dict[str, int] | None, cost: float | None) -> None:
    """A background subagent made a model call: it counts like any other."""
    if usage:
        self.tokens.add(_tokens(usage))
        self.meta.tokens = self.tokens.as_dict()
    self._spend(usage, reported=cost)


async def _background_done(self: Session, job: background.Job) -> None:
    """A background subagent ended: tell the person, and the agent next turn."""
    word = {"done": "finished", "failed": "stopped early", "stopped": "was stopped"}
    title = f"Background agent {word.get(job.status, 'ended')}: {job.description}"
    calls = f"{job.tool_calls} tool call{'' if job.tool_calls == 1 else 's'}"
    detail = f"{job.id} · {calls} · {job.seconds:.0f}s"
    severity = "info" if job.status == "done" else "warning"
    await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
    self.store.append("notice", severity=severity, title=title, text=detail)
    await self.host.usage(self.usage())
    if self._turn is None and not self._busy:
        await self._wake_for_background()


async def _wake_for_background(self: Session, *, command: bool = False) -> None:
    """Background work ended and nobody is working: ask for a turn about it.

    A subagent the person stopped is not news. A running turn is not
    interrupted: the wake is raised when it ends, if the agent has not
    read the report by then.
    """
    if not self.can_wake or self.settings.wake.get("background") is False:
        return
    ended = [job for job in self.jobs.unread() if job.status != "stopped"]
    if not ended and not command:
        return
    names = ", ".join(job.id for job in ended)
    await self.waker.background(
        "Going on: background work ended",
        prompt_mod.BACKGROUND_WAKE,
        names if names else "",
    )


def _background_notes(self: Session) -> list[str]:
    """What ended in the background since the agent last looked, for the next turn."""
    notes = []
    for job in self.jobs.unread():
        report = render.cap(self.jobs.report(job), REPORT_NOTE_CHARS, REPORT_NOTE_CHARS // 2)
        notes.append(prompt_mod.background_report(job.id, job.description, job.status, report))
    watch = self._shell_watch
    for ended in watch.look() if watch is not None else []:
        notes.append(_shell_note(ended))
    return notes


def _watch_background(self: Session) -> None:
    """The turn is over: keep an eye on the commands it left running."""
    watch = self._shell_watch
    if watch is None:
        return
    # Commands that ended during the turn ended in front of the agent.
    watch.look()
    if watch.watching and (self._watcher is None or self._watcher.done()):
        self._watcher = asyncio.get_running_loop().create_task(self._watch_shells())


async def _watch_shells(self: Session) -> None:
    """While nobody is working, say when a background command exits."""
    watch = self._shell_watch
    while watch is not None and watch.watching:
        await asyncio.sleep(WATCH_SECONDS)
        if self._turn is not None or self._busy:
            return  # the turn that is starting looks for itself
        for ended in watch.look():
            self._next_notes.append(_shell_note(ended))
            title = f"Background command exited with code {ended.exit_code}"
            detail = f"{ended.handle} · {render.one_line(ended.command, 100)}"
            severity = "info" if ended.exit_code == 0 else "warning"
            await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
            self.store.append("notice", severity=severity, title=title, text=detail)
            await self._wake_for_background(command=True)
