# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The spending limit holds against the ways round it.

The limit is the person's (or their administrator's). What the agent can do
by itself must not lift it or spend past it: a schedule it sets, a subagent it
starts, a settings file it writes while the session runs, a session record
that was damaged.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import budget
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.session.common import _Turn
from locus_code.engine.settings import Settings
from locus_code.engine.store import SessionStore
from locus_code.engine.wake import BY_AGENT

PRICES = {"prices": {"demo:coder": {"input": 1000, "output": 2000}}}


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The model calls made, each answered with one line."""
    seen: list[str] = []

    def script(self: Any, *a: Any, **k: Any) -> Any:
        seen.append("a model call")
        return text("Done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


def limited(home: Path, usd: float) -> None:
    (home / "settings.json").write_text(
        json.dumps({**PRICES, "budget": {"maxCostUsd": usd}}), encoding="utf-8"
    )


async def test_a_schedule_the_agent_set_does_not_lift_the_limit(
    project: Path, home: Path, calls: list[str]
) -> None:
    from test_hardening_woken_turns import waking

    limited(home, 5)
    session, host, clock = await waking(project)
    session.waker.add("/budget off", by=BY_AGENT, delay=60)

    clock.pass_(60)
    await session.waker.tick()
    (wake_id, _, _) = host.wakes[-1]
    await session.wake(wake_id)

    assert session.budget.max_cost_usd == 5.0 and session.meta.budget == {}
    assert calls == [], "and the words did not reach the model either"
    assert any("only you can run" in detail for _, _, detail in host.notices)
    await session.close()


async def test_what_a_subagent_spends_ends_the_turn_that_waits_for_it(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The demo model as it is: "explore" hands the question to a subagent.
    limited(home, 1_000)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    reported: list[dict[str, int]] = []
    answer = DemoModel.complete

    async def complete(model: Any, *given: Any, **more: Any) -> Any:
        response = await answer(model, *given, **more)
        reported.append(dict(response.usage))
        return response

    monkeypatch.setattr(DemoModel, "complete", complete)

    await session.prompt(say("explore the project"))

    # Every call is in the session's totals: the agent's two and the subagent's.
    assert len(reported) >= 4
    used = sum(u["prompt_tokens"] + u["completion_tokens"] for u in reported)
    assert session.tokens.total == used
    assert session.spent == pytest.approx(
        sum(u["prompt_tokens"] * 1000 + u["completion_tokens"] * 2000 for u in reported) / 1e6
    )
    await session.close()


async def test_a_subagent_that_reaches_the_limit_stops_the_turn(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    limited(home, 1)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    cancelled: list[str | None] = []
    monkeypatch.setattr(
        type(session.agent), "cancel", lambda self, thread_id=None: cancelled.append(thread_id) or 0
    )
    session._turn = _Turn(number=1)
    call = SimpleNamespace(usage={"prompt_tokens": 1_000, "completion_tokens": 0}, cost_usd=None)

    # One model call of a subagent: a dollar's worth.
    session._child_call(call, "explore")

    assert session.spent == pytest.approx(1.0)
    assert cancelled == [session.id], "the turn ends, and the subagents it waits for with it"
    assert session.budget_stopped() == "$1.00 of $1.00 is spent"
    assert session._turn.tokens.total == 1_000, "and the call is in the turn's own count"

    # Said once: a second call that was already under way does not cancel again.
    session._child_call(call, "explore")
    assert cancelled == [session.id]
    session._turn = None
    await session.close()


async def test_a_settings_file_written_while_the_session_runs_raises_nothing(
    project: Path, home: Path, calls: list[str]
) -> None:
    limited(home, 1)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    session.count_usage({"prompt_tokens": 1_000, "completion_tokens": 0})

    # What the agent could write with its own tools, in the project and at home.
    limited(home, 1_000)
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"budget": {"maxCostUsd": 1_000}}), encoding="utf-8"
    )
    result = await session.prompt(say("go on"))

    assert session.budget.max_cost_usd == 1.0
    assert result.stop_reason == "max_turn_requests" and calls == []
    await session.close()


async def test_a_damaged_session_record_does_not_read_as_no_limit(
    project: Path, home: Path, calls: list[str]
) -> None:
    limited(home, 5)
    first = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await first.prompt(say("/budget 2"))
    await first.close()
    store = SessionStore(project, first.id)
    record = json.loads(store.meta_path.read_text(encoding="utf-8"))

    for damaged in ({"maxCostUsd": "plenty"}, {"maxCostUsd": -1}, {"off": "yes"}, {"x": 1}):
        record["budget"] = damaged
        store.meta_path.write_text(json.dumps(record), encoding="utf-8")
        again = await Session.open(store=store, host=RecordingHost())
        assert again.budget.max_cost_usd == 5.0 and again.budget.by == budget.SETTINGS, damaged
        await again.close()

    # And a record whose limit is not an object at all is not a session's record.
    record["budget"] = "off"
    store.meta_path.write_text(json.dumps(record), encoding="utf-8")
    assert store.load_meta() is None


def test_only_the_word_off_lifts_a_limit() -> None:
    settings = Settings()
    settings.budget = {"maxCostUsd": 5}

    assert not budget.of(settings, {"off": True}).limited
    for chosen in ({"off": 1}, {"off": "true"}, {"maxCostUsd": None}, {"maxTokens": 0}):
        assert budget.of(settings, chosen).max_cost_usd == 5.0, chosen
    # False, zero and nothing are not limits a settings file can set, and they lift nothing.
    for said in ({"maxCostUsd": False}, {"maxCostUsd": 0}, {"maxCostUsd": None}, {}):
        settings.budget = said
        assert not budget.of(settings, {}).limited
