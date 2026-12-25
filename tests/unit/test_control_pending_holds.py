# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A held call is written into the thread's checkpoint, and read back after a restart.

Before this, a paused thread's checkpoint said only that a tool call had no
result; which approval it waited on, and in which store, was known to the
process that paused and to nobody else. These tests pin the restart story end
to end: a fresh process with the same checkpointer and the same store finds the
hold, re-checks it against the store, performs the approved call once, and the
checkpoint stops carrying the hold.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from locus.agent import Agent
from locus.control import (
    Action,
    ControlPolicy,
    FileApprovals,
    InMemoryApprovals,
    PendingHold,
    gate_tool,
    holds_of,
    pending_holds,
)
from locus.control.holds import HOLDS_KEY, allow_pause, hold_from_interrupt, with_hold, without_hold
from locus.core.errors import ApprovalPendingError
from locus.core.events import InterruptEvent, TerminateEvent
from locus.core.state import AgentState
from locus.memory.backends.file import FileCheckpointer
from locus.testing import ScriptedModel, text, tool_call
from locus.tools.decorator import Tool, tool


if TYPE_CHECKING:
    from pathlib import Path


def _refund_tool(calls: list[dict[str, Any]]) -> Tool:
    @tool
    def issue_refund(order_id: str, amount_usd: float) -> str:
        """Refund an order."""
        calls.append({"order_id": order_id, "amount_usd": amount_usd})
        return f"refunded {amount_usd} on {order_id}"

    return issue_refund


def _gated(calls: list[dict[str, Any]], store: Any) -> Tool:
    return gate_tool(
        _refund_tool(calls),
        policy=ControlPolicy(
            require_verification_score=0.0, require_human_for=frozenset({"production"})
        ),
        action=lambda name, kwargs: Action(
            name=name, asset=str(kwargs["order_id"]), environment="production"
        ),
        approval=store,
        on_refusal="interrupt",
        principal="svc-billing",
    )


def _agent(model: ScriptedModel, gated: Tool, checkpointer: Any = None) -> Agent:
    return Agent(
        model=model,
        tools=[gated],
        checkpointer=checkpointer,
        max_iterations=10,
        reflexion=False,
        grounding=False,
    )


@pytest.mark.asyncio
async def test_the_hold_is_in_the_checkpoint_and_a_fresh_process_resumes_from_it(
    tmp_path: Path,
) -> None:
    calls: list[dict[str, Any]] = []
    approvals = tmp_path / "approvals.json"
    checkpointer = FileCheckpointer(tmp_path / "checkpoints")
    first = _agent(
        ScriptedModel([tool_call("issue_refund", order_id="o1", amount_usd=4_000_000.0)]),
        _gated(calls, FileApprovals(approvals)),
        checkpointer,
    )

    events = [event async for event in first.run("refund o1", thread_id="t1")]
    interrupt = next(e for e in events if isinstance(e, InterruptEvent))

    # The process that paused is gone. Another one opens the checkpointer.
    [hold] = await pending_holds(FileCheckpointer(tmp_path / "checkpoints"), "t1")
    assert hold.approval_id == interrupt.metadata["approval_id"]
    assert hold.tool_call_id == interrupt.interrupt_id
    assert (hold.tool, hold.action, hold.asset, hold.principal) == (
        "issue_refund",
        "issue_refund",
        "o1",
        "svc-billing",
    )
    assert hold.arguments == {"order_id": "o1", "amount_usd": 4_000_000.0}
    assert hold.reason
    assert hold.store == f"file://{approvals}", "the hold names the store it is in"
    assert hold.held_at

    # It re-checks the hold against the store the hold names, then decides.
    from locus.control import approval_store

    store = approval_store(hold.store)
    assert hold.state(store) == "pending"
    store.decide(hold.approval_id, "approved", by="alice@example.com", reason="retention")
    assert hold.state(store) == "approved"

    second = _agent(
        ScriptedModel([text("refund issued")]),
        _gated(calls, FileApprovals(approvals)),
        FileCheckpointer(tmp_path / "checkpoints"),
    )
    resumed = [
        event async for event in second.resume("approved", thread_id="t1", perform_dangling=True)
    ]

    assert calls == [{"order_id": "o1", "amount_usd": 4_000_000.0}]
    assert next(e for e in resumed if isinstance(e, TerminateEvent)).final_message == (
        "refund issued"
    )
    assert await pending_holds(checkpointer, "t1") == [], "the answered call is no longer a hold"
    assert store.state(hold.approval_id) == "consumed"


@pytest.mark.asyncio
async def test_a_hold_stays_while_the_approval_is_still_pending(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    approvals = tmp_path / "approvals.json"
    checkpointer = FileCheckpointer(tmp_path / "checkpoints")
    agent = _agent(
        ScriptedModel([tool_call("issue_refund", order_id="o1", amount_usd=9.0)]),
        _gated(calls, FileApprovals(approvals)),
        checkpointer,
    )
    [_ async for _ in agent.run("refund o1", thread_id="t1")]

    fresh = _agent(
        ScriptedModel([text("never reached")]),
        _gated(calls, FileApprovals(approvals)),
        FileCheckpointer(tmp_path / "checkpoints"),
    )
    with pytest.raises(ApprovalPendingError) as pending:
        [_ async for _ in fresh.resume("go", thread_id="t1", perform_dangling=True)]

    [hold] = await pending_holds(checkpointer, "t1")
    assert pending.value.metadata["approval_id"] == hold.approval_id
    assert calls == []


@pytest.mark.asyncio
async def test_a_text_answer_also_clears_the_hold(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    checkpointer = FileCheckpointer(tmp_path / "checkpoints")
    store = FileApprovals(tmp_path / "approvals.json")
    agent = _agent(
        ScriptedModel(
            [tool_call("issue_refund", order_id="o1", amount_usd=9.0), text("left it alone")]
        ),
        _gated(calls, store),
        checkpointer,
    )
    [_ async for _ in agent.run("refund o1", thread_id="t1")]
    assert len(await pending_holds(checkpointer, "t1")) == 1

    [_ async for _ in agent.resume("do not refund", thread_id="t1")]

    assert await pending_holds(checkpointer, "t1") == []
    assert calls == []
    assert store.pending(), "the store's record is the approver's to close; the thread moved on"


@pytest.mark.asyncio
async def test_an_in_memory_pause_carries_the_hold_too() -> None:
    calls: list[dict[str, Any]] = []
    store = InMemoryApprovals()
    agent = _agent(
        ScriptedModel([tool_call("issue_refund", order_id="o1", amount_usd=9.0), text("done")]),
        _gated(calls, store),
    )
    events = [event async for event in agent.run("refund o1")]
    approval_id = next(e for e in events if isinstance(e, InterruptEvent)).metadata["approval_id"]

    [parked] = agent._interrupts.values()  # noqa: SLF001 - the parked state is the point
    [hold] = holds_of(parked.state)
    assert (hold.approval_id, hold.store) == (approval_id, "memory://")

    store.decide(approval_id, "approved", by="alice")
    [_ async for _ in agent.resume("approved", perform_dangling=True)]
    assert calls == [{"order_id": "o1", "amount_usd": 9.0}]


def test_a_checkpoint_written_before_holds_existed_has_none() -> None:
    state = AgentState(metadata={"tenant": "acme"})
    assert holds_of(state) == []
    assert without_hold(state, "call-1") is state
    assert holds_of(AgentState(metadata={HOLDS_KEY: "not a dict"})) == []


def test_holds_come_and_go_by_tool_call() -> None:
    first = PendingHold(
        tool_call_id="call-1",
        approval_id="appr-1",
        tool="t",
        action="t",
        asset="a",
        principal="p",
        reason="r",
        held_at="2026-01-01T00:00:00+00:00",
    )
    second = PendingHold(
        tool_call_id="call-2",
        approval_id="appr-2",
        tool="t",
        action="t",
        asset="b",
        principal="p",
        reason="r",
        held_at="2026-01-02T00:00:00+00:00",
    )
    state = with_hold(with_hold(AgentState(metadata={"tenant": "acme"}), second), first)

    assert holds_of(state) == [first, second], "oldest first"
    assert state.metadata["tenant"] == "acme"
    one_left = without_hold(state, "call-1")
    assert holds_of(one_left) == [second]
    none_left = without_hold(one_left, "call-2")
    assert HOLDS_KEY not in none_left.metadata
    assert none_left.metadata == {"tenant": "acme"}

    # A newer runtime's hold with a field this one does not know still loads.
    stored = {**first.to_dict(), "later_field": 1}
    assert PendingHold.from_dict(stored) == first


def test_only_an_approval_interrupt_is_a_hold() -> None:
    question = {"__interrupt__": True, "question": "Which region?", "metadata": {}}
    assert hold_from_interrupt("call-1", "ask_user", question) is None
    assert hold_from_interrupt("call-1", "ask_user", {"__interrupt__": True}) is None

    approval = {
        "__interrupt__": True,
        "question": "Approve?",
        "metadata": {"approval_id": "appr-1", "action": "refund", "asset": "o1"},
    }
    hold = hold_from_interrupt("call-1", "issue_refund", approval)
    assert hold is not None
    assert (hold.tool, hold.action, hold.asset, hold.principal, hold.store) == (
        "issue_refund",
        "refund",
        "o1",
        "",
        None,
    )


# --- a turn of several calls, one of them held ------------------------------------------------


def _turn(*calls: tuple[str, str, dict[str, Any]]) -> Any:
    """One model turn that makes several calls: ``(id, tool, arguments)`` each."""
    from locus.core.messages import Message, ToolCall
    from locus.models.base import ModelResponse

    return ModelResponse(
        message=Message.assistant(
            content="", tool_calls=[ToolCall(id=i, name=n, arguments=a) for i, n, a in calls]
        ),
        usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        stop_reason="tool_calls",
    )


def _team(model: ScriptedModel, ran: list[str], tmp_path: Path, *, together: bool = True) -> Agent:
    """An agent with two plain tools and two gated ones, over one checkpoint and one store."""

    @tool
    def lookup_account(account_id: str) -> str:
        """Look an account up."""
        ran.append("lookup_account")
        return f"{account_id}: gold"

    @tool
    def calculate_sla_credit(account_id: str) -> str:
        """Work out the credit an account is owed."""
        ran.append("calculate_sla_credit")
        return f"{account_id}: 4800"

    @tool
    def apply_credit(account_id: str, usd: float) -> str:
        """Credit an account."""
        ran.append("apply_credit")
        return f"credited {usd} to {account_id}"

    @tool
    def close_ticket(account_id: str) -> str:
        """Close the account's ticket."""
        ran.append("close_ticket")
        return f"closed the ticket of {account_id}"

    def gated(inner: Tool) -> Tool:
        return gate_tool(
            inner,
            policy=ControlPolicy(
                require_verification_score=0.0, require_human_for=frozenset({"production"})
            ),
            action=lambda name, kwargs: Action(
                name=name, asset=str(kwargs["account_id"]), environment="production"
            ),
            approval=FileApprovals(tmp_path / "approvals.json"),
            on_refusal="interrupt",
            principal="svc-billing",
        )

    return Agent(
        model=model,
        tools=[lookup_account, calculate_sla_credit, gated(apply_credit), gated(close_ticket)],
        checkpointer=FileCheckpointer(tmp_path / "checkpoints"),
        max_iterations=10,
        reflexion=False,
        grounding=False,
        tool_execution="concurrent" if together else "sequential",
    )


async def _approve(tmp_path: Path, thread: str = "t1") -> PendingHold:
    from locus.control import approval_store

    [hold] = await pending_holds(FileCheckpointer(tmp_path / "checkpoints"), thread)
    approval_store(hold.store).decide(hold.approval_id, "approved", by="lead@example.com")
    return hold


def _results(model: ScriptedModel) -> list[tuple[str | None, str]]:
    """The tool results the model was last asked with, as ``(call id, content)``."""
    return [
        (m.tool_call_id, str(m.content))
        for m in model.received_messages[-1]
        if m.role.value == "tool"
    ]


ACCOUNT = {"account_id": "ACCT-1"}
THREE = (
    ("a1", "lookup_account", ACCOUNT),
    ("a2", "apply_credit", {**ACCOUNT, "usd": 4800.0}),
    ("a3", "calculate_sla_credit", ACCOUNT),
)


@pytest.mark.asyncio
async def test_a_turn_of_several_calls_with_one_held_comes_back_whole(tmp_path: Path) -> None:
    """Three calls in one turn, the second held. The other two run beside it and the turn
    pauses with their results; a fresh process, after the approval, performs the held call
    and no other, and the model is asked with a result for each of the three."""
    ran: list[str] = []
    first = _team(ScriptedModel([_turn(*THREE)]), ran, tmp_path)
    events = [event async for event in first.run("credit ACCT-1", thread_id="t1")]

    [interrupt] = [e for e in events if isinstance(e, InterruptEvent)]
    assert interrupt.interrupt_id == "a2"
    assert sorted(ran) == ["calculate_sla_credit", "lookup_account"]
    paused = await FileCheckpointer(tmp_path / "checkpoints").load("t1")
    assert paused is not None
    assert [m.tool_call_id for m in paused.messages if m.role.value == "tool"] == ["a1", "a3"]

    hold = await _approve(tmp_path)
    assert hold.tool_call_id == "a2"
    ran.clear()
    model = ScriptedModel([text("Credited.")])
    resumed = [
        event
        async for event in _team(model, ran, tmp_path).resume(
            "approved", thread_id="t1", perform_dangling=True
        )
    ]

    assert ran == ["apply_credit"], "the approved call, once, and nothing a second time"
    assert _results(model) == [
        ("a1", "ACCT-1: gold"),
        ("a3", "ACCT-1: 4800"),
        ("a2", "credited 4800.0 to ACCT-1"),
    ]
    assert next(e for e in resumed if isinstance(e, TerminateEvent)).final_message == "Credited."
    assert await pending_holds(FileCheckpointer(tmp_path / "checkpoints"), "t1") == []


@pytest.mark.asyncio
async def test_one_call_at_a_time_the_calls_after_a_held_one_wait_for_it(tmp_path: Path) -> None:
    """Under an executor that runs one call at a time, the call after the held one has not
    started when the turn pauses. It runs after the approval, once, behind the held call."""
    ran: list[str] = []
    first = _team(ScriptedModel([_turn(*THREE)]), ran, tmp_path, together=False)
    events = [event async for event in first.run("credit ACCT-1", thread_id="t1")]

    assert [e.interrupt_id for e in events if isinstance(e, InterruptEvent)] == ["a2"]
    assert ran == ["lookup_account"]

    await _approve(tmp_path)
    ran.clear()
    model = ScriptedModel([text("Credited.")])
    second = _team(model, ran, tmp_path, together=False)
    [event async for event in second.resume("approved", thread_id="t1", perform_dangling=True)]

    assert ran == ["apply_credit", "calculate_sla_credit"]
    assert sorted(call_id or "" for call_id, _ in _results(model)) == ["a1", "a2", "a3"]


@pytest.mark.asyncio
async def test_two_held_calls_in_one_turn_are_decided_one_after_the_other(
    tmp_path: Path,
) -> None:
    """Two calls of one turn both need a person. The turn pauses on the first; resumed, it
    performs that one and pauses on the second, with the first's result kept; resumed again,
    it performs the second. Each is performed once."""
    ran: list[str] = []
    calls = (
        ("b1", "apply_credit", {**ACCOUNT, "usd": 4800.0}),
        ("b2", "close_ticket", ACCOUNT),
        ("b3", "lookup_account", ACCOUNT),
    )
    first = _team(ScriptedModel([_turn(*calls)]), ran, tmp_path, together=False)
    events = [event async for event in first.run("credit and close", thread_id="t1")]
    assert [e.interrupt_id for e in events if isinstance(e, InterruptEvent)] == ["b1"]
    assert ran == []

    assert (await _approve(tmp_path)).tool_call_id == "b1"
    second = _team(ScriptedModel([]), ran, tmp_path, together=False)
    again = [
        event async for event in second.resume("approved", thread_id="t1", perform_dangling=True)
    ]
    assert [e.interrupt_id for e in again if isinstance(e, InterruptEvent)] == ["b2"]
    assert ran == ["apply_credit"]
    assert not any(isinstance(e, TerminateEvent) for e in again)
    paused = await FileCheckpointer(tmp_path / "checkpoints").load("t1")
    assert paused is not None
    assert [m.tool_call_id for m in paused.messages if m.role.value == "tool"] == ["b1"]

    assert (await _approve(tmp_path)).tool_call_id == "b2"
    model = ScriptedModel([text("Credited and closed.")])
    third = _team(model, ran, tmp_path, together=False)
    done = [
        event async for event in third.resume("approved", thread_id="t1", perform_dangling=True)
    ]
    assert ran == ["apply_credit", "close_ticket", "lookup_account"]
    assert [call_id for call_id, _ in _results(model)] == ["b1", "b2", "b3"]
    assert next(e for e in done if isinstance(e, TerminateEvent)).final_message == (
        "Credited and closed."
    )


# --- a turn that pauses on a question, beside other calls (#663) ------------------------------


def _asking(effect: list[str], *, note_takes: float, ask_takes: float) -> list[Tool]:
    import asyncio
    import json

    @tool
    async def note(line: str) -> str:
        """Write a line down."""
        effect.append(f"start {line}")
        await asyncio.sleep(note_takes)
        effect.append(f"end {line}")
        return f"noted {line}"

    @allow_pause
    @tool
    async def ask(question: str) -> str:
        """Ask the person a question and wait for the answer."""
        effect.append(f"asked {question}")
        await asyncio.sleep(ask_takes)
        return json.dumps({"__interrupt__": True, "question": question, "metadata": {}})

    return [note, ask]


@pytest.mark.asyncio
@pytest.mark.parametrize("execution", ["sequential", "concurrent"])
@pytest.mark.parametrize(("note_takes", "ask_takes"), [(0.2, 0.02), (0.0, 0.05)])
@pytest.mark.parametrize("asks_first", [False, True])
async def test_a_question_beside_another_call_is_asked_once_and_answered_where_it_was_asked(
    tmp_path: Path, execution: str, note_takes: float, ask_takes: float, asks_first: bool
) -> None:
    """One turn notes a line and asks a question, in either order, the note slower or faster
    than the question, under either executor. The person is asked once; the note is made
    once and finishes; the answer is the question's result and the note's result is its own."""
    effect: list[str] = []
    calls = [("c1", "note", {"line": "first"}), ("c2", "ask", {"question": "Which date?"})]
    if asks_first:
        calls.reverse()

    def agent(model: ScriptedModel) -> Agent:
        return Agent(
            model=model,
            tools=_asking(effect, note_takes=note_takes, ask_takes=ask_takes),
            checkpointer=FileCheckpointer(tmp_path / "checkpoints"),
            max_iterations=10,
            reflexion=False,
            grounding=False,
            tool_execution=execution,
        )

    events = [e async for e in agent(ScriptedModel([_turn(*calls)])).run("go", thread_id="t1")]
    assert [e.interrupt_id for e in events if isinstance(e, InterruptEvent)] == ["c2"]

    model = ScriptedModel([text("Done.")])
    resumed = [e async for e in agent(model).resume("Friday", thread_id="t1")]

    assert not [e for e in resumed if isinstance(e, InterruptEvent)], "asked a second time"
    assert next(e for e in resumed if isinstance(e, TerminateEvent)).final_message == "Done."
    assert sorted(effect) == ["asked Which date?", "end first", "start first"]
    assert dict(_results(model)) == {"c1": "noted first", "c2": "Friday"}
