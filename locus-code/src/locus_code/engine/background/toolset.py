# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools that read, message and stop a background subagent, and ``wait_shell``."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from typing import TYPE_CHECKING, Any

from locus.harness import JobError
from locus.tools import tool

from locus_code.engine import render
from locus_code.engine.background.base import (
    MAX_WAIT_SECONDS,
    NOT_FINISHED,
    PATTERN_CHARS,
    WAIT_OUTPUT_CHARS,
    WAIT_POLL_SECONDS,
)
from locus_code.engine.background.jobs import Jobs, _took

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


def make_tools(jobs: Jobs) -> list[Tool]:
    """``task_output``, ``task_send`` and ``task_stop``."""

    async def task_output(task_id: str = "", wait_seconds: int = 0) -> str:
        """Read what a background subagent has to say, or list the background subagents.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...). Leave empty to list them all.
            wait_seconds: How long to wait for it to finish when it is still working
                (0 to 600). 0 returns where it stands now.
        """
        if not task_id.strip():
            found = jobs.all()
            if not found:
                return "No subagent has been started in the background."
            return "\n".join(job.line() for job in found)
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        wait = max(0, min(int(wait_seconds), MAX_WAIT_SECONDS))
        if job.running and wait:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(job.done.wait(), wait)
        if job.running:
            return job.line() + f"\n{NOT_FINISHED}"
        return jobs.report(job)

    async def task_send(task_id: str, message: str) -> str:
        """Send a message to a background subagent.

        One that is still working reads it after the step it is on, without
        stopping: use it to add something you learned, to narrow the task or to
        correct its course. One that has finished starts working again on the
        message, with the conversation it had.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...).
            message: What to tell it. It sees nothing else of this conversation.
        """
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        return jobs.send(job, message)

    async def task_stop(task_id: str) -> str:
        """Stop a background subagent.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...).
        """
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        if not job.running:
            return f"{job.id} had already finished ({job.status})."
        await jobs.stop(job)
        if job.running:
            return f"{job.id} was asked to stop and has not ended yet."
        return f"Stopped {job.id} after {_took(job.seconds)} and {job.tool_calls} tool calls."

    return [
        tool(name="task_output", read_only=True)(task_output),
        tool(name="task_send")(task_send),
        tool(name="task_stop")(task_stop),
    ]


def make_wait_shell(backend: Any) -> Tool:
    """The ``wait_shell`` tool: wait for a background command."""
    offsets: dict[str, int] = {}

    async def wait_shell(handle: str, seconds: int = 60, until: str = "") -> str:
        """Wait for a background command instead of polling it.

        Returns when the command exits, when its new output has a line matching
        `until`, or after `seconds`, whichever comes first, with the output printed
        since the last wait.

        Args:
            handle: The handle bash returned for the background command (sh1, sh2, ...).
            seconds: The longest to wait (1 to 600).
            until: A regular expression. The wait ends at the first new line it matches,
                for example "listening on|ERROR". Leave empty to wait for the exit.
        """
        pattern = None
        if until.strip():
            if len(until) > PATTERN_CHARS:
                return f"Error: `until` is longer than {PATTERN_CHARS} characters."
            try:
                pattern = re.compile(until)
            except re.error as exc:
                return f"Error: `until` is not a regular expression: {exc}"
        deadline = time.monotonic() + max(1, min(int(seconds), MAX_WAIT_SECONDS))
        start = offsets.get(handle, 0)
        seen = start
        matched: str | None = None
        while True:
            try:
                read = await asyncio.to_thread(backend.read_background, handle, seen)
            except JobError as exc:
                return f"Error: {exc}"
            status = read.status
            if pattern is not None and read.data:
                for line in read.data.decode("utf-8", errors="replace").splitlines():
                    if pattern.search(line):
                        matched = line.strip()
                        break
            seen = read.offset
            if matched is not None or not status.running or time.monotonic() >= deadline:
                break
            await asyncio.sleep(WAIT_POLL_SECONDS)
        try:
            shown = await asyncio.to_thread(backend.read_background, handle, start)
        except JobError as exc:
            return f"Error: {exc}"
        offsets[handle] = shown.offset
        text = render.cap(
            shown.data.decode("utf-8", errors="replace").rstrip("\n"),
            WAIT_OUTPUT_CHARS,
            WAIT_OUTPUT_CHARS // 2,
        )
        if matched is not None:
            head = f"{handle} printed a line matching `until`: {matched[:200]}"
        elif not status.running:
            head = f"{handle} exited with code {status.exit_code} after {status.elapsed_s:.0f}s."
        else:
            head = f"{handle} is still running after the wait ({status.elapsed_s:.0f}s so far)."
        return f"{head}\n{text or '(no new output)'}"

    return tool(name="wait_shell", read_only=True)(wait_shell)
