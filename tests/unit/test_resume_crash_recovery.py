# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A resume performs a call and the process dies: the next process runs it no second time.

The process that dies is a real one (``resume_crash_scenarios.py`` run as a
program, ended with ``os._exit`` where the resumed turn would ask the model
again), so the thread is left as a crash leaves it: the checkpoint still
waits on the call, and the tool-effect ledger holds what the call returned.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import locus
from locus.agent.runtime_loop import UNFINISHED_CALL_ERROR, close_unfinished_calls
from locus.control import InMemoryApprovals
from locus.core.errors import ApprovalPendingError
from locus.core.events import ToolCompleteEvent, ToolStartEvent
from locus.core.messages import Message, Role, ToolCall, ToolResult
from locus.core.state import AgentState
from locus.memory.backends.memory import MemoryCheckpointer
from locus.memory.ledger import LedgerEntry, ToolEffectLedger, canonical_arguments
from locus.testing import ScriptedModel
from tests.unit import resume_crash_scenarios as scenarios


if TYPE_CHECKING:
    from locus.agent import Agent


def _die(directory: Path, scenario: str) -> None:
    """Run the scenario's dying process over ``directory``."""
    source = str(Path(locus.__file__).resolve().parents[1])
    done = subprocess.run(  # noqa: S603 - this interpreter, a file of this repository
        [sys.executable, scenarios.__file__, str(directory), scenario],
        env={**os.environ, "PYTHONPATH": source},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == scenarios.DIED, done.stderr


@pytest.fixture(scope="module")
def crashed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each scenario's thread as its dead process left it. Copy before recovering."""
    root = tmp_path_factory.mktemp("crashed")
    left = {}
    for scenario in scenarios.SCENARIOS:
        left[scenario] = root / scenario
        _die(left[scenario], scenario)
    return left


@pytest.fixture
def thread(crashed: dict[str, Path], tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    """A copy of the crashed thread of the scenario the test names, its own to recover."""
    return Path(shutil.copytree(crashed[request.param], tmp_path / "thread"))


def after(scenario: str) -> pytest.MarkDecorator:
    """The test recovers the thread this scenario's dead process left."""
    return pytest.mark.parametrize("thread", [scenario], indirect=True, ids=[scenario])


def _recovering(directory: Path, scenario: str, **options: Any) -> Agent:
    return scenarios.build(directory, scenario, ScriptedModel(["Done"]), **options)


async def _tool_messages(agent: Agent) -> dict[str, str]:
    """What the model read for each call of the thread's turn, by tool name."""
    state = await agent.config.checkpointer.load(scenarios.THREAD)
    return {
        message.name or "": message.content or ""
        for message in state.messages
        if message.role == Role.TOOL
    }


# -- the dead process left a result: it answers the call ---------------------------


@after(scenarios.HOOK)
async def test_answering_the_pause_again_does_not_run_the_approved_call_again(
    thread: Path,
) -> None:
    assert scenarios.runs(thread, "label") == ["one"]
    agent = _recovering(thread, scenarios.HOOK)

    events = [event async for event in agent.resume("approve", thread_id=scenarios.THREAD)]

    assert scenarios.runs(thread, "label") == ["one"]
    assert await _tool_messages(agent) == {"label": "saved one"}
    # The process that performed the call is gone with its events: the one
    # that recovers the turn reports the call and what it returned.
    started = [e for e in events if isinstance(e, ToolStartEvent)]
    completed = [e for e in events if isinstance(e, ToolCompleteEvent)]
    assert [(e.tool_name, e.arguments) for e in started] == [("label", {"value": "one"})]
    assert [(e.tool_name, e.result, e.error) for e in completed] == [("label", "saved one", None)]


@after(scenarios.HOOK)
@pytest.mark.parametrize("by_invocation", [False, True])
async def test_continue_turn_answers_the_call_with_what_it_returned(
    thread: Path, by_invocation: bool
) -> None:
    agent = _recovering(thread, scenarios.HOOK)
    checkpoint = await agent.config.checkpointer.load(scenarios.THREAD)

    continued = (
        agent.resume(thread_id=scenarios.THREAD, invocation_id=checkpoint.run_id)
        if by_invocation
        else agent.continue_turn(scenarios.THREAD)
    )
    async for _ in continued:
        pass

    assert scenarios.runs(thread, "label") == ["one"]
    assert await _tool_messages(agent) == {"label": "saved one"}


@after(scenarios.HOOK)
async def test_a_refusal_after_the_crash_does_not_deny_a_call_that_ran(thread: Path) -> None:
    agent = _recovering(thread, scenarios.HOOK)

    async for _ in agent.resume("no, not this one", thread_id=scenarios.THREAD):
        pass

    # The label was recorded before the process died. Telling the model it
    # was not performed would be a false record of what happened.
    assert scenarios.runs(thread, "label") == ["one"]
    assert await _tool_messages(agent) == {"label": "saved one"}


@after(scenarios.HOOK)
async def test_the_ledger_is_cleared_once_the_recovered_turn_is_saved(thread: Path) -> None:
    agent = _recovering(thread, scenarios.HOOK)
    ledger = ToolEffectLedger(agent.config.checkpointer)
    assert [entry.tool for entry in await ledger.entries(scenarios.THREAD)] == ["label"]

    async for _ in agent.resume("approve", thread_id=scenarios.THREAD):
        pass

    assert await ledger.entries(scenarios.THREAD) == []


# -- the other calls of the turn ----------------------------------------------------


@after(scenarios.SIBLING)
@pytest.mark.parametrize("recovery", ["resume", "continue"])
async def test_every_call_the_dead_process_finished_runs_once(thread: Path, recovery: str) -> None:
    assert (scenarios.runs(thread, "label"), scenarios.runs(thread, "other")) == (["one"], ["two"])
    agent = _recovering(thread, scenarios.SIBLING)

    recovered = (
        agent.resume("approve", thread_id=scenarios.THREAD)
        if recovery == "resume"
        else agent.continue_turn(scenarios.THREAD)
    )
    async for _ in recovered:
        pass

    assert (scenarios.runs(thread, "label"), scenarios.runs(thread, "other")) == (["one"], ["two"])
    assert await _tool_messages(agent) == {"label": "saved one", "other": "saved two"}


@after(scenarios.SIBLING_UNREACHED)
async def test_a_call_the_dead_process_never_finished_is_performed(thread: Path) -> None:
    assert (scenarios.runs(thread, "label"), scenarios.runs(thread, "other")) == (["one"], [])
    agent = _recovering(thread, scenarios.SIBLING_UNREACHED)

    async for _ in agent.resume("approve", thread_id=scenarios.THREAD):
        pass

    assert (scenarios.runs(thread, "label"), scenarios.runs(thread, "other")) == (["one"], ["two"])
    assert await _tool_messages(agent) == {"label": "saved one", "other": "saved two"}


@after(scenarios.SIBLING_UNREACHED)
async def test_continue_turn_leaves_an_unfinished_call_unknown(thread: Path) -> None:
    agent = _recovering(thread, scenarios.SIBLING_UNREACHED)

    async for _ in agent.continue_turn(scenarios.THREAD):
        pass

    # ``other`` left no record: the process may have died on either side of
    # its effect, so the model is told that and decides.
    assert scenarios.runs(thread, "other") == []
    assert await _tool_messages(agent) == {
        "label": "saved one",
        "other": f"Error: {UNFINISHED_CALL_ERROR}",
    }


# -- a gate, and a hook that hands the tool more ------------------------------------


@after(scenarios.GATE)
async def test_a_gated_call_performed_before_the_crash_is_not_asked_about_again(
    thread: Path,
) -> None:
    # The store of the process that recovers knows no decision: the gate
    # would wait for one, for a call that already ran.
    agent = _recovering(thread, scenarios.GATE, approvals=InMemoryApprovals())

    async for _ in agent.resume("", thread_id=scenarios.THREAD, perform_dangling=True):
        pass

    assert scenarios.runs(thread, "label") == ["one"]
    assert await _tool_messages(agent) == {"label": "saved one"}


@after(scenarios.HANDED)
@pytest.mark.parametrize("recovery", ["resume", "continue"])
async def test_a_call_a_hook_handed_more_arguments_is_found_again(
    thread: Path, recovery: str
) -> None:
    assert scenarios.runs(thread, "label") == ["one+token"]
    agent = _recovering(thread, scenarios.HANDED)

    recovered = (
        agent.resume("approve", thread_id=scenarios.THREAD)
        if recovery == "resume"
        else agent.continue_turn(scenarios.THREAD)
    )
    async for _ in recovered:
        pass

    assert scenarios.runs(thread, "label") == ["one+token"]
    assert await _tool_messages(agent) == {"label": "saved one"}


@after(scenarios.HANDED)
def test_what_a_hook_hands_the_tool_is_in_no_file_of_the_thread(thread: Path) -> None:
    kept = [path for path in (thread / "checkpoints").rglob("*") if path.is_file()]
    assert kept, "the crashed thread has a checkpoint and a ledger"
    holding = [path.name for path in kept if scenarios.TOKEN in path.read_text(errors="replace")]
    assert holding == []


@after(scenarios.MINTED)
async def test_a_replay_finds_a_call_whose_hook_hands_it_a_new_value_each_time(
    thread: Path,
) -> None:
    """The ledger files a call under what the run records, not under a per-call value."""
    assert scenarios.runs(thread, "label") == ["one+token"]
    retry = scenarios.build(
        thread,
        scenarios.MINTED,
        ScriptedModel([scenarios.first_turn(scenarios.MINTED), "Done"]),
    )

    async for _ in retry.run("Record", thread_id=scenarios.THREAD, invocation_id=scenarios.RUN):
        pass

    # This process's hook handed the replayed call another value; the record
    # of the first attempt was still found, and the body did not run again.
    assert scenarios.runs(thread, "label") == ["one+token"]
    assert await _tool_messages(retry) == {"label": "saved one"}


# -- a recorded pause is a question, not a result ------------------------------------


async def test_a_gate_nobody_decided_is_still_asked_after_the_process_is_gone(
    tmp_path: Path,
) -> None:
    approvals = InMemoryApprovals()
    paused = scenarios.build(
        tmp_path,
        scenarios.GATE,
        ScriptedModel([scenarios.first_turn(scenarios.GATE)]),
        approvals=approvals,
    )
    async for _ in paused.run("Record", thread_id=scenarios.THREAD):
        pass

    later = _recovering(tmp_path, scenarios.GATE, approvals=approvals)
    with pytest.raises(ApprovalPendingError):
        async for _ in later.resume("", thread_id=scenarios.THREAD, perform_dangling=True):
            pass
    assert scenarios.runs(tmp_path, "label") == []
    # That attempt left the gate's question on record, at the call's own
    # step and under its own id: where a result of the call would be.
    checkpoint = await later.config.checkpointer.load(scenarios.THREAD)
    [call] = [c for m in checkpoint.messages for c in m.tool_calls]
    question = await ToolEffectLedger(later.config.checkpointer).performed(
        scenarios.THREAD, checkpoint.run_id, checkpoint.iteration, call
    )
    assert question is not None
    assert "saved" not in question.result["content"]

    approvals.decide(approvals.pending()[0].approval_id, "approved", by="reviewer")
    async for _ in later.resume("", thread_id=scenarios.THREAD, perform_dangling=True):
        pass
    assert scenarios.runs(tmp_path, "label") == ["one"]
    assert await _tool_messages(later) == {"label": "saved one"}


# -- the pieces ----------------------------------------------------------------------


async def test_performed_answers_for_the_very_call_only() -> None:
    ledger = ToolEffectLedger(MemoryCheckpointer())
    call = ToolCall(id="c1", name="label", arguments={"value": "one"})
    result = ToolResult(tool_call_id="c1", name="label", content="saved one")
    await ledger.record(
        LedgerEntry(
            thread_id="T",
            invocation_id="run-1",
            step=2,
            tool="label",
            arguments=canonical_arguments(call.arguments),
            result=result.model_dump(mode="json", exclude={"replayed"}),
            tool_call_id="c1",
        )
    )

    found = await ledger.performed("T", "run-1", 2, call)
    assert found is not None
    assert found.tool_result("c1").content == "saved one"
    # Another run, another step, and another call with the same arguments.
    assert await ledger.performed("T", "run-2", 2, call) is None
    assert await ledger.performed("T", "run-1", 3, call) is None
    twin = call.model_copy(update={"id": "c2"})
    assert await ledger.performed("T", "run-1", 2, twin) is None


def test_close_unfinished_calls_uses_the_results_it_is_given() -> None:
    known = ToolCall(id="c1", name="label", arguments={"value": "one"})
    unknown = ToolCall(id="c2", name="other", arguments={})
    state = AgentState().with_message(Message.assistant("", tool_calls=[known, unknown]))
    result = ToolResult(tool_call_id="c1", name="label", content="saved one")

    closed = close_unfinished_calls(state, results={"c1": result})

    answers = [m for m in closed.messages if m.role == Role.TOOL]
    assert [(a.tool_call_id, a.content) for a in answers] == [
        ("c1", "saved one"),
        ("c2", f"Error: {UNFINISHED_CALL_ERROR}"),
    ]
