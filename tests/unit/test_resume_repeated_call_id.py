"""Issue #714: a call ID reused across turns must not hide an approved call."""

from __future__ import annotations

import pytest

from locus.agent import Agent
from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool, pending_holds
from locus.memory.backends.file import FileCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool


@pytest.mark.asyncio
async def test_resume_performs_second_approved_call_with_reused_id(tmp_path) -> None:
    calls: list[str] = []
    store = InMemoryApprovals()

    @tool
    def ticket(label: str) -> str:
        """Record a ticket label."""
        calls.append(label)
        return label

    gated = gate_tool(
        ticket,
        approval=store,
        on_refusal="interrupt",
        policy=ControlPolicy(
            require_verification_score=0.0, require_human_for=frozenset({"production"})
        ),
        action=lambda name, args: Action(name=name, asset=args["label"], environment="production"),
    )
    model = ScriptedModel(
        [tool_call("ticket", label="first"), tool_call("ticket", label="second"), "Done"]
    )
    cp = FileCheckpointer(str(tmp_path))
    agent = Agent(model=model, tools=[gated], checkpointer=cp, reflexion=False, grounding=False)
    async for _ in agent.run("Record both tickets", thread_id="T"):
        pass
    for _ in range(2):
        [hold] = await pending_holds(cp, "T")
        store.decide(hold.approval_id, "approved", by="reviewer")
        async for _ in agent.resume("approved", thread_id="T", perform_dangling=True):
            pass

    assert calls == ["first", "second"]
    assert store.state(hold.approval_id) == "consumed"
    assert await pending_holds(cp, "T") == []
