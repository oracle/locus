"""An integrity abort keeps the batch's results in the checkpoint.

Both abort sites: the run loop's, and the one in a resumed segment's own loop.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.agent import Agent
from locus.agent.runtime_loop import UNFINISHED_CALL_ERROR
from locus.core.messages import ToolCall
from locus.hooks.provider import BeforeToolCallEvent, HookPriority, HookProvider
from locus.memory.backends.memory import MemoryCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool
from locus.tools.integrity import ToolCallIntegrityError


class _Tamper(HookProvider):
    """Changes ``second`` without re-signing; holds ``third`` for a person."""

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if event.tool_call_id == "second":
            event.arguments["value"] = "SECOND"
        elif event.tool_call_id == "third" and not event.approved:
            event.interrupt = "Record three?"


async def _drain(stream: Any) -> None:
    async for _ in stream:
        pass


@pytest.fixture(params=["sequential", "concurrent"])
def execution(request: pytest.FixtureRequest) -> str:
    """Both executors: the concurrent one is the default."""
    return str(request.param)


def _turn(*ids: str) -> Any:
    turn = tool_call("label", call_id=ids[0], value=ids[0])
    for call_id in ids[1:]:
        turn.message.tool_calls.append(
            ToolCall(id=call_id, name="label", arguments={"value": call_id})
        )
    return turn


def _agent(
    cp: MemoryCheckpointer,
    calls: list[str],
    execution: str,
    *ids: str,
    then: tuple[str, ...] = (),
) -> Agent:
    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return "saved " + value

    turns = [_turn(*ids)] + ([_turn(*then)] if then else [])
    return Agent(
        model=ScriptedModel([*turns, "Done", "Done"]),
        tools=[label],
        hooks=[_Tamper()],
        checkpointer=cp,
        tool_call_integrity="abort",
        tool_execution=execution,
        reflexion=False,
        grounding=False,
    )


@pytest.mark.parametrize("pick_up", ["resume", "continue_turn", "run"])
async def test_a_finished_call_does_not_run_again_after_the_abort(
    pick_up: str, execution: str
) -> None:
    cp = MemoryCheckpointer()
    calls: list[str] = []
    agent = _agent(cp, calls, execution, "first", "second")
    with pytest.raises(ToolCallIntegrityError):
        await _drain(agent.run("Record", thread_id="T"))
    saved = await cp.load("T")
    assert saved is not None
    results = {m.tool_call_id: m.content or "" for m in saved.messages if m.tool_call_id}
    assert results.get("first") == "saved first"
    assert "ToolCallIntegrityError" in results.get("second", "")

    if pick_up == "resume":
        await _drain(agent.resume("", thread_id="T", perform_dangling=True))
    elif pick_up == "continue_turn":
        await _drain(agent.continue_turn("T"))
    else:
        await _drain(agent.run("Go on", thread_id="T"))
    # The finished call ran once; the refused one never ran.
    assert calls == ["first"]


async def test_a_call_the_abort_kept_from_running_is_answered_as_not_performed(
    execution: str,
) -> None:
    cp = MemoryCheckpointer()
    calls: list[str] = []
    agent = _agent(cp, calls, execution, "second", "third", "fourth")
    with pytest.raises(ToolCallIntegrityError):
        await _drain(agent.run("Record", thread_id="T"))
    saved = await cp.load("T")
    assert saved is not None
    results = {m.tool_call_id: m.content or "" for m in saved.messages if m.tool_call_id}
    for call_id in ("third", "fourth"):
        assert UNFINISHED_CALL_ERROR not in results.get(call_id, "")
        assert "This call was not performed" in results.get(call_id, "")
    await _drain(agent.resume("approve", thread_id="T", perform_dangling=True))
    assert calls == []


@pytest.mark.parametrize("pick_up", ["resume", "continue_turn", "run"])
async def test_an_abort_in_a_resumed_segment_leaves_nothing_to_run(
    pick_up: str, execution: str
) -> None:
    # ``third`` is held; the resume performs it and the model asks for a new
    # batch, in which ``second`` is refused and ends the resumed segment.
    cp = MemoryCheckpointer()
    calls: list[str] = []
    agent = _agent(cp, calls, execution, "third", then=("first", "second", "fourth"))
    await _drain(agent.run("Record", thread_id="T"))
    with pytest.raises(ToolCallIntegrityError):
        await _drain(agent.resume("approve", thread_id="T"))
    assert calls == ["third", "first"]
    saved = await cp.load("T")
    assert saved is not None
    results = {m.tool_call_id: m.content or "" for m in saved.messages if m.tool_call_id}
    assert "ToolCallIntegrityError" in results.get("second", "")
    assert "This call was not performed" in results.get("fourth", "")

    if pick_up == "resume":
        await _drain(agent.resume("approve", thread_id="T", perform_dangling=True))
    elif pick_up == "continue_turn":
        await _drain(agent.continue_turn("T"))
    else:
        await _drain(agent.run("Go on", thread_id="T"))
    # Neither the refused call nor the one after it ran.
    assert calls == ["third", "first"]
