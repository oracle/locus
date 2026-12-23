# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Turns nobody typed: loops, scheduled prompts, and going on after background work."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, Wire, say
from locus_code.engine import background, wake
from locus_code.engine import export as export_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.wake import BY_AGENT, BY_YOU, Cron, ScheduleError, Waker

# ---------------------------------------------------------------- intervals --


@pytest.mark.parametrize(
    ("written", "seconds"),
    [
        ("30s", 30),
        ("5m", 300),
        ("1h30m", 5400),
        ("2 hours", 7200),
        ("1.5h", 5400),
        ("90 sec", 90),
        ("1d", 86400),
        ("10 Minutes", 600),
    ],
)
def test_an_interval_is_read_the_way_people_write_it(written: str, seconds: int) -> None:
    assert wake.parse_interval(written) == seconds


@pytest.mark.parametrize("written", ["", "5", "soon", "5m later", "m5", "5 parsecs", "-5m x"])
def test_what_is_not_an_interval_is_not_taken_for_one(written: str) -> None:
    assert wake.parse_interval(written) is None


def test_a_loop_line_is_split_into_its_interval_and_its_prompt() -> None:
    assert wake.split_interval("5m check the build") == (300, "check the build")
    assert wake.split_interval("every 2 hours run the tests") == (7200, "run the tests")
    assert wake.split_interval("10 minutes look\n  at the queue") == (600, "look\n  at the queue")
    assert wake.split_interval("5m") == (300, "")
    # No interval: the whole line is the prompt, and the agent paces the loop.
    assert wake.split_interval("check the deploy") == (None, "check the deploy")
    assert wake.split_interval("every morning say hello") == (None, "every morning say hello")


def test_a_length_of_time_is_spelled_short() -> None:
    assert [wake.spell(s) for s in (0, 45, 60, 300, 5400, 90061)] == [
        "0s",
        "45s",
        "1m",
        "5m",
        "1h 30m",
        "1d 1h",
    ]


# --------------------------------------------------------------------- cron --


def at(*parts: int) -> float:
    return datetime(*parts).timestamp()  # type: ignore[arg-type]


def test_cron_finds_the_next_minute_that_matches() -> None:
    quarter = Cron.parse("*/15 * * * *")
    assert quarter.next_after(at(2026, 6, 3, 10, 7)) == at(2026, 6, 3, 10, 15)
    assert quarter.next_after(at(2026, 6, 3, 10, 15)) == at(2026, 6, 3, 10, 30), "strictly later"
    # 5 June 2026 is a Friday: the next weekday morning is Monday the 8th.
    weekdays = Cron.parse("0 9 * * 1-5")
    assert weekdays.next_after(at(2026, 6, 5, 10, 0)) == at(2026, 6, 8, 9, 0)
    assert Cron.parse("0 0 1 * *").next_after(at(2026, 1, 15, 12, 0)) == at(2026, 2, 1, 0, 0)
    assert Cron.parse("30 18 31 12 *").next_after(at(2026, 12, 31, 18, 30)) == at(
        2027, 12, 31, 18, 30
    )
    assert Cron.parse("0 12 29 2 *").next_after(at(2026, 3, 1, 0, 0)) == at(2028, 2, 29, 12, 0)


def test_cron_counts_a_day_that_matches_either_day_field() -> None:
    # The 13th or a Friday, as cron reads two day fields that both name days.
    either = Cron.parse("0 0 13 * 5")
    assert either.next_after(at(2026, 6, 1, 0, 0)) == at(2026, 6, 5, 0, 0)  # a Friday
    assert either.next_after(at(2026, 6, 12, 0, 0)) == at(2026, 6, 13, 0, 0)  # the 13th
    # Sunday is 0 and 7.
    assert Cron.parse("0 8 * * 7") == Cron.parse("0 8 * * 7")
    assert Cron.parse("0 8 * * 7").weekdays == Cron.parse("0 8 * * 0").weekdays == frozenset({0})
    assert Cron.parse("0 8 * * 0").next_after(at(2026, 6, 5, 0, 0)) == at(2026, 6, 7, 8, 0)


@pytest.mark.parametrize(
    ("written", "why"),
    [
        ("* * * *", "five fields"),
        ("60 * * * *", "outside 0-59"),
        ("* 24 * * *", "outside 0-23"),
        ("* * 0 * *", "outside 1-31"),
        ("* * * 13 *", "outside 1-12"),
        ("* * * * 8", "outside 0-7"),
        ("*/0 * * * *", "outside 0-59"),
        ("5-1 * * * *", "outside 0-59"),
        ("a * * * *", "not a cron field"),
        ("1,,2 * * * *", "not a cron field"),
    ],
)
def test_a_cron_expression_that_cannot_be_read_says_why(written: str, why: str) -> None:
    with pytest.raises(ScheduleError, match=why):
        Cron.parse(written)


def test_a_cron_expression_that_never_comes_due_is_refused() -> None:
    assert Cron.parse("0 0 31 2 *").next_after(at(2026, 1, 1, 0, 0)) is None
    waker = Waker(send=_ignore, say=_ignore_say)
    with pytest.raises(ScheduleError, match="never comes due"):
        waker.add("never", by=BY_AGENT, cron="0 0 31 2 *")


# -------------------------------------------------------------------- waker --


async def _ignore(woke: wake.Wake, withdrawn: bool) -> None:
    return None


async def _ignore_say(severity: str, title: str, detail: str) -> None:
    return None


class Clock:
    def __init__(self) -> None:
        self.now = at(2026, 6, 3, 10, 0)

    def __call__(self) -> float:
        return self.now

    def pass_(self, seconds: float) -> None:
        self.now += seconds


class Bench:
    """A waker on a clock the test moves, recording what it sends and says."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.sent: list[tuple[str, str, bool]] = []
        self.said: list[tuple[str, str, str]] = []
        self.waker = Waker(send=self._send, say=self._say, now=self.clock)

    async def _send(self, woke: wake.Wake, withdrawn: bool) -> None:
        self.sent.append((woke.id, woke.title, withdrawn))

    async def _say(self, severity: str, title: str, detail: str) -> None:
        self.said.append((severity, title, detail))

    async def after(self, seconds: float) -> None:
        self.clock.pass_(seconds)
        await self.waker.tick()


@pytest.fixture
async def bench() -> Any:
    made = Bench()
    yield made
    await made.waker.close()


async def test_a_loop_asks_for_a_turn_each_time_its_interval_passes(bench: Bench) -> None:
    entry = bench.waker.add("check the build", by=BY_YOU, every=300)
    assert (entry.id, entry.label, entry.title) == ("w1", "every 5m", "Loop w1 (every 5m)")

    await bench.after(299)
    assert bench.sent == []
    await bench.after(1)
    assert bench.sent == [("w1.1", "Loop w1 (every 5m)", False)]

    woke = bench.waker.take("w1.1")
    assert woke is not None and woke.prompt == "check the build" and entry.runs == 1
    assert bench.waker.take("w1.1") is None, "a wake is taken once"
    await bench.waker.finished(woke, stopped=False, failed=False)
    await bench.after(300)
    assert [sent[0] for sent in bench.sent] == ["w1.1", "w1.2"]


async def test_a_round_is_left_out_while_the_one_before_has_not_finished(bench: Bench) -> None:
    bench.waker.add("check the build", by=BY_YOU, every=60)
    await bench.after(60)
    await bench.after(60)  # still waiting for the client
    assert len(bench.sent) == 1
    woke = bench.waker.take("w1.1")
    assert woke is not None
    await bench.after(60)  # its turn is running
    assert len(bench.sent) == 1
    await bench.waker.finished(woke, stopped=False, failed=False)
    await bench.after(60)
    assert len(bench.sent) == 2, "rounds do not pile up: the loop goes on at its interval"


async def test_a_prompt_scheduled_once_is_sent_once(bench: Bench) -> None:
    entry = bench.waker.add("run the tests", by=BY_AGENT, delay=120)
    assert entry.title == "Scheduled prompt w1 (once)" and entry.how_to_end == "Set by the agent."
    await bench.after(120)
    assert bench.sent == [("w1.1", "Scheduled prompt w1 (once)", False)]
    assert bench.waker.entries == {}, "it lives on in its wake only"
    woke = bench.waker.take("w1.1")
    assert woke is not None and woke.prompt == "run the tests"
    await bench.waker.finished(woke, stopped=False, failed=False)
    await bench.after(3600)
    assert len(bench.sent) == 1


async def test_a_cron_schedule_fires_at_its_minutes(bench: Bench) -> None:
    entry = bench.waker.add("say the time", by=BY_AGENT, cron="*/15 * * * *")
    assert entry.label == "cron */15 * * * *" and entry.due == at(2026, 6, 3, 10, 15)
    await bench.after(14 * 60)
    assert bench.sent == []
    await bench.after(60)
    assert len(bench.sent) == 1 and entry.due == at(2026, 6, 3, 10, 30)


async def test_ending_a_schedule_takes_back_the_round_that_was_waiting(bench: Bench) -> None:
    entry = bench.waker.add("check the build", by=BY_YOU, every=60)
    await bench.after(60)
    await bench.waker.remove(entry)
    assert bench.sent == [
        ("w1.1", "Loop w1 (every 1m)", False),
        ("w1.1", "Loop w1 (every 1m)", True),
    ]
    assert bench.waker.take("w1.1") is None
    await bench.after(600)
    assert len(bench.sent) == 2


async def test_ending_every_schedule_leaves_background_news_waiting(bench: Bench) -> None:
    bench.waker.add("one", by=BY_YOU, every=60)
    bench.waker.add("two", by=BY_AGENT, delay=60)
    await bench.after(60)
    assert await bench.waker.background("Going on", "the report is below")
    assert await bench.waker.clear() == 1, "the prompt sent once had left the list already"
    withdrawn = [sent[0] for sent in bench.sent if sent[2]]
    assert sorted(withdrawn) == ["w1.1", "w2.2"]
    assert [woke.title for woke in bench.waker.pending.values()] == ["Going on"]


async def test_background_news_waits_once_however_often_it_is_raised(bench: Bench) -> None:
    assert await bench.waker.background("Going on", "first")
    assert not await bench.waker.background("Going on", "second")
    (waiting,) = bench.waker.pending.values()
    woke = bench.waker.take(waiting.id)
    assert woke is not None and woke.background and woke.prompt == "first"
    assert not await bench.waker.background("Going on", "third"), "its turn is running"
    await bench.waker.finished(woke, stopped=False, failed=False)
    assert await bench.waker.background("Going on", "fourth")


async def test_a_self_paced_loop_runs_again_only_when_the_agent_asks(bench: Bench) -> None:
    entry = bench.waker.add("watch the deploy", by=BY_YOU, paced=True)
    assert entry.label == "self-paced" and entry.due is None
    first = bench.waker.begin(entry)
    assert first.first and bench.waker.running is first

    said = bench.waker.later(120, "the deploy to finish")
    assert said.startswith("The loop w1 runs its next round in 2m.")
    await bench.waker.finished(first, stopped=False, failed=False)
    assert entry.due == bench.clock.now + 120 and bench.said == []

    await bench.after(120)
    second = bench.waker.take(bench.sent[-1][0])
    assert second is not None
    await bench.waker.finished(second, stopped=False, failed=False)
    assert bench.waker.entries == {}
    assert bench.said == [
        (
            "info",
            "Loop w1 (self-paced) ended",
            "It ran 2x; the agent did not ask for another round.",
        )
    ]


async def test_continue_later_outside_a_loop_schedules_a_prompt_of_its_own(bench: Bench) -> None:
    said = bench.waker.later(3, "the review  to\nland")
    assert said.startswith("Scheduled w1: you are started again in 10s."), "never under 10 s"
    (entry,) = bench.waker.entries.values()
    assert entry.by == BY_AGENT and not entry.repeats
    assert entry.prompt == "Continue the work you paused. You were waiting for: the review to land"
    await bench.after(10)
    assert bench.sent == [("w1.1", "Scheduled prompt w1 (once)", False)]


async def test_an_interrupted_round_ends_its_schedule(bench: Bench) -> None:
    entry = bench.waker.add("check the build", by=BY_YOU, every=60)
    woke = bench.waker.begin(entry)
    await bench.waker.finished(woke, stopped=True, failed=False)
    assert bench.waker.entries == {}
    assert bench.said[0][:2] == ("info", "Stopped Loop w1 (every 1m)")
    await bench.after(600)
    assert bench.sent == []


async def test_a_schedule_whose_rounds_keep_failing_is_ended(bench: Bench) -> None:
    entry = bench.waker.add("check the build", by=BY_YOU, every=60)
    for round_no in range(wake.MAX_FAILURES):
        assert bench.waker.holds(entry), f"still set before failure {round_no + 1}"
        await bench.waker.finished(bench.waker.begin(entry), stopped=False, failed=True)
    assert bench.waker.entries == {}
    assert bench.said == [
        (
            "warning",
            "Stopped Loop w1 (every 1m)",
            "Its last 3 rounds failed. /loop starts it again.",
        )
    ]


async def test_a_good_round_forgives_the_failures_before_it(bench: Bench) -> None:
    entry = bench.waker.add("check the build", by=BY_YOU, every=60)
    for failed in (True, True, False, True, True):
        await bench.waker.finished(bench.waker.begin(entry), stopped=False, failed=failed)
    assert bench.waker.holds(entry)


async def test_a_repeating_schedule_ends_after_a_week(bench: Bench) -> None:
    bench.waker.add("check the build", by=BY_YOU, every=6 * 86_400)
    bench.waker.add("say hello", by=BY_AGENT, delay=wake.MAX_DELAY_SECONDS)
    await bench.after(wake.EXPIRES_SECONDS)
    assert bench.said[0][:2] == ("info", "Loop w1 (every 6d) ended")
    assert [sent[1] for sent in bench.sent] == ["Scheduled prompt w2 (once)"], "once is not cut"


async def test_what_cannot_be_scheduled_is_refused_with_the_reason(bench: Bench) -> None:
    add = bench.waker.add
    with pytest.raises(ScheduleError, match="no prompt"):
        add("   ", by=BY_YOU, every=60)
    with pytest.raises(ScheduleError, match="longer than 4,000"):
        add("x" * 4001, by=BY_YOU, every=60)
    with pytest.raises(ScheduleError, match="shortest interval is 10s"):
        add("fast", by=BY_YOU, every=5)
    with pytest.raises(ScheduleError, match="shortest interval is 1m"):
        add("fast", by=BY_AGENT, every=30)
    with pytest.raises(ScheduleError, match="longest interval is 7d"):
        add("slow", by=BY_YOU, every=8 * 86_400)
    with pytest.raises(ScheduleError, match="five fields"):
        add("odd", by=BY_AGENT, cron="hourly")
    # A refused schedule takes no number: the ids a person reads have no gaps.
    assert add("first", by=BY_YOU, every=60).id == "w1"
    for _ in range(wake.MAX_ENTRIES - 1):
        add("more", by=BY_AGENT, delay=60)
    with pytest.raises(ScheduleError, match="20 schedules are already set"):
        add("one too many", by=BY_YOU, every=60)
    assert bench.waker.find("w1") is bench.waker.find("1") is bench.waker.find(" W1 ")
    assert bench.waker.find("w99") is None


async def test_a_delay_is_kept_within_its_bounds(bench: Bench) -> None:
    soon = bench.waker.add("soon", by=BY_AGENT, delay=0.5)
    late = bench.waker.add("late", by=BY_AGENT, delay=10**9)
    assert soon.due == bench.clock.now + wake.MIN_DELAY_SECONDS
    assert late.due == bench.clock.now + wake.MAX_DELAY_SECONDS


async def test_a_wake_asked_for_during_another_turn_is_offered_again(bench: Bench) -> None:
    bench.waker.add("check the build", by=BY_YOU, every=60)
    await bench.after(60)
    bench.waker.defer("w1.1")
    bench.waker.defer("gone")
    await bench.waker.release()
    assert bench.sent == [("w1.1", "Loop w1 (every 1m)", False)] * 2
    await bench.waker.release()
    assert len(bench.sent) == 2, "offered again once"


async def test_the_list_says_when_each_schedule_runs_next(bench: Bench) -> None:
    bench.waker.add("check the build\nand the deploy", by=BY_YOU, every=300)
    bench.waker.add("run the tests", by=BY_AGENT, delay=3600)
    bench.clock.pass_(60)
    assert bench.waker.lines() == [
        "w1 · every 5m · next in 4m · check the build and the deploy",
        "w2 · once, set by the agent · next in 59m · run the tests",
    ]


async def test_the_timer_fires_by_itself_and_stops_with_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(wake.schedules, "MIN_DELAY_SECONDS", 0.05)
    sent: list[str] = []

    async def send(woke: wake.Wake, withdrawn: bool) -> None:
        sent.append(woke.id)

    waker = Waker(send=send, say=_ignore_say)
    waker.add("soon", by=BY_AGENT, delay=0.05)
    waker.add("later", by=BY_AGENT, delay=30)
    await asyncio.sleep(0.4)
    assert sent == ["w1.1"]
    await waker.close()
    assert waker.entries == {} and waker.pending == {}
    assert waker._timer is None


async def test_a_failure_to_reach_the_client_does_not_stop_the_schedule(bench: Bench) -> None:
    async def broken(woke: wake.Wake, withdrawn: bool) -> None:
        raise ConnectionError("the client went away")

    bench.waker._send = broken
    entry = bench.waker.add("check the build", by=BY_YOU, every=60)
    await bench.after(60)
    assert bench.waker.holds(entry) and entry.due == bench.clock.now + 60
    await bench.waker.remove(entry)


# -------------------------------------------------------------------- tools --


async def test_the_agent_schedules_lists_and_ends_a_prompt(bench: Bench) -> None:
    tools = {made.name: made.fn for made in wake.make_tools(bench.waker, bench._say)}
    assert sorted(tools) == sorted(wake.NAMES)

    assert await tools["schedule_list"]() == "Nothing is scheduled."
    made = await tools["schedule_create"]("Check whether the build is green.", every_seconds=600)
    assert made == "Scheduled w1 (every 10m); it first runs in 10m."
    assert bench.said == [("info", "Scheduled w1 (every 10m)", "Check whether the build is green.")]
    once = await tools["schedule_create"]("Run the tests.", delay_seconds=90)
    assert once == "Scheduled w2 (once); it first runs in 1m 30s."
    by_cron = await tools["schedule_create"]("Say good morning.", cron="0 9 * * 1-5")
    assert by_cron.startswith("Scheduled w3 (cron 0 9 * * 1-5); it first runs in ")
    assert (await tools["schedule_list"]()).splitlines()[0] == (
        "w1 · every 10m, set by the agent · next in 10m · Check whether the build is green."
    )

    assert await tools["schedule_delete"]("w2") == "Ended w2. It will not run again."
    assert bench.said[-1] == ("info", "Ended Scheduled prompt w2 (once)", "")
    missing = await tools["schedule_delete"]("w2")
    assert missing.startswith("Error: nothing is scheduled as 'w2'.")
    assert sorted(bench.waker.entries) == ["w1", "w3"]


async def test_a_schedule_names_exactly_one_timing(bench: Bench) -> None:
    create = {made.name: made.fn for made in wake.make_tools(bench.waker, bench._say)}[
        "schedule_create"
    ]
    one = "Error: give exactly one of delay_seconds, every_seconds and cron."
    assert await create("x") == one
    assert await create("x", delay_seconds=60, every_seconds=60) == one
    assert await create("x", every_seconds=60, cron="* * * * *") == one
    assert await create("x", every_seconds=20) == "Error: the shortest interval is 1m."
    assert await create("x", cron="61 * * * *") == ("Error: the minute field '61' is outside 0-59.")
    assert bench.waker.entries == {} and bench.said == []


# ------------------------------------------------------------------ session --


class WakingHost(RecordingHost):
    """A host that can be asked to start a turn, as the terminal client can."""

    can_wake = True
    interactive = True

    def __init__(self) -> None:
        super().__init__()
        self.wakes: list[tuple[str, str, bool]] = []

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        self.wakes.append((wake_id, title, withdrawn))

    def waiting(self) -> list[str]:
        gone = {wake_id for wake_id, _, withdrawn in self.wakes if withdrawn}
        return [
            wake_id for wake_id, _, withdrawn in self.wakes if not withdrawn and wake_id not in gone
        ]


def is_main(model: Any) -> bool:
    system = next((m.content or "" for m in model.received_messages[-1] if m.role == "system"), "")
    return "You are Locus Code" in system


def last_user(model: Any) -> str:
    return next(
        (m.content or "" for m in reversed(model.received_messages[-1]) if m.role == "user"), ""
    )


async def waking(project: Path, clock: Clock | None = None) -> tuple[Session, WakingHost, Clock]:
    host = WakingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    clock = clock or Clock()
    session.waker._now = clock
    return session, host, clock


def record(session: Session) -> list[dict[str, Any]]:
    return session.store.shown()


async def test_a_loop_runs_now_and_again_at_its_interval(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        received.append(last_user(self))
        return text(f"Round {len(received)}: the build is green.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, clock = await waking(project)
    assert "loop" in [info.name for info in session.command_infos()]
    assert set(wake.NAMES) <= set(session.status()["tools"])

    first = await session.prompt(say("/loop 5m check the build"))

    assert first.text == "Round 1: the build is green."
    assert ("info", "Loop w1 (every 5m) started", "/loop stop w1 ends it.") in host.notices
    assert host.user == [], "the person typed it: their client has shown it"
    assert received[0].startswith("check the build\n\n<system-reminder>")
    assert "the prompt of the schedule w1 (every 5m), set by the user" in received[0]
    assert 'end it with schedule_delete("w1")' in received[0]
    assert host.wakes == []

    clock.pass_(300)
    await session.waker.tick()
    assert host.wakes == [("w1.2", "Loop w1 (every 5m)", False)]

    second = await session.wake("w1.2")

    assert second.text == "Round 2: the build is green."
    assert ("info", "Loop w1 (every 5m)", "/loop stop w1 ends it.") in host.notices
    assert host.user == ["check the build"], "nobody typed it: the engine shows it"
    assert received[1].startswith("check the build\n\n<system-reminder>")
    users = [entry for entry in record(session) if entry["kind"] == "user"]
    assert [(u["text"], u.get("woke"), u["turn"]) for u in users] == [
        ("/loop 5m check the build", None, 1),
        ("check the build", "Loop w1 (every 5m)", 2),
    ]
    assert session.waker.running is None
    await session.close()
    assert session.waker.entries == {}, "a schedule ends with its session"


async def test_a_saved_loop_round_is_shown_again_as_it_was(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Green."))
    session, host, clock = await waking(project)
    await session.prompt(say("/loop 5m check the build"))
    clock.pass_(300)
    await session.waker.tick()
    await session.wake("w1.2")
    host.user.clear()
    host.notices.clear()

    await session.replay()

    assert host.user == ["/loop 5m check the build", "check the build"]
    assert [n[1] for n in host.notices] == ["Loop w1 (every 5m) started", "Loop w1 (every 5m)"]
    written = export_mod.to_markdown(record(session), title="t", facts={})
    assert "> Loop w1 (every 5m)\n\n## Scheduled prompt\n\ncheck the build" in written
    assert "## You\n\n/loop 5m check the build" in written
    await session.close()


async def test_loop_lists_and_ends_what_is_scheduled(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Done."))
    session, host, clock = await waking(project)

    await session.prompt(say("/loop"))
    assert host.notices[-1][:2] == ("info", "Scheduled: 0")
    assert host.notices[-1][2].startswith("Nothing is scheduled. /loop 5m <prompt>")

    await session.prompt(say("/loop 5m check the build"))
    await session.prompt(say("/loop every 2 hours run the tests"))
    await session.prompt(say("/loop list"))
    assert host.notices[-1] == (
        "info",
        "Scheduled: 2",
        "w1 · every 5m · next in 5m · check the build; w2 · every 2h · next in 2h · run the tests",
    )

    clock.pass_(300)
    await session.waker.tick()
    assert host.waiting() == ["w1.3"]
    await session.prompt(say("/loop stop w1"))
    assert host.notices[-1] == ("info", "Stopped Loop w1 (every 5m)", "")
    assert host.waiting() == [], "the round that was waiting is taken back"
    assert (await session.wake("w1.3")).stop_reason == "end_turn"

    await session.prompt(say("/loop stop nope"))
    assert host.notices[-1] == ("info", "Nothing is scheduled as nope", "/loop lists them.")
    await session.prompt(say("/loop stop"))
    assert host.notices[-1] == ("info", "Stopped", "1 schedule ended.")
    await session.prompt(say("/loop stop all"))
    assert host.notices[-1] == ("info", "Nothing is scheduled", "")
    await session.close()


async def test_a_loop_that_cannot_be_set_says_why(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def script(self: Any, *a: Any, **k: Any) -> Any:
        calls.append(last_user(self))
        return text("Done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, _ = await waking(project)

    await session.prompt(say("/loop 2s spin"))
    assert host.notices[-1] == (
        "warning",
        "Could not start the loop",
        "The shortest interval is 10s.",
    )
    await session.prompt(say("/loop 5m"))
    assert host.notices[-1] == (
        "warning",
        "Could not start the loop",
        "There is no prompt to send.",
    )
    await session.prompt(say("/loop 5m /rewind last"))
    assert host.notices[-1] == ("warning", "Not a prompt to loop", "/rewind is run by you, once.")
    assert calls == [] and session.waker.entries == {}

    # A prompt command of the project is a prompt like any other.
    await session.prompt(say("/loop 5m /review"))
    assert len(calls) == 1 and "Review the changes" in calls[0]
    assert list(session.waker.entries) == ["w1"]
    await session.close()


async def test_a_self_paced_loop_goes_on_while_the_agent_asks_for_more(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rounds: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not results:
            rounds.append(last_user(self))
            if len(rounds) == 1:
                return tool_call(
                    "continue_later",
                    call_id="c1",
                    arguments={"delay_seconds": 120, "reason": "the deploy to finish"},
                )
            return text("The deploy finished: all healthy.")
        assert results[0].startswith("The loop w1 runs its next round in 2m.")
        return text("Still deploying; I will look again in two minutes.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, clock = await waking(project)

    await session.prompt(say("/loop watch the deploy"))

    assert ("info", "Loop w1 (self-paced) started", "/loop stop w1 ends it.") in host.notices
    assert "This loop is self-paced: before you finish, call continue_later" in rounds[0]
    (entry,) = session.waker.entries.values()
    assert entry.due == clock.now + 120

    clock.pass_(120)
    await session.waker.tick()
    (waiting,) = host.waiting()
    result = await session.wake(waiting)

    assert result.text == "The deploy finished: all healthy."
    assert session.waker.entries == {}
    assert host.notices[-1] == (
        "info",
        "Loop w1 (self-paced) ended",
        "It ran 2x; the agent did not ask for another round.",
    )
    await session.close()


async def test_interrupting_a_round_ends_the_loop(project: Path) -> None:
    session, host, clock = await waking(project)
    turn = asyncio.create_task(session.prompt(say("/loop 5m slow")))
    while not any(v.status == "in_progress" and v.tool == "bash" for v in host.tools.values()):
        await asyncio.sleep(0.02)

    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    assert result.stop_reason == "cancelled"
    assert session.waker.entries == {}
    assert host.notices[-1][:2] == ("info", "Stopped Loop w1 (every 5m)")
    clock.pass_(900)
    await session.waker.tick()
    assert host.wakes == []
    await session.close()


async def test_the_agent_schedules_a_prompt_for_itself(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not results:
            received.append(last_user(self))
        if len(received) == 1 and not results:
            return tool_call(
                "schedule_create",
                call_id="s1",
                arguments={"prompt": "Run the tests and report.", "delay_seconds": 60},
            )
        if len(received) == 1:
            assert results[0] == "Scheduled w1 (once); it first runs in 1m."
            return text("I will run the tests in a minute.")
        return text("All 12 tests pass.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, clock = await waking(project)

    await session.prompt(say("run the tests in a minute"))
    assert ("info", "Scheduled w1 (once)", "Run the tests and report.") in host.notices
    (view,) = host.by_tool("schedule_create")
    assert view.summary == "Scheduled w1 (once); it first runs in 1m."
    assert view.text is None, "a one-line result is shown once, not twice"

    clock.pass_(60)
    await session.waker.tick()
    assert host.wakes == [("w1.1", "Scheduled prompt w1 (once)", False)]
    result = await session.wake("w1.1")

    assert result.text == "All 12 tests pass."
    assert host.user == ["Run the tests and report."]
    assert ("info", "Scheduled prompt w1 (once)", "Set by the agent.") in host.notices
    assert "set by you, earlier in this conversation" in received[1]
    assert "It was scheduled once and is not sent again." in received[1]
    assert session.waker.entries == {} and session.waker.pending == {}
    await session.close()


async def test_a_scheduled_prompt_cannot_run_what_only_a_person_runs(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Done."))
    session, host, clock = await waking(project)
    session.waker.add("/rewind last", by=BY_AGENT, every=60)
    clock.pass_(60)
    await session.waker.tick()

    result = await session.wake("w1.1")

    assert result.stop_reason == "end_turn" and result.text == ""
    assert host.notices[-1] == (
        "warning",
        "Scheduled prompt w1 (every 1m) was not run",
        "Its prompt is /rewind, which only you can run. The schedule was ended.",
    )
    assert session.waker.entries == {} and session.meta.turns == 0
    await session.close()


async def test_a_wake_that_is_gone_or_early_does_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Done."))
    session, host, clock = await waking(project)

    assert (await session.wake("w9.9")).stop_reason == "end_turn"
    assert host.notices == [] and session.meta.turns == 0

    session.waker.add("check the build", by=BY_AGENT, every=60)
    clock.pass_(60)
    await session.waker.tick()
    session._busy = True  # another turn got in first
    assert (await session.wake("w1.1")).stop_reason == "end_turn"
    session._busy = False
    assert session.meta.turns == 0 and "w1.1" in session.waker.pending
    await session.prompt(say("hello"))
    assert host.wakes == [("w1.1", "Scheduled prompt w1 (every 1m)", False)] * 2, "offered again"
    assert (await session.wake("w1.1")).text == "Done."
    await session.close()


async def test_a_client_that_cannot_be_woken_gets_no_loops(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Done."))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert not set(wake.NAMES) & set(session.status()["tools"])
    assert "loop" not in [info.name for info in session.command_infos()]
    assert "continue_later" not in session.system_prompt
    await session.prompt(say("/loop 5m check the build"))
    assert host.notices[-1] == (
        "warning",
        "Loops are not available here",
        "This client cannot be asked to start a turn.",
    )
    await session.close()

    (home / "settings.json").write_text(json.dumps({"wake": False}), encoding="utf-8")
    off = WakingHost()
    session = await Session.create(cwd=project, host=off, model="demo:coder")
    assert not set(wake.NAMES) & set(session.status()["tools"])
    await session.prompt(say("/loop 5m check the build"))
    assert off.notices[-1][2] == "They are turned off in the settings (wake)."
    await session.close()


def start_in_background(agent: str = "explore") -> Any:
    return tool_call(
        "task",
        call_id="t1",
        arguments={
            "description": "count the files",
            "prompt": "Count the files under src.",
            "subagent_type": agent,
            "background": True,
        },
    )


async def test_the_agent_goes_on_when_background_work_ends(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[str] = []
    offered_to_subagent: set[str] = set()

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            offered_to_subagent.update(offered)
            return text("There is 1 file under src: src/calc.py.")
        if not results:
            received.append(last_user(self))
            if len(received) == 1:
                return start_in_background()
            return text("The count came back: one file, src/calc.py.")
        return text("Counting in the background; I will report when it is done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, _ = await waking(project)

    await session.prompt(say("count the files under src in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)
    for _ in range(50):
        if host.waiting():
            break
        await asyncio.sleep(0.02)

    (waiting,) = host.waiting()
    assert host.wakes == [(waiting, "Going on: background work ended", False)]
    result = await session.wake(waiting)

    assert result.text == "The count came back: one file, src/calc.py."
    assert received[1].startswith(prompt_mod.BACKGROUND_WAKE)
    assert "The background subagent bg1 (count the files) finished" in received[1]
    assert "There is 1 file under src" in received[1]
    assert host.user == [], "nothing is shown as typed by the person"
    assert ("info", "Going on: background work ended", "bg1") in host.notices
    woken = [entry for entry in record(session) if entry.get("woke")]
    assert [(w["kind"], w["text"], w["woke"]) for w in woken] == [
        ("user", "", "Going on: background work ended")
    ]
    assert not set(wake.NAMES) & offered_to_subagent, "a subagent schedules nothing"
    # Its report was read: nothing asks for another turn.
    assert host.waiting() == [waiting] and session.waker.pending == {}
    host.user.clear()
    host.notices.clear()
    await session.replay()
    assert host.user == ["count the files under src in the background"]
    assert "Going on: background work ended" in [n[1] for n in host.notices]
    await session.close()


async def test_background_work_the_person_stopped_starts_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(background.jobs, "STOP_GRACE_SECONDS", 0.2)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return tool_call("bash", call_id="b1", arguments={"command": "mkdir asked"})
        return start_in_background("general") if not results else text("Started.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session, host, _ = await waking(project)
    host.gate = asyncio.Event()  # the subagent's command waits for an answer that never comes

    await session.prompt(say("count the files in the background"))
    (job,) = session.jobs.all()
    for _ in range(100):
        if host.requests:
            break
        await asyncio.sleep(0.02)
    assert job.running
    await session.prompt(say("/tasks stop"))
    await asyncio.wait_for(job.done.wait(), 15)
    await asyncio.sleep(0.1)

    assert job.status == "stopped"
    assert host.wakes == [], "what the person stopped is not news to go on with"
    await session.close()


async def test_going_on_after_background_work_can_be_turned_off(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("One file.")
        return start_in_background() if not results else text("Started.")

    monkeypatch.setattr(DemoModel, "_script", script)
    (home / "settings.json").write_text(
        json.dumps({"wake": {"background": False}}), encoding="utf-8"
    )
    session, host, _ = await waking(project)
    assert set(wake.NAMES) <= set(session.status()["tools"]), "loops stay available"

    await session.prompt(say("count the files in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)
    await asyncio.sleep(0.1)

    assert host.wakes == []
    assert not job.collected, "the report waits for the person's next message"
    await session.close()


# --------------------------------------------------------------------- wire --


async def test_the_engine_asks_its_client_for_a_turn_and_runs_it(home: Path, project: Path) -> None:
    client = await Wire.start(home, "--model", "demo:coder")
    try:
        await client.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {"_meta": {"locus": {"askUser": True, "wake": True}}},
                "clientInfo": {"name": "tests", "version": "0"},
            },
        )
        opened = await client.request("session/new", {"cwd": str(project), "mcpServers": []})
        session_id = opened["sessionId"]
        await client.until(lambda: bool(client.of("available_commands_update")))
        commands = client.of("available_commands_update")[-1]["availableCommands"]
        assert "loop" in [command["name"] for command in commands]
        assert "schedule_create" in opened["_meta"]["locus"]["tools"]

        call = {"tool": "schedule_create", "args": {"prompt": "hello again", "delay_seconds": 5}}
        await client.prompt(session_id, f"json {json.dumps(call)}")
        await client.until(lambda: any("wakeId" in update for update in client.updates), 20)
        asked = next(update for update in client.updates if "wakeId" in update)
        assert asked == {
            "sessionId": session_id,
            "wakeId": "w1.1",
            "title": "Scheduled prompt w1 (once)",
        }

        before = len(client.updates)
        result = await client.request(
            "session/prompt",
            {"sessionId": session_id, "prompt": [], "_meta": {"locus": {"wake": "w1.1"}}},
        )
        assert result["stopReason"] == "end_turn"
        shown = client.updates[before:]
        kinds = [update.get("sessionUpdate") for update in shown]
        assert kinds.index("notice") < kinds.index("user_message_chunk")
        notice = next(update for update in shown if update.get("sessionUpdate") == "notice")
        assert notice["title"] == "Scheduled prompt w1 (once)"
        typed = next(u for u in shown if u.get("sessionUpdate") == "user_message_chunk")
        assert typed["content"]["text"] == "hello again"
        assert "agent_message_chunk" in kinds

        # The same wake a second time, and one the engine never sent: nothing runs.
        for wake_id in ("w1.1", "made-up"):
            again = await client.request(
                "session/prompt",
                {"sessionId": session_id, "prompt": [], "_meta": {"locus": {"wake": wake_id}}},
            )
            assert again["stopReason"] == "end_turn"
        status = await client.request("_locus/status", {"sessionId": session_id})
        assert status["sessionId"] == session_id
    finally:
        code, stderr = await client.close()
    assert code == 0, stderr


async def test_a_client_that_does_not_say_it_can_be_woken_is_not_offered_loops(
    wire: Wire, project: Path
) -> None:
    await wire.initialize()
    opened = await wire.request("session/new", {"cwd": str(project), "mcpServers": []})
    await wire.until(lambda: bool(wire.of("available_commands_update")))
    commands = wire.of("available_commands_update")[-1]["availableCommands"]
    assert "loop" not in [command["name"] for command in commands]
    assert "schedule_create" not in opened["_meta"]["locus"]["tools"]
    await wire.prompt(opened["sessionId"], "/loop 5m hello")
    assert wire.of("notice")[-1]["title"] == "Loops are not available here"


# ------------------------------------------- kept with the session --


async def test_what_is_scheduled_is_handed_over_whenever_it_changes() -> None:
    clock = Clock()
    kept: list[list[dict[str, Any]]] = []

    async def nothing(*_: Any) -> None:
        return None

    waker = Waker(send=nothing, say=nothing, now=clock, keep=kept.append)
    every = waker.add("check the build", by=BY_YOU, every=300)
    once = waker.add("run the tests", by=BY_AGENT, delay=60)

    assert [[item["id"] for item in items] for items in kept] == [["w1"], ["w1", "w2"]]
    assert kept[-1][0] == {
        "id": "w1",
        "prompt": "check the build",
        "by": BY_YOU,
        "every": 300.0,
        "cron": None,
        "paced": False,
        "due": clock.now + 300,
        "created": clock.now,
        "runs": 0,
    }

    clock.pass_(60)
    await waker.tick()
    assert [item["id"] for item in kept[-1]] == ["w1"], "a prompt sent once is not kept after it"
    assert not waker.holds(once)

    await waker.remove(every)
    assert kept[-1] == []
    await waker.close()


async def test_a_waker_takes_up_what_a_session_was_closed_with(bench: Bench) -> None:
    now = bench.clock.now
    back = bench.waker.restore(
        [
            {
                "id": "w2",
                "prompt": "check the build",
                "by": BY_YOU,
                "every": 300,
                "due": now + 120,
                "created": now - 600,
                "runs": 2,
            },
            {
                "id": "w3",
                "prompt": "run the tests",
                "by": BY_AGENT,
                "due": now - 900,
                "created": now - 1800,
            },
            {
                "id": "w5",
                "prompt": "say good morning",
                "by": BY_YOU,
                "cron": "0 9 * * *",
                "due": now - 60,
                "created": now - 86400,
            },
            {
                "id": "w6",
                "prompt": "watch the deploy",
                "by": BY_YOU,
                "paced": True,
                "due": now - 30,
                "created": now - 300,
            },
        ]
    )

    assert [entry.id for entry in back] == ["w2", "w3", "w5", "w6"]
    by_id = {entry.id: entry for entry in back}
    assert by_id["w2"].due == now + 120 and by_id["w2"].runs == 2
    assert by_id["w3"].due == now + wake.MIN_DELAY_SECONDS, "missed while closed: sent shortly"
    assert by_id["w3"].by == BY_AGENT
    assert by_id["w5"].due == at(2026, 6, 4, 9, 0), "a repeating one waits for its next time"
    assert by_id["w6"].due == now + wake.MIN_DELAY_SECONDS
    assert bench.waker.add("another", by=BY_YOU, every=60).id == "w7", "ids go on, not over"

    await bench.after(wake.MIN_DELAY_SECONDS)
    assert [title for _, title, _ in bench.sent] == [
        "Scheduled prompt w3 (once)",
        "Loop w6 (self-paced)",
    ]


async def test_what_cannot_go_on_is_left_out(bench: Bench) -> None:
    now = bench.clock.now
    week = wake.EXPIRES_SECONDS
    back = bench.waker.restore(
        [
            "not an entry",
            {"id": "w1", "prompt": "", "by": BY_YOU, "every": 300, "due": now + 1},
            {"id": "x9", "prompt": "bad id", "by": BY_YOU, "every": 300, "due": now + 1},
            {
                "id": "w2",
                "prompt": "too old",
                "by": BY_YOU,
                "every": 300,
                "due": now + 1,
                "created": now - week,
            },
            {
                "id": "w3",
                "prompt": "cut off",
                "by": BY_YOU,
                "paced": True,
                "due": None,
                "created": now,
            },
            {"id": "w4", "prompt": "bad cron", "by": BY_YOU, "cron": "every day", "due": now + 1},
            {"id": "w5", "prompt": "bad number", "by": BY_YOU, "every": "soon", "due": now + 1},
            {
                "id": "w6",
                "prompt": "kept",
                "by": BY_YOU,
                "every": 300,
                "due": now + 1,
                "created": now,
            },
            {"id": "w6", "prompt": "same id again", "by": BY_YOU, "every": 300, "due": now + 1},
        ]
    )

    assert [(entry.id, entry.prompt) for entry in back] == [("w6", "kept")]
    assert list(bench.waker.entries) == ["w6"]


async def reopened(project: Path, session_id: str, host: RecordingHost) -> Session:
    from locus_code.engine.store import SessionStore

    return await Session.open(store=SessionStore(project.resolve(), session_id), host=host)


async def test_a_resumed_session_takes_up_its_loop(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        return text("The build is green.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=WakingHost(), model="demo:coder")
    await session.prompt(say("/loop 5m check the build"))
    saved = json.loads((session.store.dir / "schedules.json").read_text(encoding="utf-8"))
    assert [(item["id"], item["prompt"], item["every"]) for item in saved] == [
        ("w1", "check the build", 300.0)
    ]
    await session.close()

    host = WakingHost()
    again = await reopened(project, session.id, host)
    await again.tell_opening()

    assert list(again.waker.entries) == ["w1"]
    assert again.waker.entries["w1"].runs == 1
    severity, title, detail = host.notices[-1]
    assert (severity, title) == ("info", "1 schedule of this session is back")
    assert detail.startswith("w1 · every 5m · next in ")
    assert detail.endswith("check the build. /loop stop ends them.")

    again.waker._now = lambda: time.time() + 301
    await again.waker.tick()
    assert host.wakes == [("w1.1", "Loop w1 (every 5m)", False)]
    result = await again.wake("w1.1")
    assert result.text == "The build is green."

    await again.prompt(say("/loop stop"))
    assert not (again.store.dir / "schedules.json").exists(), "nothing is left to take up"
    await again.close()


async def test_a_client_that_cannot_be_woken_leaves_the_schedules_as_they_are(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        return text("The build is green.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=WakingHost(), model="demo:coder")
    await session.prompt(say("/loop 5m check the build"))
    await session.close()

    host = RecordingHost()
    plain = await reopened(project, session.id, host)
    await plain.tell_opening()

    assert plain.waker.entries == {}
    assert not any("back" in title for _, title, _ in host.notices)
    await plain.prompt(say("hello"))
    await plain.close()
    assert (plain.store.dir / "schedules.json").is_file(), "they wait for a client that can"

    back = await reopened(project, session.id, WakingHost())
    assert list(back.waker.entries) == ["w1"]
    await back.close()
