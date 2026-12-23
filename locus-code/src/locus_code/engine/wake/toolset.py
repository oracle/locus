# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools the agent schedules its own turns with."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.tools import tool

from locus_code.engine import render
from locus_code.engine.wake.base import BY_AGENT, ScheduleError
from locus_code.engine.wake.intervals import spell
from locus_code.engine.wake.schedules import Say, Waker

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


def make_tools(waker: Waker, say: Say) -> list[Tool]:
    """The tools the agent schedules with."""

    async def continue_later(delay_seconds: int, reason: str) -> str:
        """Pause this work and be started again after a delay, without the user typing anything.

        Use it to wait for something that takes minutes and that no tool of yours waits
        for: a deployment, a review, a job on another system. For a command you started,
        prefer wait_shell; for a background subagent, task_output. In a self-paced /loop
        this is how you choose when the next round runs: without it the loop ends.
        After calling it, end your turn with a line on what you are waiting for.

        Args:
            delay_seconds: How long until you are started again (10 to 604800).
            reason: What you are waiting for, in a few words. You are shown it when you
                are started again.
        """
        try:
            return waker.later(delay_seconds, reason)
        except ScheduleError as exc:
            return f"Error: {exc}."

    async def schedule_create(
        prompt: str, delay_seconds: int = 0, every_seconds: int = 0, cron: str = ""
    ) -> str:
        """Schedule a prompt that is sent to you later, as if the user had typed it.

        Give exactly one of `delay_seconds` (once), `every_seconds` (again and again,
        first after one interval) or `cron`. Use it when the user asks for something
        to happen later or regularly: "check the build every ten minutes", "run the
        tests at five". A schedule fires only while this session is open (a session
        that is resumed takes it up again), and a repeating one ends after seven
        days. Tell the user what you scheduled and
        its id; they list schedules with /loop and end one with /loop stop <id>.

        Args:
            prompt: What you are to do when it comes due, written so that it makes
                sense without this conversation fresh in mind.
            delay_seconds: Send it once, after this many seconds (5 to 604800).
            every_seconds: Send it every this many seconds (60 or more).
            cron: Five fields in local time, minute hour day-of-month month
                day-of-week: "0 9 * * 1-5" is 09:00 on weekdays, "*/15 * * * *" every
                quarter of an hour.
        """
        chosen = (delay_seconds > 0) + (every_seconds > 0) + bool(cron.strip())
        if chosen != 1:
            return "Error: give exactly one of delay_seconds, every_seconds and cron."
        try:
            entry = waker.add(
                prompt,
                by=BY_AGENT,
                every=float(every_seconds) if every_seconds > 0 else None,
                cron=cron.strip(),
                delay=float(delay_seconds) if delay_seconds > 0 else None,
            )
        except ScheduleError as exc:
            return f"Error: {exc}."
        when = spell(max(0.0, (entry.due or 0.0) - waker.now()))
        await say(
            "info", f"Scheduled {entry.id} ({entry.label})", render.one_line(entry.prompt, 120)
        )
        return f"Scheduled {entry.id} ({entry.label}); it first runs in {when}."

    async def schedule_list() -> str:
        """The prompts scheduled in this session: each one's id, timing and prompt."""
        lines = waker.lines()
        return "\n".join(lines) if lines else "Nothing is scheduled."

    async def schedule_delete(schedule_id: str) -> str:
        """End a schedule, so that it does not run again.

        Args:
            schedule_id: The id schedule_create or schedule_list gave (w1, w2, ...).
        """
        entry = waker.find(schedule_id)
        if entry is None:
            return f"Error: nothing is scheduled as {schedule_id!r}. schedule_list shows the ids."
        await waker.remove(entry)
        await say("info", f"Ended {entry.title}", "")
        return f"Ended {entry.id}. It will not run again."

    return [
        tool(name="continue_later")(continue_later),
        tool(name="schedule_create")(schedule_create),
        tool(name="schedule_list", read_only=True)(schedule_list),
        tool(name="schedule_delete")(schedule_delete),
    ]
