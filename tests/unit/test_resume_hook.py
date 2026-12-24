"""A hook and a tool can each ask a person about the same call."""

from __future__ import annotations

from typing import Any

import pytest

from locus.agent import Agent
from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool, pending_holds
from locus.core.errors import ApprovalPendingError
from locus.core.messages import ToolCall
from locus.hooks.provider import BeforeToolCallEvent, HookPriority, HookProvider
from locus.memory.backends.memory import MemoryCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool


class _Review(HookProvider):
    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if not event.approved:
            event.interrupt = "Record this label?"


async def _drain(stream: Any) -> None:
    async for _ in stream:
        pass


def _setup(
    *, hook: bool = True, gate: bool = True, pair: bool = False, repeat: bool = False
) -> tuple[Agent, InMemoryApprovals, MemoryCheckpointer, list[str]]:
    calls: list[str] = []
    store = InMemoryApprovals()
    cp = MemoryCheckpointer()

    @tool
    def record(label: str) -> str:
        """Record a label."""
        calls.append(label)
        return label

    target = record
    if gate:
        target = gate_tool(
            record,
            approval=store,
            on_refusal="interrupt",
            policy=ControlPolicy(
                require_verification_score=0.0, require_human_for=frozenset({"ops"})
            ),
            action=lambda name, args: Action(name=name, asset=args["label"], kind="ops"),
        )
    first = tool_call("record", label="one")
    if pair:
        first.message.tool_calls.append(
            ToolCall(id="two", name="record", arguments={"label": "two"})
        )
    model = ScriptedModel(
        [first, tool_call("record", label="two"), "Done"] if repeat else [first, "Done"]
    )
    agent = Agent(
        model=model,
        tools=[target],
        hooks=[_Review()] if hook else [],
        checkpointer=cp,
        reflexion=False,
        grounding=False,
    )
    return agent, store, cp, calls


async def _approve_hook(agent: Agent) -> None:
    with pytest.raises(ApprovalPendingError):
        await _drain(agent.resume("approve", thread_id="T", perform_dangling=True))


@pytest.mark.parametrize(("hook", "gate"), [(True, False), (False, True)])
async def test_each_review_alone(hook: bool, gate: bool) -> None:
    agent, store, _, calls = _setup(hook=hook, gate=gate)
    await _drain(agent.run("Record", thread_id="T"))
    if gate:
        store.decide(store.pending()[0].approval_id, "approved", by="reviewer")
    await _drain(agent.resume("approve" if hook else "", thread_id="T", perform_dangling=True))
    assert calls == ["one"]


async def test_checkpoint_names_the_gate_after_hook_approval() -> None:
    agent, store, cp, _ = _setup()
    await _drain(agent.run("Record", thread_id="T"))
    await _approve_hook(agent)
    assert [h.approval_id for h in await pending_holds(cp, "T")] == [store.pending()[0].approval_id]


@pytest.mark.parametrize("reload", [False, True])
async def test_gate_decision_does_not_answer_the_hook_again(reload: bool) -> None:
    agent, store, _, calls = _setup()
    await _drain(agent.run("Record", thread_id="T"))
    await _approve_hook(agent)
    store.decide(store.pending()[0].approval_id, "approved", by="reviewer")
    if reload:
        agent = Agent(config=agent.config)
    await _drain(agent.resume("", thread_id="T", perform_dangling=True))
    assert calls == ["one"]


async def test_an_undecided_gate_still_waits() -> None:
    agent, _, _, _ = _setup()
    await _drain(agent.run("Record", thread_id="T"))
    await _approve_hook(agent)
    with pytest.raises(ApprovalPendingError):
        await _drain(agent.resume("", thread_id="T", perform_dangling=True))


async def test_gate_can_still_decline() -> None:
    agent, store, _, calls = _setup()
    await _drain(agent.run("Record", thread_id="T"))
    await _approve_hook(agent)
    store.decide(store.pending()[0].approval_id, "denied", by="reviewer")
    await _drain(agent.resume("", thread_id="T", perform_dangling=True))
    assert calls == []


@pytest.mark.parametrize("pair", [True, False])
async def test_each_call_needs_its_own_reviews(pair: bool) -> None:
    agent, store, _, calls = _setup(pair=pair, repeat=not pair)
    await _drain(agent.run("Record", thread_id="T"))
    for _ in range(2):
        await _approve_hook(agent)
        store.decide(store.pending()[0].approval_id, "approved", by="reviewer")
        await _drain(agent.resume("", thread_id="T", perform_dangling=True))
    assert calls == ["one", "two"]


@pytest.mark.parametrize("reload", [False, True])
@pytest.mark.parametrize("decision", ["approved", "denied"])
async def test_the_gate_settles_the_call_without_perform_dangling(
    decision: str, reload: bool
) -> None:
    # The hook's own resume performs on "approve" without perform_dangling;
    # the gate behind it must not turn that answer into the call's result.
    agent, store, _, calls = _setup()
    await _drain(agent.run("Record", thread_id="T"))
    with pytest.raises(ApprovalPendingError):
        await _drain(agent.resume("approve", thread_id="T"))
    [request] = store.pending()
    store.decide(request.approval_id, decision, by="reviewer")
    if reload:
        agent = Agent(config=agent.config)
    await _drain(agent.resume("approve", thread_id="T"))
    assert calls == (["one"] if decision == "approved" else [])
    assert store.state(request.approval_id) == "consumed"
