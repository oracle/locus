# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A turn nobody typed runs no command the engine answers itself.

A scheduled prompt is sent as if the person had typed it. The commands the
engine handles without the model (moving into a worktree, compacting, running
a workflow, the settings) are the person's own: a schedule that names one is
ended and says so. The list is the engine's, so a new command is covered the
day it is added.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import commands
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.wake import BY_AGENT


class Clock:
    """The time a session's schedules go by, moved by the test."""

    def __init__(self) -> None:
        self.now = datetime(2026, 6, 3, 10, 0).timestamp()

    def __call__(self) -> float:
        return self.now

    def pass_(self, seconds: float) -> None:
        self.now += seconds


class WakingHost(RecordingHost):
    """A host that can be asked to start a turn, as the terminal client can."""

    can_wake = True
    interactive = True

    def __init__(self) -> None:
        super().__init__()
        self.wakes: list[tuple[str, str, bool]] = []

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        self.wakes.append((wake_id, title, withdrawn))


async def waking(project: Path) -> tuple[Session, WakingHost, Clock]:
    host = WakingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    clock = Clock()
    session.waker._now = clock
    return session, host, clock


@pytest.fixture
def answered(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The prompts that reached the model, which answers each with one line."""
    seen: list[str] = []

    def script(self: Any, *a: Any, **k: Any) -> Any:
        seen.append("a model call")
        return text("Done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


@pytest.mark.parametrize("name", sorted(commands.ENGINE_HANDLED))
async def test_a_scheduled_prompt_runs_no_command_the_engine_answers(
    project: Path, answered: list[str], name: str
) -> None:
    session, host, clock = await waking(project)
    session.waker.add(f"/{name} exit remove", by=BY_AGENT, every=60)
    clock.pass_(60)
    await session.waker.tick()

    result = await session.wake("w1.1")

    assert result.stop_reason == "end_turn" and result.text == ""
    assert host.notices[-1] == (
        "warning",
        "Scheduled prompt w1 (every 1m) was not run",
        f"Its prompt is /{name}, which only you can run. The schedule was ended.",
    )
    assert session.waker.entries == {} and session.meta.turns == 0
    assert answered == [] and session.cwd == project
    await session.close()


@pytest.mark.parametrize("name", sorted(commands.ENGINE_HANDLED))
async def test_a_loop_is_not_started_on_a_command_the_engine_answers(
    project: Path, answered: list[str], name: str
) -> None:
    session, host, _ = await waking(project)

    await session.prompt(say(f"/loop 5m /{name} exit remove"))

    assert host.notices[-1] == (
        "warning",
        "Not a prompt to loop",
        f"/{name} is run by you, once.",
    )
    assert answered == [] and session.waker.entries == {}
    await session.close()


async def test_a_prompt_command_can_still_be_scheduled(project: Path, answered: list[str]) -> None:
    session, _, clock = await waking(project)
    session.waker.add("/review", by=BY_AGENT, every=60)
    clock.pass_(60)
    await session.waker.tick()

    result = await session.wake("w1.1")

    assert result.text == "Done." and answered == ["a model call"]
    assert list(session.waker.entries) == ["w1"]
    await session.close()


async def test_a_command_refused_in_a_scheduled_turn_is_on_the_audit_trail(
    project: Path, answered: list[str]
) -> None:
    session, _, clock = await waking(project)
    session.waker.add("/worktree enter side", by=BY_AGENT, every=60)
    clock.pass_(60)
    await session.waker.tick()

    await session.wake("w1.1")

    (record,) = session.audit()["records"]
    payload = record["payload"]
    assert payload["action"] == "/worktree" and payload["outcome"] == "deny"
    assert payload["asset"] == "/worktree enter side"
    assert payload["context"]["decided_by"] == "guard"
    await session.close()
