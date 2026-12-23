# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Schedules: what is to run and when, and the waker that starts a turn when one is due."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from locus_code.engine import render
from locus_code.engine.wake.base import (
    BY_AGENT,
    BY_YOU,
    EXPIRES_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_ENTRIES,
    MAX_FAILURES,
    MIN_AGENT_EVERY_SECONDS,
    MIN_DELAY_SECONDS,
    MIN_EVERY_SECONDS,
    PROMPT_CHARS,
    TICK_SECONDS,
    ScheduleError,
    log,
)
from locus_code.engine.wake.cron import Cron
from locus_code.engine.wake.intervals import spell

if TYPE_CHECKING:
    pass


@dataclass(eq=False)
class Entry:
    """One schedule: a prompt, and when it is sent."""

    id: str
    prompt: str
    #: Who set it: the person (``/loop``) or the agent (a tool call).
    by: str
    #: Seconds between rounds, for a loop on an interval.
    every: float | None = None
    cron: Cron | None = None
    #: The agent chooses, each round, when the next one runs.
    paced: bool = False
    #: When it is next sent, as ``time.time()`` counts; ``None`` while a
    #: self-paced loop waits for the agent to say.
    due: float | None = None
    created: float = 0.0
    runs: int = 0
    failures: int = 0
    #: The delay the agent asked for during the round that is running.
    again: float | None = None

    @property
    def repeats(self) -> bool:
        return self.paced or self.every is not None or self.cron is not None

    @property
    def label(self) -> str:
        if self.paced:
            return "self-paced"
        if self.every is not None:
            return f"every {spell(self.every)}"
        if self.cron is not None:
            return f"cron {self.cron.text}"
        return "once"

    @property
    def title(self) -> str:
        """What a round of it is called on the screen."""
        kind = "Loop" if self.repeats and self.by == BY_YOU else "Scheduled prompt"
        return f"{kind} {self.id} ({self.label})"

    @property
    def how_to_end(self) -> str:
        who = "Set by the agent. " if self.by == BY_AGENT else ""
        return f"{who}/loop stop {self.id} ends it." if self.repeats else who.strip()

    def saved(self) -> dict[str, Any]:
        """What is kept of it with the session, to take it up when the session is resumed."""
        return {
            "id": self.id,
            "prompt": self.prompt,
            "by": self.by,
            "every": self.every,
            "cron": self.cron.text if self.cron is not None else None,
            "paced": self.paced,
            "due": self.due,
            "created": self.created,
            "runs": self.runs,
        }

    def line(self, now: float) -> str:
        """One line for a list: what it is and when it runs next."""
        if self.due is None:
            when = "running now" if self.paced else "not scheduled"
        else:
            when = f"next in {spell(max(0.0, self.due - now))}"
        who = ", set by the agent" if self.by == BY_AGENT else ""
        return f"{self.id} · {self.label}{who} · {when} · {render.one_line(self.prompt, 80)}"


@dataclass(eq=False)
class Wake:
    """One turn the engine asked its client to start."""

    id: str
    prompt: str
    #: What the person is shown when the turn starts, and under it.
    title: str
    detail: str = ""
    #: The schedule it is a round of; ``None`` for background work that ended.
    entry: Entry | None = None
    #: The round runs in the turn of the ``/loop`` that set the schedule.
    first: bool = False

    @property
    def background(self) -> bool:
        return self.entry is None


#: Tells the client a wake is waiting (``withdrawn=False``) or no longer is.
Send = Callable[[Wake, bool], Awaitable[None]]


#: Tells the person something: severity, title, detail.
Say = Callable[[str, str, str], Awaitable[None]]


class Waker:
    """The schedules of one session, and the wakes waiting for its client."""

    def __init__(
        self,
        *,
        send: Send,
        say: Say,
        now: Callable[[], float] = time.time,
        keep: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> None:
        #: Told what is scheduled whenever that changes, to keep it with the session.
        self._keep = keep
        self.entries: dict[str, Entry] = {}
        #: Wakes the client was told of and has not started yet.
        self.pending: dict[str, Wake] = {}
        #: The wake whose turn is running.
        self.running: Wake | None = None
        #: Wakes the client asked for while another turn ran: offered again after it.
        self._deferred: set[str] = set()
        self._send = send
        self._say = say
        self._now = now
        self._entry_count = 0
        self._wake_count = 0
        self._timer: asyncio.Task[None] | None = None
        self._changed = asyncio.Event()

    # ------------------------------------------------------------ entries --

    def add(
        self,
        prompt: str,
        *,
        by: str,
        every: float | None = None,
        cron: str = "",
        delay: float | None = None,
        paced: bool = False,
    ) -> Entry:
        """Set a schedule. Raises :class:`ScheduleError` when it cannot be set."""
        prompt = prompt.strip()
        if not prompt:
            raise ScheduleError("there is no prompt to send")
        if len(prompt) > PROMPT_CHARS:
            raise ScheduleError(f"the prompt is longer than {PROMPT_CHARS:,} characters")
        if len(self.entries) >= MAX_ENTRIES:
            raise ScheduleError(
                f"{MAX_ENTRIES} schedules are already set: end one first (/loop stop <id>)"
            )
        now = self._now()
        entry = Entry(id="", prompt=prompt, by=by, paced=paced, created=now)
        if paced:
            pass  # its first round starts now, and the agent names the next
        elif every is not None:
            shortest = MIN_EVERY_SECONDS if by == BY_YOU else MIN_AGENT_EVERY_SECONDS
            if every < shortest:
                raise ScheduleError(f"the shortest interval is {spell(shortest)}")
            if every > MAX_DELAY_SECONDS:
                raise ScheduleError(f"the longest interval is {spell(MAX_DELAY_SECONDS)}")
            entry.every = float(every)
            entry.due = now + entry.every
        elif cron:
            entry.cron = Cron.parse(cron)
            entry.due = entry.cron.next_after(now)
            if entry.due is None:
                raise ScheduleError(f"the cron expression {cron!r} never comes due")
        else:
            wait = min(max(float(delay or 0.0), MIN_DELAY_SECONDS), MAX_DELAY_SECONDS)
            entry.due = now + wait
        # Numbered only once it is sure to be kept: the ids a person reads have no gaps.
        self._entry_count += 1
        entry.id = f"w{self._entry_count}"
        self.entries[entry.id] = entry
        self._arm()
        return entry

    def _save(self) -> None:
        if self._keep is not None:
            self._keep([entry.saved() for entry in self.entries.values()])

    def restore(self, items: list[Any]) -> list[Entry]:
        """Take up the schedules a session was closed with. Returns those that go on.

        A prompt that was due once while the session was closed is sent shortly
        after; a repeating one waits for its next time. What has run its seven
        days, or cannot be read, is left out.
        """
        now = self._now()
        back: list[Entry] = []
        for item in items:
            if not isinstance(item, dict) or len(self.entries) >= MAX_ENTRIES:
                continue
            try:
                entry = Entry(
                    id=str(item["id"]),
                    prompt=str(item["prompt"]).strip(),
                    by=BY_AGENT if item.get("by") == BY_AGENT else BY_YOU,
                    every=float(item["every"]) if item.get("every") is not None else None,
                    cron=Cron.parse(str(item["cron"])) if item.get("cron") else None,
                    paced=item.get("paced") is True,
                    due=float(item["due"]) if item.get("due") is not None else None,
                    created=float(item.get("created") or now),
                    runs=int(item.get("runs") or 0),
                )
            except (KeyError, TypeError, ValueError):
                continue
            if not re.fullmatch(r"w\d+", entry.id) or entry.id in self.entries or not entry.prompt:
                continue
            if entry.repeats and now - entry.created >= EXPIRES_SECONDS:
                continue
            if entry.due is None:
                continue  # a self-paced loop whose round was cut off: there is no next time
            if entry.due <= now:
                if entry.every is not None:
                    entry.due = now + entry.every
                elif entry.cron is not None:
                    entry.due = entry.cron.next_after(now)
                else:
                    entry.due = now + MIN_DELAY_SECONDS
            if entry.due is None:
                continue
            self.entries[entry.id] = entry
            self._entry_count = max(self._entry_count, int(entry.id[1:]))
            back.append(entry)
        if back:
            self._arm()
        return back

    def find(self, name: str) -> Entry | None:
        """The schedule ``name`` names: its id, or the number in it."""
        wanted = name.strip().lower()
        return self.entries.get(wanted) or self.entries.get(f"w{wanted}")

    def holds(self, entry: Entry) -> bool:
        return self.entries.get(entry.id) is entry

    async def remove(self, entry: Entry) -> None:
        """End a schedule, and take back any round of it the client has not started."""
        if self.holds(entry):
            del self.entries[entry.id]
        for wake in [w for w in self.pending.values() if w.entry is entry]:
            await self._withdraw(wake)
        self._arm()

    async def clear(self) -> int:
        """End every schedule. Returns how many there were."""
        entries = list(self.entries.values())
        self.entries.clear()
        for wake in [w for w in self.pending.values() if not w.background]:
            await self._withdraw(wake)
        self._arm()
        return len(entries)

    def now(self) -> float:
        return self._now()

    def lines(self) -> list[str]:
        now = self._now()
        return [entry.line(now) for entry in self.entries.values()]

    # -------------------------------------------------------------- wakes --

    def _wake_for(self, entry: Entry) -> Wake:
        self._wake_count += 1
        return Wake(
            id=f"{entry.id}.{self._wake_count}",
            prompt=entry.prompt,
            title=entry.title,
            detail=entry.how_to_end,
            entry=entry,
        )

    def begin(self, entry: Entry) -> Wake:
        """The round of ``entry`` that starts now, in the turn that is already running."""
        wake = self._wake_for(entry)
        wake.first = True
        entry.runs += 1
        self._save()
        self.running = wake
        return wake

    async def _raise(self, wake: Wake) -> None:
        self.pending[wake.id] = wake
        try:
            await self._send(wake, False)
        except Exception:
            log.debug("wake not delivered", exc_info=True)

    async def _withdraw(self, wake: Wake) -> None:
        if self.pending.pop(wake.id, None) is None:
            return
        with contextlib.suppress(Exception):
            await self._send(wake, True)

    def defer(self, wake_id: str) -> None:
        """The client asked for this wake's turn while another ran: offer it again later."""
        if wake_id in self.pending:
            self._deferred.add(wake_id)

    async def release(self) -> None:
        """A turn is over: offer again what was asked for while it ran."""
        deferred, self._deferred = self._deferred, set()
        for wake_id in sorted(deferred):
            wake = self.pending.get(wake_id)
            if wake is not None:
                with contextlib.suppress(Exception):
                    await self._send(wake, False)

    async def background(self, title: str, prompt: str, detail: str = "") -> bool:
        """Ask for a turn about background work that ended. One such wake waits at a time."""
        if any(wake.background for wake in self.pending.values()):
            return False
        if self.running is not None and self.running.background:
            return False
        self._wake_count += 1
        wake = Wake(id=f"bg.{self._wake_count}", prompt=prompt, title=title, detail=detail)
        await self._raise(wake)
        return True

    def take(self, wake_id: str) -> Wake | None:
        """The waiting wake ``wake_id`` names, now running; ``None`` when it is gone."""
        wake = self.pending.pop(wake_id, None)
        if wake is None:
            return None
        if wake.entry is not None:
            wake.entry.runs += 1
            self._save()
        self.running = wake
        return wake

    async def finished(self, wake: Wake, *, stopped: bool, failed: bool) -> None:
        """The turn of ``wake`` is over: decide whether its schedule goes on."""
        if self.running is wake:
            self.running = None
        entry = wake.entry
        if entry is None or not self.holds(entry):
            return
        if stopped:
            await self.remove(entry)
            await self._say(
                "info",
                f"Stopped {entry.title}",
                "Its round was interrupted, so it will not run again. /loop starts a new one.",
            )
            return
        entry.failures = entry.failures + 1 if failed else 0
        if entry.failures >= MAX_FAILURES:
            await self.remove(entry)
            await self._say(
                "warning",
                f"Stopped {entry.title}",
                f"Its last {MAX_FAILURES} rounds failed. /loop starts it again.",
            )
            return
        if not entry.paced:
            return
        delay, entry.again = entry.again, None
        if delay is None:
            await self.remove(entry)
            reason = "its round failed" if failed else "the agent did not ask for another round"
            await self._say("info", f"{entry.title} ended", f"It ran {entry.runs}x; {reason}.")
            return
        entry.due = self._now() + delay
        self._arm()

    def later(self, delay: float, reason: str) -> str:
        """``continue_later``: the next round of the running loop, or a prompt of its own."""
        wait = min(max(float(delay), MIN_EVERY_SECONDS), MAX_DELAY_SECONDS)
        entry = self.running.entry if self.running is not None else None
        if entry is not None and entry.paced and self.holds(entry):
            entry.again = wait
            return (
                f"The loop {entry.id} runs its next round in {spell(wait)}. End your turn now, "
                "with a line on what you found and what you are waiting for."
            )
        reason = render.one_line(reason, 300) or "the wait is over"
        entry = self.add(
            f"Continue the work you paused. You were waiting for: {reason}",
            by=BY_AGENT,
            delay=wait,
        )
        return (
            f"Scheduled {entry.id}: you are started again in {spell(wait)}. End your turn now, "
            "with a line on what you are waiting for."
        )

    # -------------------------------------------------------------- timer --

    def _arm(self) -> None:
        """Something changed: let the timer look again, and start it when it is needed."""
        self._save()
        self._changed.set()
        waiting = any(entry.due is not None for entry in self.entries.values())
        if waiting and (self._timer is None or self._timer.done()):
            with contextlib.suppress(RuntimeError):  # no running loop: nothing can come due
                self._timer = asyncio.get_running_loop().create_task(self._run())

    async def _run(self) -> None:
        while True:
            dues = [entry.due for entry in self.entries.values() if entry.due is not None]
            if not dues:
                return
            self._changed.clear()
            wait = max(0.0, min(min(dues) - self._now(), TICK_SECONDS))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), timeout=wait)
            try:
                await self.tick()
            except Exception:
                log.debug("a schedule did not fire", exc_info=True)

    async def tick(self) -> None:
        """Send what has come due, and end what has run its time."""
        now = self._now()
        for entry in list(self.entries.values()):
            if not self.holds(entry):
                continue
            if entry.repeats and now - entry.created >= EXPIRES_SECONDS:
                await self.remove(entry)
                await self._say(
                    "info",
                    f"{entry.title} ended",
                    f"A repeating schedule ends after {spell(EXPIRES_SECONDS)}. "
                    "/loop starts it again.",
                )
            elif entry.due is not None and entry.due <= now:
                await self._fire(entry, now)

    async def _fire(self, entry: Entry, now: float) -> None:
        busy = (self.running is not None and self.running.entry is entry) or any(
            wake.entry is entry for wake in self.pending.values()
        )
        if entry.every is not None:
            entry.due = now + entry.every
        elif entry.cron is not None:
            entry.due = entry.cron.next_after(now)
        else:
            entry.due = None
        if busy:
            return  # the round before has not finished: this one is left out
        wake = self._wake_for(entry)
        if not entry.repeats:
            del self.entries[entry.id]  # sent once: it lives on in its wake
        self._save()
        await self._raise(wake)

    async def close(self) -> None:
        """The session is ending: nothing fires any more."""
        self.entries.clear()
        self.pending.clear()
        self._deferred.clear()
        self.running = None
        timer, self._timer = self._timer, None
        if timer is not None and not timer.done():
            timer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await timer
