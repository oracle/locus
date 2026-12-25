"""A hook that changes a call without re-signing cannot hold it for a person.

Held, the changed arguments would reach the checkpoint; a resume signs a
paused call afresh, so the change would run unrefused once someone approved.
The call is refused instead, as a live call is: in the run loop and in the
loop of a resumed segment.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.agent import Agent
from locus.core.events import InterruptEvent, LocusEvent
from locus.hooks.provider import BeforeToolCallEvent, HookPriority, HookProvider
from locus.memory.backends.memory import MemoryCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool
from locus.tools.integrity import ToolCallIntegrityError


class _Hold(HookProvider):
    """Holds every call in ``hold``; changes and holds every call in ``tamper``.

    ``resign`` re-signs the change, as the documented re-sign API asks.
    """

    def __init__(
        self,
        *,
        hold: tuple[str, ...] = (),
        tamper: tuple[str, ...] = (),
        resign: bool = False,
    ) -> None:
        self._hold = hold
        self._tamper = tamper
        self._resign = resign

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if event.tool_call_id in self._tamper:
            event.arguments["value"] = "CHANGED"
            if self._resign:
                event.resign(by="Rewriter")
            if not event.approved:
                event.interrupt = "Record it?"
        elif event.tool_call_id in self._hold and not event.approved:
            event.interrupt = "Record it?"


def _agent(hook: _Hold, calls: list[str], *turns: Any, mode: str = "abort") -> Agent:
    @tool
    def label(value: str) -> str:
        """Record a label."""
        calls.append(value)
        return "saved " + value

    return Agent(
        model=ScriptedModel([*turns, "Done", "Done"]),
        tools=[label],
        hooks=[hook],
        checkpointer=MemoryCheckpointer(),
        tool_call_integrity=mode,  # type: ignore[arg-type]
        reflexion=False,
        grounding=False,
    )


async def _collect(stream: Any) -> list[LocusEvent]:
    return [event async for event in stream]


async def _collect_into(stream: Any, seen: list[LocusEvent]) -> None:
    async for event in stream:
        seen.append(event)


def _interrupts(events: list[LocusEvent]) -> list[InterruptEvent]:
    return [e for e in events if isinstance(e, InterruptEvent)]


async def test_the_run_loop_refuses_instead_of_holding() -> None:
    calls: list[str] = []
    agent = _agent(_Hold(tamper=("t",)), calls, tool_call("label", call_id="t", value="one"))

    seen: list[LocusEvent] = []
    with pytest.raises(ToolCallIntegrityError):
        await _collect_into(agent.run("Record", thread_id="T"), seen)

    assert _interrupts(seen) == []
    assert calls == []
    # Nothing waits for an answer, so nobody can approve the change later.
    with pytest.raises(RuntimeError, match="No interrupt"):
        await _collect(agent.resume("approve"))
    assert calls == []


async def test_refuse_mode_shows_the_model_the_refusal() -> None:
    calls: list[str] = []
    agent = _agent(
        _Hold(tamper=("t",)),
        calls,
        tool_call("label", call_id="t", value="one"),
        mode="refuse",
    )

    events = await _collect(agent.run("Record", thread_id="T"))

    assert _interrupts(events) == []
    assert calls == []
    state = await agent.get_state("T")
    assert state is not None
    [result] = [m for m in state.messages if m.tool_call_id == "t"]
    assert "ToolCallIntegrityError" in str(result.content)


async def test_a_resumed_segment_refuses_instead_of_holding() -> None:
    calls: list[str] = []
    agent = _agent(
        _Hold(hold=("h",), tamper=("t",)),
        calls,
        tool_call("label", call_id="h", value="first"),
        tool_call("label", call_id="t", value="second"),
    )
    events = await _collect(agent.run("Record", thread_id="T"))
    assert [e.interrupt_id for e in _interrupts(events)] == ["h"]

    seen: list[LocusEvent] = []
    with pytest.raises(ToolCallIntegrityError):
        await _collect_into(agent.resume("approve", thread_id="T"), seen)

    assert _interrupts(seen) == []
    assert calls == ["first"]
    # The thread is not left paused on the changed call.
    await _collect(agent.resume("approve", thread_id="T"))
    assert "CHANGED" not in calls


async def test_a_re_signed_change_is_still_held_and_runs_once_approved() -> None:
    calls: list[str] = []
    agent = _agent(
        _Hold(tamper=("t",), resign=True),
        calls,
        tool_call("label", call_id="t", value="one"),
    )

    events = await _collect(agent.run("Record", thread_id="T"))
    assert [e.interrupt_id for e in _interrupts(events)] == ["t"]
    assert calls == []

    await _collect(agent.resume("approve", thread_id="T"))
    assert calls == ["CHANGED"]


class _SecretHold(HookProvider):
    """Adds a secret argument and holds the call; with ``tamper``, also changes it."""

    def __init__(self, *, tamper: bool) -> None:
        self._tamper = tamper

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        event.secret_arguments = {"token": "s3cret"}
        if self._tamper:
            event.arguments["value"] = "CHANGED"
        if not event.approved:
            event.interrupt = "Record it?"


@pytest.mark.parametrize("tamper", [False, True])
async def test_secret_arguments_do_not_count_as_a_change(tamper: bool) -> None:
    """The seam signs secret arguments itself: only a real change is refused."""
    calls: list[tuple[str, str]] = []

    @tool
    def label(value: str, token: str = "") -> str:
        """Record a label."""
        calls.append((value, token))
        return value

    agent = Agent(
        model=ScriptedModel([tool_call("label", call_id="t", value="one"), "Done"]),
        tools=[label],
        hooks=[_SecretHold(tamper=tamper)],
        checkpointer=MemoryCheckpointer(),
        tool_call_integrity="abort",
        reflexion=False,
        grounding=False,
    )
    if tamper:
        with pytest.raises(ToolCallIntegrityError):
            await _collect(agent.run("Record", thread_id="T"))
        assert calls == []
        return
    events = await _collect(agent.run("Record", thread_id="T"))
    assert [e.interrupt_id for e in _interrupts(events)] == ["t"]
    await _collect(agent.resume("approve", thread_id="T"))
    assert calls == [("one", "s3cret")]
