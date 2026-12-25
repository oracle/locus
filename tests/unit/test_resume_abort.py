"""An abort belongs to the call that caused it, even during resume."""

from __future__ import annotations

from pathlib import Path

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


class _ReviewBatch(_Normalize):
    def __init__(self, *, repeat: bool) -> None:
        super().__init__("sibling")
        self.repeat = repeat
        self.seen = False

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if event.tool_call_id == "third" and not event.approved:
            event.interrupt = "Review the next label?"
            return
        if event.tool_call_id == "second":
            if self.seen and not self.repeat:
                return
            self.seen = True
        await super().on_before_tool_call(event)


@pytest.mark.parametrize("pause", [False, True], ids=["finished_batch", "sibling_pause"])
@pytest.mark.parametrize("fresh", [False, True], ids=["same_agent", "new_agent"])
@pytest.mark.parametrize("repeat", [False, True], ids=["once", "repeat"])
async def test_retry_keeps_the_approved_result(
    tmp_path: Path, pause: bool, fresh: bool, repeat: bool
) -> None:
    from locus.memory.backends.file import FileCheckpointer

    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return value

    turn = tool_call("label", call_id="first", value="one")
    turn.message.tool_calls.append(ToolCall(id="second", name="label", arguments={"value": "two"}))
    if pause:
        turn.message.tool_calls.append(
            ToolCall(id="third", name="label", arguments={"value": "three"})
        )

    def make_agent(model: ScriptedModel, *, retry: bool = False) -> Agent:
        review = _ReviewBatch(repeat=repeat)
        review.seen = retry
        return Agent(
            model=model,
            tools=[label],
            hooks=[review],
            tool_call_integrity="abort",
            checkpointer=FileCheckpointer(tmp_path),
            reflexion=False,
            grounding=False,
        )

    model = ScriptedModel([turn, "Done"])
    agent = make_agent(model)
    async for _ in agent.run("Record", thread_id="T"):
        pass
    with pytest.raises(ToolCallIntegrityError):
        async for _ in agent.resume("approve", thread_id="T"):
            pass
    assert calls == ["one"]
    assert model.call_count == 1

    saved = await FileCheckpointer(tmp_path).load("T")
    if fresh:
        agent = make_agent(ScriptedModel(["Done"]), retry=True)
    async for _ in agent.resume("approve", thread_id="T"):
        pass
    assert calls == ["one"]
    assert saved is not None
    assert [m.tool_call_id for m in saved.messages if m.tool_call_id] == (
        ["first", "second", "third"] if pause else ["first", "second"]
    )


@pytest.mark.parametrize("checkpointed", [False, True], ids=["memory", "checkpointer"])
async def test_a_sibling_held_for_review_is_closed_as_not_performed(
    tmp_path: Path, checkpointed: bool
) -> None:
    from locus.agent.runtime_loop import UNFINISHED_CALL_ERROR
    from locus.memory.backends.file import FileCheckpointer

    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return value

    turn = tool_call("label", call_id="first", value="one")
    for call_id, value in (("second", "two"), ("third", "three"), ("fourth", "four")):
        turn.message.tool_calls.append(
            ToolCall(id=call_id, name="label", arguments={"value": value})
        )
    model = ScriptedModel([turn, "Done"])
    agent = Agent(
        model=model,
        tools=[label],
        hooks=[_ReviewBatch(repeat=False)],
        tool_call_integrity="abort",
        checkpointer=FileCheckpointer(tmp_path) if checkpointed else None,
        reflexion=False,
        grounding=False,
    )
    async for _ in agent.run("Record", thread_id="T"):
        pass
    with pytest.raises(ToolCallIntegrityError):
        async for _ in agent.resume("approve", thread_id="T"):
            pass
    assert calls == ["one"]
    if checkpointed:
        saved = await FileCheckpointer(tmp_path).load("T")
        assert saved is not None
        errors = {m.tool_call_id: m.content for m in saved.messages if m.tool_call_id}
        # "third" was held for review and "fourth" waited behind it: neither ran.
        for call_id in ("third", "fourth"):
            assert UNFINISHED_CALL_ERROR not in (errors[call_id] or "")
            assert "This call was not performed" in (errors[call_id] or "")


async def test_the_caller_sees_the_calls_an_aborted_resume_performed() -> None:
    """The approved call ran and was saved: its events precede the error."""
    from locus.core.events import ToolCompleteEvent, ToolStartEvent

    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return value

    first = tool_call("label", call_id="first", value="one")
    first.message.tool_calls.append(ToolCall(id="second", name="label", arguments={"value": "two"}))
    agent = Agent(
        model=ScriptedModel([first, "Done"]),
        tools=[label],
        hooks=[_Normalize("sibling")],
        tool_call_integrity="abort",
        reflexion=False,
        grounding=False,
    )
    async for _ in agent.run("Record", thread_id="T"):
        pass
    seen: list[tuple[str, str]] = []

    async def collect() -> None:
        async for event in agent.resume("approve", thread_id="T"):
            if isinstance(event, ToolStartEvent | ToolCompleteEvent):
                seen.append((type(event).__name__, event.tool_call_id))

    with pytest.raises(ToolCallIntegrityError):
        await collect()
    assert calls == ["one"]
    assert seen == [
        ("ToolStartEvent", "first"),
        ("ToolCompleteEvent", "first"),
        ("ToolStartEvent", "second"),
        ("ToolCompleteEvent", "second"),
    ]


@pytest.mark.parametrize("gate", [False, True], ids=["hook", "gate"])
@pytest.mark.parametrize("fourth", [False, True], ids=["last", "followed"])
@pytest.mark.parametrize("abort", [False, True], ids=["pause", "abort"])
async def test_a_held_sibling_completes_only_if_the_batch_aborts(
    gate: bool, fourth: bool, abort: bool
) -> None:
    from locus.agent.runtime_loop import ABORTED_CALL_ERROR
    from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool
    from locus.core.events import InterruptEvent, ToolCompleteEvent, ToolStartEvent
    from locus.memory.backends.memory import MemoryCheckpointer

    calls: list[str] = []

    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return value

    @tool
    def publish(value: str) -> str:
        """Publish a label."""
        calls.append(value)
        return value

    target = publish
    if gate:
        target = gate_tool(
            publish,
            approval=InMemoryApprovals(),
            on_refusal="interrupt",
            policy=ControlPolicy(
                require_verification_score=0.0, require_human_for=frozenset({"ops"})
            ),
            action=lambda name, args: Action(name=name, asset=args["value"], kind="ops"),
        )
    turn = tool_call("label", call_id="first", value="one")
    batch = turn.message.tool_calls
    # Omit the refusal to exercise an ordinary pause on the same sibling.
    if abort:
        batch.append(ToolCall(id="second", name="label", arguments={"value": "two"}))
    batch.append(ToolCall(id="third", name="publish", arguments={"value": "three"}))
    if fourth:
        batch.append(ToolCall(id="fourth", name="label", arguments={"value": "four"}))

    cp = MemoryCheckpointer()
    agent = Agent(
        model=ScriptedModel([turn, "Done"]),
        tools=[label, target],
        hooks=[_Normalize("sibling") if gate else _ReviewBatch(repeat=False)],
        tool_call_integrity="abort",
        checkpointer=cp,
        reflexion=False,
        grounding=False,
    )
    async for _ in agent.run("Record", thread_id="T"):
        pass

    events: list[ToolStartEvent | ToolCompleteEvent | InterruptEvent] = []

    async def collect() -> None:
        async for event in agent.resume("approve", thread_id="T"):
            if isinstance(event, ToolStartEvent | ToolCompleteEvent | InterruptEvent):
                events.append(event)

    if abort:
        with pytest.raises(ToolCallIntegrityError):
            await collect()
    else:
        await collect()
    assert calls == ["one"]
    seen = [
        (event.event_type, event.tool_call_id)
        for event in events
        if isinstance(event, ToolStartEvent | ToolCompleteEvent)
    ]
    if not abort:
        assert seen == [
            ("tool_start", "first"),
            ("tool_complete", "first"),
            ("tool_start", "third"),
        ]
        assert isinstance(events[-1], InterruptEvent)
        assert events[-1].interrupt_id == "third"
        return

    assert seen == [
        ("tool_start", "first"),
        ("tool_complete", "first"),
        ("tool_start", "second"),
        ("tool_complete", "second"),
        ("tool_start", "third"),
        ("tool_complete", "third"),
    ]
    assert len(events) == len(seen)
    last = events[-1]
    assert isinstance(last, ToolCompleteEvent)
    assert last.tool_name == "publish"
    assert last.error == ABORTED_CALL_ERROR
    assert last.result is None
    saved = await cp.load("T")
    assert saved is not None
    answers = {m.tool_call_id: m.content for m in saved.messages if m.tool_call_id}
    assert answers["third"] == f"Error: {last.error}"
