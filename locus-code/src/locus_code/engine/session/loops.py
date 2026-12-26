# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Turns the session starts by itself: loops, goals and tasks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus_code.engine import commands as commands_mod
from locus_code.engine import goal as goal_mod
from locus_code.engine import wake as wake_mod
from locus_code.engine.session.common import _PERSON_ONLY, _many, _Turn
from locus_code.engine.views import (
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def _send_wake(self: Session, wake: wake_mod.Wake, withdrawn: bool) -> None:
    await self.host.wake(wake.id, wake.title, withdrawn=withdrawn)


async def _not_scheduled(self: Session, woke: wake_mod.Wake, name: str) -> TurnResult:
    """A scheduled prompt names a command only a person runs: it is not run."""
    entry = woke.entry
    if entry is not None and self.waker.holds(entry):
        await self.waker.remove(entry)
    await self.gate.refuse_unasked(
        f"/{name}", woke.prompt, "a scheduled prompt runs no command that only the person runs"
    )
    await self._tell(
        "warning",
        f"{woke.title} was not run",
        f"Its prompt is /{name}, which only you can run. The schedule was ended.",
    )
    return TurnResult(stop_reason="end_turn")


async def _loop_turn(self: Session, arguments: str, typed: str) -> TurnResult:
    """``/loop``: run a prompt again and again; list and end what is scheduled."""
    done = TurnResult(stop_reason="end_turn")
    if not self.can_wake:
        off = self.settings.wake.get("enabled") is False
        await self.host.notice(
            "warning",
            "Loops are not available here",
            "They are turned off in the settings (wake)."
            if off
            else "This client cannot be asked to start a turn.",
        )
        return done
    words = arguments.split()
    if not words or words[0] == "list":
        lines = self.waker.lines()
        await self.host.notice(
            "info",
            f"Scheduled: {len(lines)}",
            "; ".join(lines)
            or "Nothing is scheduled. /loop 5m <prompt> runs a prompt every five minutes; "
            "/loop <prompt> lets the agent choose the pace.",
        )
        return done
    if words[0] == "stop":
        return await self._loop_stop(words[1] if len(words) > 1 else "all")
    seconds, prompt = wake_mod.split_interval(arguments)
    named = commands_mod.split_command(prompt)
    if named is not None and named[0] in _PERSON_ONLY:
        await self.host.notice(
            "warning", "Not a prompt to loop", f"/{named[0]} is run by you, once."
        )
        return done
    try:
        entry = self.waker.add(prompt, by=wake_mod.BY_YOU, every=seconds, paced=seconds is None)
    except wake_mod.ScheduleError as exc:
        reason = str(exc)
        await self.host.notice(
            "warning", "Could not start the loop", f"{reason[:1].upper()}{reason[1:]}."
        )
        return done
    woke = self.waker.begin(entry)
    try:
        return await self._prompt([{"type": "text", "text": entry.prompt}], woke=woke, typed=typed)
    finally:
        if self.waker.running is woke:  # the round ended before it began
            await self.waker.finished(woke, stopped=False, failed=False)


def _set_goal(self: Session, text: str | None) -> None:
    """Set the session's goal, or drop it, and save that."""
    self.goal = goal_mod.Goal(text) if text else None
    self.meta.goal = text or ""
    self.store.save_meta(self.meta)


async def _goal_turn(self: Session, arguments: str, typed: str) -> TurnResult:
    """``/goal``: set a condition to work toward until it is met; show it; drop it."""
    done = TurnResult(stop_reason="end_turn")
    asked = arguments.strip()
    if not asked:
        if self.goal is None:
            await self.host.notice(
                "info",
                "No goal is set",
                "/goal <condition> sets one, and the agent works until a check says it "
                "is met: /goal every test in tests/ passes",
            )
        else:
            await self.host.notice(
                "info",
                "Goal",
                f"{self.goal.text} — {self.goal.status()}. /goal clear drops it.",
            )
        return done
    if asked.lower() in goal_mod.CLEAR_WORDS:
        if self.goal is None:
            await self.host.notice("info", "No goal is set")
            return done
        self._set_goal(None)
        await self._tell("info", "Goal cleared", "The agent stops when its turn ends, as usual.")
        return done
    named = commands_mod.split_command(asked)
    if named is not None:
        await self.host.notice(
            "warning",
            "Not a goal",
            f"A goal is a condition in words, not the command /{named[0]}.",
        )
        return done
    text = goal_mod.clean(asked)
    self._set_goal(text)
    checker = goal_mod.judge_model(self.settings, self.meta.model)
    limit = goal_mod.checks_per_turn(self.settings)
    return await self._prompt(
        [{"type": "text", "text": goal_mod.START.format(goal=text)}],
        typed=typed,
        announce=(
            "Goal set",
            f"{text} — checked by {checker} when the agent stops, up to {limit} times a "
            "turn. Esc stops the work; /goal clear drops the goal.",
        ),
    )


async def _goal_next(self: Session, turn: _Turn) -> str | None:
    """Check the goal where the agent stopped. Returns what sends it on, or ``None``."""
    goal = self.goal
    if (
        goal is None
        or turn.stop != "end_turn"
        or turn.error is not None
        or turn.looped
        or self._stopped.is_set()
        or self._budget_out()  # the check is a model call: the goal stays set
    ):
        return None
    await self._flush_text(turn)
    wanted = goal_mod.judge_model(self.settings, self.meta.model)
    if self._judge is None or self._judge.name != wanted:
        self._judge = goal_mod.Judge(wanted, self.settings)
    state = await self.agent.get_state(self.id)
    try:
        verdict, usage = await self._judge.check(
            goal.text, list(getattr(state, "messages", None) or []), turn.last_text
        )
    except goal_mod.GoalError as exc:
        reason = str(exc)
        await self._tell(
            "warning",
            "The goal could not be checked",
            f"{reason[:1].upper()}{reason[1:]}. It stays set: /goal shows it.",
        )
        return None
    self.count_usage(usage, self._judge.name)
    goal.checks += 1
    goal.last = verdict
    turn.goal = verdict
    if verdict.met:
        self._set_goal(None)
        await self._tell("info", "Goal met", verdict.reason)
        return None
    if verdict.blocked:
        await self._tell("info", "The goal waits for you", verdict.reason)
        return None
    turn.goal_checks += 1
    limit = goal_mod.checks_per_turn(self.settings)
    if turn.goal_checks >= limit:
        await self._tell(
            "warning",
            f"Goal not met after {limit} check{'s' if limit != 1 else ''}",
            f"{verdict.reason} Send a message to go on, or /goal clear to drop it.",
        )
        return None
    await self._tell(
        "info", f"Goal not met yet (check {turn.goal_checks} of {limit})", verdict.reason
    )
    return goal_mod.GO_ON.format(reason=verdict.reason, goal=goal.text)


async def _loop_stop(self: Session, name: str) -> TurnResult:
    done = TurnResult(stop_reason="end_turn")
    if name == "all":
        count = await self.waker.clear()
        if count:
            await self._tell("info", "Stopped", f"{_many(count, 'schedule')} ended.")
        else:
            await self.host.notice("info", "Nothing is scheduled", "")
        return done
    entry = self.waker.find(name)
    if entry is None:
        await self.host.notice("info", f"Nothing is scheduled as {name}", "/loop lists them.")
        return done
    await self.waker.remove(entry)
    await self._tell("info", f"Stopped {entry.title}", "")
    return done


async def _tasks_turn(self: Session, arguments: str) -> TurnResult:
    """``/tasks``: what is running in the background; ``/tasks stop`` ends it."""
    words = arguments.split()
    if words and words[0] == "stop":
        return await self._tasks_stop(words[1] if len(words) > 1 else "")
    if words and words[0] == "tell":
        name = words[1] if len(words) > 1 else ""
        return await self._tasks_tell(name, arguments.partition(name)[2] if name else "")
    jobs = [job.line() for job in self.jobs.all()]
    try:
        shells = [status.describe() for status in self.backend.list_background()]
    except Exception:
        shells = []
    listed = "; ".join([*jobs, *shells])
    count = len(self.jobs.running()) + sum(" is running " in line for line in shells)
    await self.host.notice(
        "info",
        f"Background: {count} running",
        listed or "Nothing has been started in the background.",
    )
    return TurnResult(stop_reason="end_turn")


async def _tasks_tell(self: Session, name: str, message: str) -> TurnResult:
    """``/tasks tell <id> <message>``: the person's word to a background agent."""
    job = self.jobs.find(name) if name else None
    if job is None or not message.strip():
        known = ", ".join(j.id for j in self.jobs.all()) or "none has been started"
        await self.host.notice(
            "info", "Usage: /tasks tell <id> <message>", f"Background agents: {known}."
        )
        return TurnResult(stop_reason="end_turn")
    said = self.jobs.send(job, message)
    severity = "warning" if said.startswith(("Nothing", "refused")) else "info"
    await self.host.notice(severity, said, "")  # type: ignore[arg-type]
    return TurnResult(stop_reason="end_turn")


async def _tasks_stop(self: Session, name: str) -> TurnResult:
    if name in ("", "all"):
        chosen = self.jobs.running()
    else:
        job = self.jobs.find(name)
        chosen = [job] if job is not None and job.running else []
    if not chosen:
        what = "No background agent is running" if name in ("", "all") else f"No running {name}"
        await self.host.notice("info", what, "/tasks lists them.")
        return TurnResult(stop_reason="end_turn")
    for job in chosen:
        await self.jobs.stop(job)
    await self.host.notice("info", "Stopped", ", ".join(job.id for job in chosen))
    return TurnResult(stop_reason="end_turn")
