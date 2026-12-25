# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A before-tool hook can hold a call for a person, and the run pauses on it.

``BeforeToolCallEvent.interrupt`` is how a hook asks. The contract these tests
pin down:

* the held call does not run, and neither do the calls after it in the turn;
* the run yields an ``InterruptEvent`` and ``run_sync`` reports ``interrupted``;
* ``resume("approve")`` performs the call and folds its real result; any other
  response declines it, it is not performed, and the model reads why;
* the decision is the runtime's, so it holds in a later process and with the
  hook that asked no longer configured;
* a hook that cancels outright outranks the hold, before and after approval.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from locus.agent import Agent
from locus.control.holds import allow_pause
from locus.core import errors
from locus.core.events import (
    InterruptEvent,
    LocusEvent,
    TerminateEvent,
    ToolCompleteEvent,
    ToolStartEvent,
)
from locus.core.messages import Message, ToolCall
from locus.hooks.builtin.steering import SteeringHook
from locus.hooks.provider import BeforeToolCallEvent, HookPriority, HookProvider
from locus.memory.backends.memory import MemoryCheckpointer
from locus.models.base import ModelResponse
from locus.testing import ScriptedModel, text, tool_call
from locus.tools.decorator import tool


CALLS: list[tuple[str, str]] = []


@tool
def lookup(table: str) -> str:
    """Read a table's row count."""
    CALLS.append(("lookup", table))
    return f"{table}: 3 rows"


@tool
def drop_table(table: str) -> str:
    """Drop a table."""
    CALLS.append(("drop_table", table))
    return f"dropped {table}"


@tool
def notify(channel: str) -> str:
    """Post a note to a channel."""
    CALLS.append(("notify", channel))
    return f"posted to {channel}"


@allow_pause
@tool
def needs_more(table: str) -> str:
    """A tool that pauses the turn itself, as a gated tool or ``ask_user`` does."""
    CALLS.append(("needs_more", table))
    return json.dumps({"__interrupt__": True, "question": "Which schema?", "metadata": {}})


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    CALLS.clear()


class _Hook(HookProvider):
    """The two properties every provider owes, so the hooks below are only their rule."""

    @property
    def name(self) -> str:
        return type(self).__name__

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT


class HoldTools(_Hook):
    """Holds every call to the named tools for a person; nothing else."""

    def __init__(self, *names: str) -> None:
        self._names = set(names)
        self.seen: list[tuple[str, bool]] = []

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        self.seen.append((event.tool_name, event.approved))
        if event.tool_name in self._names and not event.approved:
            event.interrupt = f"Run {event.tool_name}?"


class Veto(_Hook):
    """Refuses every call to the named tools outright."""

    def __init__(self, *names: str) -> None:
        self._names = set(names)

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if event.tool_name in self._names:
            event.cancel = "Blocked by policy"


def _turn(*calls: tuple[str, dict[str, Any]]) -> ModelResponse:
    """One assistant turn that makes several tool calls."""
    return ModelResponse(
        message=Message.assistant(
            content="",
            tool_calls=[
                ToolCall(id=f"call-{index}", name=name, arguments=arguments)
                for index, (name, arguments) in enumerate(calls, start=1)
            ],
        ),
        usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        stop_reason="tool_use",
    )


async def _collect(stream: Any) -> list[LocusEvent]:
    return [event async for event in stream]


def _names(events: list[LocusEvent]) -> list[str]:
    return [type(event).__name__ for event in events]


def _tool_messages(model: ScriptedModel) -> list[str]:
    """What the model last read as tool results, in order."""
    return [
        (m.content or "")
        for m in model.received_messages[-1]
        if getattr(m.role, "value", m.role) == "tool"
    ]


# ---------------------------------------------------------------------------
# The event
# ---------------------------------------------------------------------------


class TestTheEvent:
    def test_a_call_nobody_held_has_no_payload(self) -> None:
        event = BeforeToolCallEvent("lookup", "c1", {"table": "users"})
        assert event.interrupt is None
        assert event.approved is False
        assert event.hold_question() == ""
        assert event.hold_payload() is None
        assert event.cancel is False

    def test_a_question_holds_the_call_and_refuses_it_where_nothing_can_pause(self) -> None:
        event = BeforeToolCallEvent("drop_table", "c1", {"table": "users"})
        event.interrupt = "Drop users?"
        assert event.hold_payload() == {
            "__interrupt__": True,
            "question": "Drop users?",
            "options": ["approve", "deny"],
            "metadata": {
                "held_by": "hook",
                "tool": "drop_table",
                "arguments": {"table": "users"},
            },
        }
        # Code mode and hand-written dispatchers read only ``cancel``.
        assert event.cancel == "REQUIRES APPROVAL: Drop users?"

    def test_a_dict_carries_metadata_and_a_missing_question_gets_a_default(self) -> None:
        event = BeforeToolCallEvent("drop_table", "c1", {})
        event.interrupt = {"metadata": {"reason": "destructive", "held_by": "someone else"}}
        payload = event.hold_payload()
        assert payload is not None
        assert payload["question"] == "Approve the call to drop_table?"
        assert payload["metadata"]["reason"] == "destructive"
        # The runtime's own keys are not the hook's to set.
        assert payload["metadata"]["held_by"] == "hook"

    def test_a_cancel_from_any_hook_outranks_the_hold(self) -> None:
        before = BeforeToolCallEvent("drop_table", "c1", {})
        before.cancel = "Blocked by policy"
        before.interrupt = "Drop it?"
        assert before.cancel == "Blocked by policy"
        assert before.hold_payload() is None

        after = BeforeToolCallEvent("drop_table", "c1", {})
        after.interrupt = "Drop it?"
        after.cancel = "Blocked by policy"
        assert after.hold_payload() is None

    def test_an_approved_call_is_not_held_but_a_hook_that_insists_still_refuses_it(self) -> None:
        event = BeforeToolCallEvent("drop_table", "c1", {}, approved=True)
        event.interrupt = "Drop it?"
        assert event.hold_payload() is None
        assert event.cancel == "REQUIRES APPROVAL: Drop it?"

    def test_approved_is_read_only(self) -> None:
        event = BeforeToolCallEvent("drop_table", "c1", {})
        with pytest.raises(AttributeError, match="read-only"):
            event.approved = True

    def test_clearing_the_hold_leaves_other_fields_alone(self) -> None:
        event = BeforeToolCallEvent("drop_table", "c1", {})
        event.interrupt = None
        assert event.cancel is False
        assert event.hold_payload() is None


# ---------------------------------------------------------------------------
# The pause
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_held_call_pauses_the_run_and_does_not_execute() -> None:
    model = ScriptedModel([tool_call("drop_table", table="users", call_id="call-1"), text("Done.")])
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table")])

    events = await _collect(agent.run("drop the users table"))

    assert _names(events) == ["ThinkEvent", "ToolStartEvent", "InterruptEvent"]
    pause = events[-1]
    assert isinstance(pause, InterruptEvent)
    assert pause.question == "Run drop_table?"
    assert pause.options == ["approve", "deny"]
    assert pause.interrupt_id == "call-1"
    assert pause.metadata == {
        "held_by": "hook",
        "tool": "drop_table",
        "arguments": {"table": "users"},
    }
    assert CALLS == []
    assert agent.pending_interrupts() == [None]
    assert model.call_count == 1


def test_run_sync_reports_a_paused_run_as_interrupted_with_the_question() -> None:
    model = ScriptedModel([tool_call("drop_table", table="users"), text("Done.")])
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table")])

    result = agent.run_sync("drop the users table")

    assert result.stop_reason == "interrupted"
    assert result.success is False
    assert result.message == "Run drop_table?"
    assert CALLS == []


def test_a_run_that_finishes_is_still_complete() -> None:
    model = ScriptedModel([tool_call("lookup", table="users"), text("Three rows.")])
    agent = Agent(model=model, tools=[lookup], hooks=[HoldTools("drop_table")])

    result = agent.run_sync("how many users?")

    assert (result.stop_reason, result.success, result.message) == ("complete", True, "Three rows.")


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["approve", "Approved", " YES ", "y"])
async def test_an_approval_performs_the_held_call_and_folds_its_result(answer: str) -> None:
    model = ScriptedModel([tool_call("drop_table", table="users", call_id="call-1"), text("Done.")])
    hook = HoldTools("drop_table")
    agent = Agent(model=model, tools=[drop_table], hooks=[hook])
    await _collect(agent.run("drop the users table"))

    events = await _collect(agent.resume(answer))

    assert _names(events) == ["ToolStartEvent", "ToolCompleteEvent", "ThinkEvent", "TerminateEvent"]
    start, complete, _, end = events
    assert isinstance(start, ToolStartEvent)
    assert (start.tool_call_id, start.arguments) == ("call-1", {"table": "users"})
    assert isinstance(complete, ToolCompleteEvent)
    assert complete.result == "dropped users"
    assert isinstance(end, TerminateEvent)
    assert (end.reason, end.final_message) == ("complete", "Done.")
    assert CALLS == [("drop_table", "users")]
    assert _tool_messages(model) == ["dropped users"]
    # The hook saw the call twice: held, then approved.
    assert hook.seen == [("drop_table", False), ("drop_table", True)]
    assert agent.pending_interrupts() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["deny", "no, keep that table", "", "approve it later"])
async def test_any_other_answer_declines_and_the_call_is_never_performed(answer: str) -> None:
    model = ScriptedModel([tool_call("drop_table", table="users", call_id="call-1"), text("Kept.")])
    hook = HoldTools("drop_table")
    agent = Agent(model=model, tools=[drop_table], hooks=[hook])
    await _collect(agent.run("drop the users table"))

    events = await _collect(agent.resume(answer))

    assert _names(events) == ["ToolCompleteEvent", "ThinkEvent", "TerminateEvent"]
    refusal = (
        "NOT APPROVED: drop_table was not performed. The reviewer's response: "
        f"{answer.strip() or 'no reason given'}"
    )
    assert isinstance(events[0], ToolCompleteEvent)
    assert events[0].result == refusal
    assert events[0].tool_call_id == "call-1"
    assert CALLS == []
    assert _tool_messages(model) == [refusal]
    # A declined call is not offered to the hooks again.
    assert hook.seen == [("drop_table", False)]


@pytest.mark.asyncio
async def test_perform_dangling_does_not_turn_a_refusal_into_an_approval() -> None:
    model = ScriptedModel([tool_call("drop_table", table="users"), text("Kept.")])
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table")])
    await _collect(agent.run("drop the users table"))

    await _collect(agent.resume("deny", perform_dangling=True))

    assert CALLS == []


# ---------------------------------------------------------------------------
# The rest of the turn
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_calls_after_the_held_one_wait_and_then_run_in_order_once() -> None:
    model = ScriptedModel(
        [
            _turn(
                ("lookup", {"table": "users"}),
                ("drop_table", {"table": "users"}),
                ("notify", {"channel": "ops"}),
            ),
            text("Done."),
        ]
    )
    agent = Agent(model=model, tools=[lookup, drop_table, notify], hooks=[HoldTools("drop_table")])

    first = await _collect(agent.run("count, drop, tell ops"))

    # The call before the hold ran; the held one and the one after it did not.
    assert CALLS == [("lookup", "users")]
    assert [e.tool_name for e in first if isinstance(e, ToolStartEvent)] == ["lookup", "drop_table"]
    assert isinstance(first[-1], InterruptEvent)
    assert first[-1].interrupt_id == "call-2"

    resumed = await _collect(agent.resume("approve"))

    assert CALLS == [("lookup", "users"), ("drop_table", "users"), ("notify", "ops")]
    assert [e.tool_name for e in resumed if isinstance(e, ToolCompleteEvent)] == [
        "drop_table",
        "notify",
    ]
    assert _tool_messages(model) == ["users: 3 rows", "dropped users", "posted to ops"]


@pytest.mark.asyncio
async def test_a_second_held_call_in_the_turn_pauses_the_thread_again() -> None:
    model = ScriptedModel(
        [
            _turn(("drop_table", {"table": "a"}), ("drop_table", {"table": "b"})),
            text("Both gone."),
        ]
    )
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table")])

    first = await _collect(agent.run("drop a and b"))
    assert isinstance(first[-1], InterruptEvent)
    assert first[-1].interrupt_id == "call-1"

    second = await _collect(agent.resume("approve"))
    assert CALLS == [("drop_table", "a")]
    assert isinstance(second[-1], InterruptEvent)
    assert second[-1].interrupt_id == "call-2"
    assert second[-1].metadata["arguments"] == {"table": "b"}
    assert model.call_count == 1

    third = await _collect(agent.resume("deny"))
    assert CALLS == [("drop_table", "a")]
    assert isinstance(third[-1], TerminateEvent)
    assert _tool_messages(model)[0] == "dropped a"
    assert _tool_messages(model)[1].startswith("NOT APPROVED: drop_table was not performed.")


@pytest.mark.asyncio
async def test_a_call_held_after_a_resume_pauses_the_same_way() -> None:
    model = ScriptedModel(
        [
            tool_call("drop_table", table="a", call_id="call-1"),
            tool_call("drop_table", table="b", call_id="call-2"),
            text("Both gone."),
        ]
    )
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table")])
    await _collect(agent.run("drop a, then b"))

    second = await _collect(agent.resume("approve"))

    # The resumed segment asked the model again, and its next call was held.
    assert CALLS == [("drop_table", "a")]
    assert _names(second)[-3:] == ["ThinkEvent", "ToolStartEvent", "InterruptEvent"]
    assert isinstance(second[-1], InterruptEvent)
    assert second[-1].interrupt_id == "call-2"
    assert second[-1].options == ["approve", "deny"]

    third = await _collect(agent.resume("approve"))
    assert CALLS == [("drop_table", "a"), ("drop_table", "b")]
    assert isinstance(third[-1], TerminateEvent)
    assert third[-1].final_message == "Both gone."


# ---------------------------------------------------------------------------
# Vetoes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_hook_that_cancels_outranks_the_hold_and_nobody_is_asked() -> None:
    model = ScriptedModel([tool_call("drop_table", table="users"), text("Could not.")])
    agent = Agent(
        model=model,
        tools=[drop_table],
        hooks=[HoldTools("drop_table"), Veto("drop_table")],
    )

    events = await _collect(agent.run("drop the users table"))

    assert not any(isinstance(e, InterruptEvent) for e in events)
    assert isinstance(events[-1], TerminateEvent)
    assert CALLS == []
    assert _tool_messages(model) == ["Blocked by policy"]


@pytest.mark.asyncio
async def test_a_veto_still_refuses_a_call_a_person_approved() -> None:
    class VetoApproved(_Hook):
        async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
            if event.approved:
                event.cancel = "Change freeze in effect"

    model = ScriptedModel([tool_call("drop_table", table="users"), text("Could not.")])
    agent = Agent(model=model, tools=[drop_table], hooks=[HoldTools("drop_table"), VetoApproved()])
    await _collect(agent.run("drop the users table"))

    await _collect(agent.resume("approve"))

    assert CALLS == []
    assert _tool_messages(model) == ["Change freeze in effect"]


# ---------------------------------------------------------------------------
# A later process
# ---------------------------------------------------------------------------


def _agent(
    checkpointer: MemoryCheckpointer, model: ScriptedModel, *hooks: Any, tools: Any
) -> Agent:
    return Agent(model=model, tools=tools, hooks=list(hooks), checkpointer=checkpointer)


@pytest.mark.asyncio
async def test_an_approval_in_a_later_process_performs_the_call() -> None:
    checkpointer = MemoryCheckpointer()
    first = _agent(
        checkpointer,
        ScriptedModel([tool_call("drop_table", table="users", call_id="call-1")]),
        HoldTools("drop_table"),
        tools=[drop_table],
    )
    await _collect(first.run("drop the users table", thread_id="t1"))
    assert CALLS == []

    later_model = ScriptedModel([text("Done.")])
    later = _agent(checkpointer, later_model, HoldTools("drop_table"), tools=[drop_table])
    events = await _collect(later.resume("approve", thread_id="t1"))

    assert CALLS == [("drop_table", "users")]
    assert isinstance(events[-1], TerminateEvent)
    assert _tool_messages(later_model) == ["dropped users"]


@pytest.mark.asyncio
async def test_a_refusal_holds_in_a_later_process_that_has_no_such_hook() -> None:
    checkpointer = MemoryCheckpointer()
    first = _agent(
        checkpointer,
        ScriptedModel([tool_call("drop_table", table="users", call_id="call-1")]),
        HoldTools("drop_table"),
        tools=[drop_table],
    )
    await _collect(first.run("drop the users table", thread_id="t1"))

    # The process that resumes was built without the hook. The refusal is the
    # runtime's, so the call still does not run.
    later_model = ScriptedModel([text("Kept.")])
    later = _agent(checkpointer, later_model, tools=[drop_table])
    await _collect(later.resume("deny", thread_id="t1"))

    assert CALLS == []
    assert _tool_messages(later_model)[0].startswith("NOT APPROVED: drop_table was not performed.")


@pytest.mark.asyncio
async def test_an_approved_call_whose_tool_is_gone_says_so_instead_of_inventing_a_result() -> None:
    checkpointer = MemoryCheckpointer()
    first = _agent(
        checkpointer,
        ScriptedModel([tool_call("drop_table", table="users", call_id="call-1")]),
        HoldTools("drop_table"),
        tools=[drop_table],
    )
    await _collect(first.run("drop the users table", thread_id="t1"))

    later_model = ScriptedModel([text("Could not.")])
    later = _agent(checkpointer, later_model, tools=[lookup])
    await _collect(later.resume("approve", thread_id="t1"))

    assert CALLS == []
    last_tool_message = next(
        m
        for m in reversed(later_model.received_messages[-1])
        if getattr(m.role, "value", m.role) == "tool"
    )
    assert "was approved but is not registered" in str(last_tool_message)


# ---------------------------------------------------------------------------
# A tool that pauses behind the hook
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_tool_that_pauses_itself_after_approval_leaves_the_thread_paused() -> None:
    model = ScriptedModel([tool_call("needs_more", table="users", call_id="call-1"), text("Done.")])
    agent = Agent(model=model, tools=[needs_more], hooks=[HoldTools("needs_more")])
    await _collect(agent.run("clean up users"))

    with pytest.raises(errors.ApprovalPendingError) as caught:
        await _collect(agent.resume("approve"))

    assert caught.value.interrupt_id == "call-1"
    assert caught.value.question == "Which schema?"
    # The tool ran once and asked; the thread is still paused on the call.
    assert CALLS == [("needs_more", "users")]
    assert agent.pending_interrupts() == [None]


# ---------------------------------------------------------------------------
# SteeringHook, end to end
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_steering_interrupt_tools_pause_and_an_approval_runs_the_tool() -> None:
    judge = ScriptedModel(["PROCEED"], repeat_last=True)
    model = ScriptedModel(
        [
            _turn(("lookup", {"table": "users"}), ("drop_table", {"table": "users"})),
            text("Done."),
        ]
    )
    steering = SteeringHook(model=judge, interrupt_tools={"drop_table"})
    agent = Agent(model=model, tools=[lookup, drop_table], hooks=[steering])

    first = await _collect(agent.run("count the users, then drop the table"))

    pause = first[-1]
    assert isinstance(pause, InterruptEvent)
    assert pause.question == "Approve the call to drop_table? drop_table needs human approval"
    assert pause.metadata["source"] == "SteeringHook"
    assert CALLS == [("lookup", "users")]
    # The judge weighed the ordinary call and was not asked about the listed one.
    assert judge.call_count == 1

    await _collect(agent.resume("approve"))

    assert CALLS == [("lookup", "users"), ("drop_table", "users")]
    # The approved call is not sent back to the judge.
    assert judge.call_count == 1


@pytest.mark.asyncio
async def test_steering_judge_interrupt_pauses_and_a_refusal_reaches_the_model() -> None:
    judge = ScriptedModel(["INTERRUPT: destructive"], repeat_last=True)
    model = ScriptedModel([tool_call("drop_table", table="users"), text("Left it alone.")])
    agent = Agent(model=model, tools=[drop_table], hooks=[SteeringHook(model=judge)])

    first = await _collect(agent.run("drop the users table"))
    assert isinstance(first[-1], InterruptEvent)
    assert first[-1].metadata["reason"] == "DESTRUCTIVE"

    events = await _collect(agent.resume("not during business hours"))

    assert CALLS == []
    assert isinstance(events[-1], TerminateEvent)
    assert events[-1].final_message == "Left it alone."
    assert "not during business hours" in _tool_messages(model)[0]


@pytest.mark.asyncio
async def test_steering_on_interrupt_cancel_keeps_the_run_going_without_a_pause() -> None:
    judge = ScriptedModel(["PROCEED"], repeat_last=True)
    model = ScriptedModel([tool_call("drop_table", table="users"), text("Needs sign-off.")])
    steering = SteeringHook(model=judge, interrupt_tools={"drop_table"}, on_interrupt="cancel")
    agent = Agent(model=model, tools=[drop_table], hooks=[steering])

    events = await _collect(agent.run("drop the users table"))

    assert not any(isinstance(e, InterruptEvent) for e in events)
    assert isinstance(events[-1], TerminateEvent)
    assert CALLS == []
    assert _tool_messages(model) == ["REQUIRES APPROVAL: drop_table needs human approval"]
