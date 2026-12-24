"""An abort belongs to the call that caused it, even during resume."""

from __future__ import annotations

import pytest

from locus.agent import Agent
from locus.core.messages import ToolCall
from locus.hooks.provider import BeforeToolCallEvent, HookPriority, HookProvider
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool
from locus.tools.integrity import ToolCallIntegrityError


class _Normalize(HookProvider):
    def __init__(self, path: str) -> None:
        self.path = path

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if event.tool_call_id == "second" and self.path == "pause":
            event.interrupt = "Review this label?"
        elif event.tool_call_id == "first" and self.path != "direct" and not event.approved:
            event.interrupt = "Use this label?"
        elif event.tool_call_id == ("second" if self.path == "sibling" else "first"):
            event.arguments["value"] = "ONE"


@pytest.mark.parametrize("path", ["direct", "text", "tool", "sibling", "same_group", "pause"])
async def test_abort_stops_the_segment_before_more_work(path: str) -> None:
    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return value

    first = tool_call("label", call_id="first", value="one")
    if path in {"sibling", "same_group", "pause"}:
        first.message.tool_calls.append(
            ToolCall(id="second", name="label", arguments={"value": "two"})
        )
    model = ScriptedModel(
        [first, tool_call("label", value="next"), "Done"] if path == "tool" else [first, "Done"]
    )
    agent = Agent(
        model=model,
        tools=[label],
        hooks=[_Normalize(path)],
        tool_call_integrity="abort",
        reflexion=False,
        grounding=False,
    )
    events = agent.run("Record", thread_id="T")
    if path != "direct":
        async for _ in events:
            pass
        events = agent.resume("approve", thread_id="T")
    with pytest.raises(ToolCallIntegrityError):
        async for _ in events:
            pass
    assert (calls, model.call_count) == (
        {"sibling": ["one"], "same_group": ["two"]}.get(path, []),
        1,
    )


async def test_an_undecided_gate_still_raises_approval_pending() -> None:
    from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool
    from locus.core.errors import ApprovalPendingError

    @tool
    def label(value: str) -> str:
        """Return a label."""
        return value

    target = gate_tool(
        label,
        approval=InMemoryApprovals(),
        on_refusal="interrupt",
        policy=ControlPolicy(require_verification_score=0.0, require_human_for=frozenset({"ops"})),
        action=lambda name, args: Action(name=name, asset=args["value"], kind="ops"),
    )
    agent = Agent(
        model=ScriptedModel([tool_call("label", value="one")]),
        tools=[target],
        tool_call_integrity="abort",
        reflexion=False,
        grounding=False,
    )
    async for _ in agent.run("Record", thread_id="T"):
        pass
    with pytest.raises(ApprovalPendingError):
        async for _ in agent.resume("", thread_id="T", perform_dangling=True):
            pass
