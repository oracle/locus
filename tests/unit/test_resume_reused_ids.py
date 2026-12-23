"""A result from an earlier assistant message cannot answer the current call."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from locus.agent import Agent
from locus.control import Action, ControlPolicy, FileApprovals, gate_tool, pending_holds
from locus.core.events import InterruptEvent
from locus.core.messages import Role
from locus.memory.backends.file import FileCheckpointer
from locus.memory.backends.memory import MemoryCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool


if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.asyncio
async def test_each_turn_pairs_its_own_answer_when_call_id_repeats() -> None:
    checkpoints = MemoryCheckpointer()
    for question, answer in [("Which colour?", "blue"), ("Which shape?", "circle")]:
        model = ScriptedModel(
            [tool_call("ask_user", question=question), tool_call("task_complete", summary="Done")]
        )
        agent = Agent(
            model=model,
            completion_mode="explicit",
            checkpointer=checkpoints,
            reflexion=False,
            grounding=False,
        )
        [pause] = [
            event
            async for event in agent.run("Choose", thread_id="T")
            if isinstance(event, InterruptEvent)
        ]
        async for _ in agent.resume(answer, thread_id="T"):
            pass
        reply = model.received_messages[-1][-1]
        assert (reply.role, reply.tool_call_id, reply.content) == (
            Role.TOOL,
            pause.interrupt_id,
            answer,
        )


@pytest.mark.asyncio
async def test_resume_performs_the_current_held_call_when_id_repeats(tmp_path: Path) -> None:
    calls: list[str] = []

    @tool
    def ticket(label: str) -> str:
        """Record a ticket label."""
        calls.append(label)
        return label

    store = FileApprovals(tmp_path / "approvals.json")
    checkpoints = FileCheckpointer(tmp_path / "checkpoints")
    gated = gate_tool(
        ticket,
        approval=store,
        on_refusal="interrupt",
        policy=ControlPolicy(
            require_verification_score=0.0, require_human_for=frozenset({"production"})
        ),
        action=lambda name, args: Action(name=name, asset=args["label"], environment="production"),
    )

    def agent(model: ScriptedModel) -> Agent:
        return Agent(
            model=model, tools=[gated], checkpointer=checkpoints, reflexion=False, grounding=False
        )

    first = agent(ScriptedModel([tool_call("ticket", call_id="c-1", label="first")]))
    async for _ in first.run("Record both tickets", thread_id="T"):
        pass
    [hold] = await pending_holds(checkpoints, "T")
    store.decide(hold.approval_id, "approved", by="reviewer")
    second = agent(ScriptedModel([tool_call("ticket", call_id="c-1", label="second")]))
    async for _ in second.resume("approved", thread_id="T", perform_dangling=True):
        pass
    assert calls == ["first"]
    [next_hold] = await pending_holds(checkpoints, "T")
    assert next_hold.tool_call_id == hold.tool_call_id
    assert next_hold.approval_id != hold.approval_id
    store.decide(next_hold.approval_id, "approved", by="reviewer")
    last = agent(ScriptedModel(["Done"]))
    async for _ in last.resume("approved", thread_id="T", perform_dangling=True):
        pass
    assert calls == ["first", "second"]
    assert store.state(next_hold.approval_id) == "consumed"
    assert await pending_holds(checkpoints, "T") == []
