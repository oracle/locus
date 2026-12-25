# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: ``SteeringHook.interrupt_tools`` holds with the judge switched off.

``interrupt_tools`` is the structural half of the hook: a named tool always
waits for a person. ``evaluate_tools`` switches the judge model's review of
tool calls on or off. Switching the judge off must leave the named tools
held.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.hooks.builtin.steering import SteeringAction, SteeringHook
from locus.hooks.provider import BeforeToolCallEvent


class _NoJudge:
    """A judge model that must not be asked."""

    def __init__(self) -> None:
        self.asked = 0

    async def complete(self, **kwargs: Any) -> Any:
        self.asked += 1
        raise AssertionError("the judge was asked with evaluate_tools off")


def _call(tool_name: str, *, approved: bool = False) -> BeforeToolCallEvent:
    return BeforeToolCallEvent(
        tool_name=tool_name, tool_call_id="call-1", arguments={"target": "prod"}, approved=approved
    )


def _hook(**options: Any) -> tuple[SteeringHook, _NoJudge]:
    judge = _NoJudge()
    hook = SteeringHook(model=judge, evaluate_tools=False, interrupt_tools={"deploy"}, **options)
    return hook, judge


async def test_a_listed_tool_is_held_with_the_judge_off() -> None:
    hook, judge = _hook()
    event = _call("deploy")

    await hook.on_before_tool_call(event)

    assert event.interrupt is not None, "a tool in interrupt_tools must wait for a person"
    assert "deploy" in event.interrupt["question"]
    assert [d.action for d in hook.decisions] == [SteeringAction.INTERRUPT]
    assert judge.asked == 0


async def test_a_listed_tool_is_refused_when_nobody_is_watching() -> None:
    hook, judge = _hook(on_interrupt="cancel")
    event = _call("deploy")

    await hook.on_before_tool_call(event)

    assert str(event.cancel).startswith("REQUIRES APPROVAL")
    assert judge.asked == 0


async def test_a_call_a_person_approved_is_not_held_again() -> None:
    hook, judge = _hook()
    event = _call("deploy", approved=True)

    await hook.on_before_tool_call(event)

    assert event.interrupt is None
    assert not event.cancel
    assert [d.action for d in hook.decisions] == [SteeringAction.PROCEED]
    assert judge.asked == 0


@pytest.mark.parametrize("approved", [False, True])
async def test_any_other_tool_runs_unjudged_with_the_judge_off(approved: bool) -> None:
    hook, judge = _hook()
    event = _call("search", approved=approved)

    await hook.on_before_tool_call(event)

    assert event.interrupt is None
    assert not event.cancel
    assert hook.decisions == []
    assert judge.asked == 0
