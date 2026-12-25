"""Inspect the record before the final checkpoint clears the ledger."""

from __future__ import annotations

import pytest

from locus.agent import Agent
from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool
from locus.core.events import ToolCompleteEvent
from locus.core.messages import ToolCall, ToolResult
from locus.memory.backends.memory import MemoryCheckpointer
from locus.memory.ledger import ToolEffectLedger
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool


@pytest.mark.parametrize("path", ["direct", "resume", "sibling", "disabled"])
async def test_ledger_has_the_returned_value_at_completion(path: str) -> None:
    cp = MemoryCheckpointer()
    ledger = ToolEffectLedger(cp)
    store = InMemoryApprovals()

    @tool
    def label(value: str) -> str:
        """Return a label."""
        return "saved " + value

    @tool
    def other() -> str:
        """Return a second label."""
        return "saved two"

    target = label
    turn = tool_call("label", value="one")
    if path != "direct":
        target = gate_tool(
            label,
            approval=store,
            on_refusal="interrupt",
            policy=ControlPolicy(
                require_verification_score=0.0, require_human_for=frozenset({"ops"})
            ),
            action=lambda name, args: Action(name=name, asset=args["value"], kind="ops"),
        )
    if path == "sibling":
        turn.message.tool_calls.append(ToolCall(id="two", name="other", arguments={}))

    agent = Agent(
        model=ScriptedModel([turn, "Done"]),
        tools=[target, other],
        checkpointer=cp,
        tool_ledger=path != "disabled",
        tool_execution="sequential",
        reflexion=False,
        grounding=False,
    )
    events = agent.run("Record", thread_id="T")
    if path != "direct":
        async for _ in events:
            pass
        store.decide(store.pending()[0].approval_id, "approved", by="reviewer")
        events = agent.resume("", thread_id="T", perform_dangling=True)

    name = "other" if path == "sibling" else "label"
    seen: list[list[str]] = []
    async for event in events:
        if isinstance(event, ToolCompleteEvent) and event.tool_name == name:
            seen.append([e.result["content"] for e in await ledger.entries("T") if e.tool == name])
    expected = "saved two" if path == "sibling" else "saved one"
    assert seen == ([[]] if path == "disabled" else [[expected]])


async def test_a_pause_at_the_same_step_is_replaced_by_the_real_result() -> None:
    cp = MemoryCheckpointer()
    ledger = ToolEffectLedger(cp)
    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return "saved " + value

    agent = Agent(model=ScriptedModel(["Done"]), tools=[label], checkpointer=cp, tool_ledger=True)
    agent._initialize()
    state = await agent._create_initial_state("Record", "T", None)
    call = ToolCall(id="one", name="label", arguments={"value": "one"})
    rc = agent._begin_run(state, "Record", "T", {}, replay=True)
    try:
        assert rc.ledger is not None
        pause = ToolResult(
            tool_call_id=call.id,
            name=call.name,
            content='{"__interrupt__": true, "question": "Record?"}',
        )
        await rc.ledger.record(call, pause, step=state.iteration)
        assert await rc.ledger.replay(call, step=state.iteration) is not None
        await agent._perform_paused_call(state, rc, call, [], approved=True)
        entry = await ledger.lookup("T", state.iteration, call.name, call.arguments)
        assert (calls, entry.result["content"] if entry else None) == (["one"], "saved one")
    finally:
        agent._end_run(rc, state)
