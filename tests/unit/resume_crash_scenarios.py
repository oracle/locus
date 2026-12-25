# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A process that answers a pause, performs the call and dies: the scenarios.

``test_resume_crash_recovery.py`` runs this file as a program to make the
crash real (``python resume_crash_scenarios.py DIR SCENARIO``: the process
ends with :data:`DIED` before the turn's next checkpoint) and imports it to
build the same agent for the process that recovers the thread.

Every tool appends to a file under ``DIR`` when its body runs, so a test
counts the runs across both processes.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

from locus.agent import Agent
from locus.control import Action, ControlPolicy, InMemoryApprovals, gate_tool
from locus.core.messages import ToolCall
from locus.hooks.provider import HookPriority, HookProvider
from locus.memory.backends.file import FileCheckpointer
from locus.testing import ScriptedModel, tool_call
from locus.tools.decorator import tool


THREAD = "T"

#: The exit status of the process that dies.
DIED = 3

#: A hook holds ``label``; the process dies at the model call after the tool ran.
HOOK = "hook"
#: The same turn also calls ``other``; both ran when the process dies.
SIBLING = "sibling"
#: The same turn; the process dies inside ``other``, before it does its work.
SIBLING_UNREACHED = "sibling-unreached"
#: A second hook hands ``label`` an argument for the invocation only.
HANDED = "handed"
#: ``label`` is behind an approval gate, decided and performed before the death.
GATE = "gate"
#: No pause: a run under ``durability="exit"`` dies after ``label``, which a
#: hook hands a value that is new in every process.
MINTED = "minted"

SCENARIOS = (HOOK, SIBLING, SIBLING_UNREACHED, HANDED, GATE, MINTED)

#: The invocation id of the :data:`MINTED` run, for the run that retries it.
RUN = "run-1"


class Review(HookProvider):
    """Holds ``label`` for a person until it is approved."""

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT

    async def on_before_tool_call(self, event: Any) -> None:
        if event.tool_name == "label" and not event.approved:
            event.interrupt = "Record this label?"


#: What the :data:`HANDED` scenario's hook hands the tool, and nothing may keep.
TOKEN = "tkn-4821"  # noqa: S105 - a made-up value for the test


class Token(HookProvider):
    """Hands ``label`` a token for the invocation only; a new one per process when ``minted``."""

    def __init__(self, *, minted: bool = False) -> None:
        self._token = f"{TOKEN}-{os.getpid()}" if minted else TOKEN

    @property
    def priority(self) -> int:
        return HookPriority.SECURITY_DEFAULT + 1

    async def on_before_tool_call(self, event: Any) -> None:
        if event.tool_name == "label":
            event.secret_arguments = {"token": self._token}


class DiesAtTheNextModelCall(ScriptedModel):
    """The process ends where the resumed turn would ask the model again."""

    async def complete(self, *args: Any, **kwargs: Any) -> Any:
        if self.call_count >= 1:
            os._exit(DIED)
        return await super().complete(*args, **kwargs)


def runs(directory: Path, name: str) -> list[str]:
    """What the bodies of tool ``name`` recorded, one entry per run."""
    path = directory / f"{name}.txt"
    return path.read_text().split() if path.exists() else []


def build(
    directory: Path,
    scenario: str,
    model: Any,
    *,
    crash: bool = False,
    approvals: InMemoryApprovals | None = None,
) -> Agent:
    """The scenario's agent over the checkpoints in ``directory``.

    ``crash`` is the dying process: there ``other`` ends the process in the
    :data:`SIBLING_UNREACHED` scenario.
    """

    def ran(name: str, value: str) -> None:
        with (directory / f"{name}.txt").open("a") as file:
            file.write(value + "\n")

    @tool
    def label(value: str, token: str = "") -> str:
        """Record a label."""
        ran("label", value + ("+token" if token else ""))
        return "saved " + value

    @tool
    def other() -> str:
        """Record a second label."""
        if crash and scenario == SIBLING_UNREACHED:
            os._exit(DIED)
        ran("other", "two")
        return "saved two"

    target: Any = label
    hooks: list[HookProvider] = [Review()]
    if scenario == HANDED:
        hooks.append(Token())
    if scenario == MINTED:
        hooks = [Token(minted=True)]
    if scenario == GATE:
        hooks = []
        target = gate_tool(
            label,
            approval=approvals if approvals is not None else InMemoryApprovals(),
            on_refusal="interrupt",
            policy=ControlPolicy(
                require_verification_score=0.0, require_human_for=frozenset({"ops"})
            ),
            action=lambda name, args: Action(name=name, asset=args["value"], kind="ops"),
        )
    return Agent(
        model=model,
        tools=[target, other],
        hooks=hooks,
        checkpointer=FileCheckpointer(directory / "checkpoints"),
        durability="exit" if scenario == MINTED else "sync",
        tool_ledger=True,
        tool_execution="sequential",
        reflexion=False,
        grounding=False,
    )


def first_turn(scenario: str) -> Any:
    """The model's turn: ``label``, and ``other`` beside it in the sibling scenarios."""
    turn = tool_call("label", value="one")
    if scenario in (SIBLING, SIBLING_UNREACHED):
        turn.message.tool_calls.append(ToolCall(id="two", name="other", arguments={}))
    return turn


async def _die(directory: Path, scenario: str) -> None:
    approvals = InMemoryApprovals()
    agent = build(
        directory,
        scenario,
        DiesAtTheNextModelCall([first_turn(scenario)]),
        crash=True,
        approvals=approvals,
    )
    if scenario == MINTED:
        # No pause to answer: the run itself performs the call, then dies.
        async for _ in agent.run("Record", thread_id=THREAD, invocation_id=RUN):
            pass
        raise AssertionError("the run should have ended the process")
    async for _ in agent.run("Record", thread_id=THREAD):
        pass
    if scenario == GATE:
        approvals.decide(approvals.pending()[0].approval_id, "approved", by="reviewer")
        answer = agent.resume("", thread_id=THREAD, perform_dangling=True)
    else:
        answer = agent.resume("approve", thread_id=THREAD)
    async for _ in answer:
        pass


if __name__ == "__main__":
    target_directory = Path(sys.argv[1])
    target_directory.mkdir(parents=True, exist_ok=True)
    asyncio.run(_die(target_directory, sys.argv[2]))
