# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Turns nobody typed: loops, scheduled prompts, and going on by itself.

A session works when the person sends a message. Three things here start a
turn without one:

- ``/loop [interval] <prompt>``: the prompt runs now and again every
  interval; without an interval the agent chooses, each round, when the next
  one runs.
- A prompt the agent schedules for itself: ``schedule_create`` (once after a
  delay, on an interval, or by a cron expression), ``continue_later`` (come
  back to this work after a delay), ``schedule_list``, ``schedule_delete``.
- Background work that ends while nobody is working: the agent is started
  with what it reported.

The protocol has no way for an engine to start a turn, so the engine asks for
one: it sends the client a *wake*, and the client, once the person's own
messages are out of the way, sends a prompt that names it. A client that does
not say it can do this gets none of the above.

A schedule fires only while its session is open. It is kept with the session:
a session that is resumed takes its schedules up again, a prompt that came due
once in the meantime is sent shortly after, and a repeating one waits for its
next time.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from locus.tools import tool

from locus_code.engine import render

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

log = logging.getLogger("locus_code.wake")

#: The tools that schedule. The agent the person talks to has them; a
#: subagent does not.
NAMES = ("continue_later", "schedule_create", "schedule_list", "schedule_delete")

#: How many schedules one session holds.
MAX_ENTRIES = 20
#: The shortest interval of a loop the person starts, and of one the agent sets.
MIN_EVERY_SECONDS = 10.0
MIN_AGENT_EVERY_SECONDS = 60.0
#: The shortest and the longest delay of a prompt scheduled once.
MIN_DELAY_SECONDS = 5.0
MAX_DELAY_SECONDS = 7 * 86_400.0
#: A repeating schedule ends by itself after this long.
EXPIRES_SECONDS = 7 * 86_400.0
#: Rounds in a row that may fail before a repeating schedule is ended.
MAX_FAILURES = 3
PROMPT_CHARS = 4_000
#: The longest the timer sleeps in one go: a machine that slept through a due
#: time notices soon after it wakes.
TICK_SECONDS = 30.0

BY_YOU = "you"
BY_AGENT = "agent"


class ScheduleError(ValueError):
    """A schedule that cannot be set, with the reason as its message."""


# ---------------------------------------------------------------- intervals --

_UNITS = {
    **dict.fromkeys(("s", "sec", "secs", "second", "seconds"), 1),
    **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), 60),
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), 3_600),
    **dict.fromkeys(("d", "day", "days"), 86_400),
}
_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)")


def parse_interval(text: str) -> float | None:
    """Seconds for ``30s``, ``5m``, ``1h30m`` or ``2 hours``; ``None`` for anything else."""
    compact = text.strip().lower()
    total = 0.0
    end = 0
    for match in _PART.finditer(compact):
        unit = _UNITS.get(match.group(2))
        if unit is None or compact[end : match.start()].strip():
            return None
        total += float(match.group(1)) * unit
        end = match.end()
    if end == 0 or compact[end:].strip():
        return None
    return total


def split_interval(text: str) -> tuple[float | None, str]:
    """``(seconds, prompt)`` for ``5m check the build`` or ``every 2 hours run the tests``.

    ``seconds`` is ``None`` when the text does not start with an interval, and
    the prompt is then the whole text.
    """
    words = text.split()
    start = 1 if len(words) > 1 and words[0].lower() == "every" else 0
    for width in (2, 1):
        if len(words) < start + width:
            continue
        seconds = parse_interval(" ".join(words[start : start + width]))
        if seconds is not None:
            rest = text.split(None, start + width)
            return seconds, rest[start + width] if len(rest) > start + width else ""
    return None, text.strip()


def spell(seconds: float) -> str:
    """A length of time as a person writes it: ``45s``, ``5m``, ``1h 30m``."""
    left = max(0, round(seconds))
    if left < 60:
        return f"{left}s"
    parts = []
    for size, unit in ((86_400, "d"), (3_600, "h"), (60, "m"), (1, "s")):
        count, left = divmod(left, size)
        if count:
            parts.append(f"{count}{unit}")
    return " ".join(parts[:2])


# --------------------------------------------------------------------- cron --


def _field(text: str, low: int, high: int, name: str) -> frozenset[int]:
    """The values one cron field stands for."""
    values: set[int] = set()
    for part in text.split(","):
        base, slash, step_text = part.partition("/")
        try:
            step = int(step_text) if slash else 1
            if base == "*":
                first, last = low, high
            elif "-" in base:
                first_text, _, last_text = base.partition("-")
                first, last = int(first_text), int(last_text)
            else:
                first = int(base)
                last = high if slash else first
        except ValueError:
            raise ScheduleError(f"the {name} field {text!r} is not a cron field") from None
        if step < 1 or first > last or first < low or last > high:
            raise ScheduleError(f"the {name} field {text!r} is outside {low}-{high}")
        values.update(range(first, last + 1, step))
    return frozenset(values)


@dataclass(frozen=True)
class Cron:
    """A five-field cron expression, in local time."""

    text: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    #: Whether the day-of-month and the day-of-week field name particular days.
    #: When both do, a day that matches either one counts, as in cron.
    by_day: bool
    by_weekday: bool

    @classmethod
    def parse(cls, text: str) -> Cron:
        fields = text.split()
        if len(fields) != 5:
            raise ScheduleError(
                "a cron expression has five fields: minute hour day-of-month month day-of-week"
            )
        minute, hour, day, month, weekday = fields
        return cls(
            text=" ".join(fields),
            minutes=_field(minute, 0, 59, "minute"),
            hours=_field(hour, 0, 23, "hour"),
            days=_field(day, 1, 31, "day-of-month"),
            months=_field(month, 1, 12, "month"),
            # 7 is Sunday too.
            weekdays=frozenset(value % 7 for value in _field(weekday, 0, 7, "day-of-week")),
            by_day=not day.startswith("*"),
            by_weekday=not weekday.startswith("*"),
        )

    def _on_day(self, moment: datetime) -> bool:
        day = moment.day in self.days
        weekday = (moment.weekday() + 1) % 7 in self.weekdays  # cron counts from Sunday
        if self.by_day and self.by_weekday:
            return day or weekday
        return day and weekday

    def next_after(self, after: float) -> float | None:
        """The first matching minute later than ``after``, or ``None`` when there is none."""
        moment = datetime.fromtimestamp(after).replace(second=0, microsecond=0)
        moment += timedelta(minutes=1)
        limit = moment + timedelta(days=4 * 366)  # far enough for a 29 February
        while moment < limit:
            if moment.month not in self.months:
                year, month = divmod(moment.month, 12)
                moment = moment.replace(
                    year=moment.year + year, month=month + 1, day=1, hour=0, minute=0
                )
            elif not self._on_day(moment):
                moment = (moment + timedelta(days=1)).replace(hour=0, minute=0)
            elif moment.hour not in self.hours:
                moment = (moment + timedelta(hours=1)).replace(minute=0)
            elif moment.minute not in self.minutes:
                moment += timedelta(minutes=1)
            else:
                return moment.timestamp()
        return None


# ---------------------------------------------------------------- schedules --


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


# -------------------------------------------------------------------- tools --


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
