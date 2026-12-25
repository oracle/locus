# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hooks that keep a limit per run find the run of the tool call in flight.

A tool that dispatches hook events itself (``run_code`` for the calls a
program makes, a host's own dispatcher) may hand the hooks no run. The event
still belongs to the run of the tool call it was dispatched from, and the
playbook hook and the skills plugin count it against that run.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.playbooks.models import Playbook, PlaybookStep


_TWO_STEPS = Playbook(
    id="count-then-report",
    name="Count, then report",
    steps=[
        PlaybookStep(id="count", description="Count the rows once.", expected_tools=["lookup"]),
        PlaybookStep(
            id="report",
            description="Report what was counted.",
            expected_tools=["run_code", "report"],
        ),
    ],
)


def _context_of(run_id: str) -> Any:
    from locus.tools.context import ToolContext

    return ToolContext(tool_call_id="call_outer", tool_name="outer", run_id=run_id, iteration=1)


class TestHooksFindTheRunOfTheCallInFlight:
    """The limit a hook keeps is the run's own, with or without a run on the event."""

    @pytest.mark.asyncio
    async def test_the_playbook_hook_uses_the_run_of_the_call_in_flight(self) -> None:
        from locus.core.events import RunInfo
        from locus.hooks.provider import AfterToolCallEvent, BeforeToolCallEvent
        from locus.playbooks.hook import PlaybookEnforcerHook
        from locus.tools.context import bind_tool_context

        class _Bound:
            info = RunInfo.build(run_id="run-1", thread_id=None, metadata=None)

        hook = PlaybookEnforcerHook(_TWO_STEPS)
        # The loop: the run counts its rows, and its plan moves to reporting.
        await hook.on_before_tool_call(BeforeToolCallEvent("lookup", "c1", {}, run=_Bound()))
        await hook.on_after_tool_call(
            AfterToolCallEvent("lookup", "3 rows", None, tool_call_id="c1", run=_Bound())
        )

        # A call dispatched from inside one of that run's tool calls, with no run.
        inner = BeforeToolCallEvent("lookup", "code:0", {})
        with bind_tool_context(_context_of("run-1")):
            await hook.on_before_tool_call(inner)

        assert inner.cancel, "the run's plan is past the counting step"
        assert "PlaybookEnforcer blocked" in str(inner.cancel)

    @pytest.mark.asyncio
    async def test_a_thread_plan_is_found_from_the_run_alone(self) -> None:
        """With ``scope="thread"`` the plan is keyed by the thread; an event
        that names only the run still reaches it."""
        from locus.core.events import RunInfo
        from locus.hooks.provider import AfterToolCallEvent, BeforeToolCallEvent
        from locus.playbooks.hook import PlaybookEnforcerHook

        class _Bound:
            info = RunInfo.build(run_id="run-2", thread_id="thread-9", metadata=None)

        class _RunOnly:
            info = RunInfo.build(run_id="run-2", thread_id=None, metadata=None)

        hook = PlaybookEnforcerHook(_TWO_STEPS, scope="thread")
        await hook.on_before_tool_call(BeforeToolCallEvent("lookup", "c1", {}, run=_Bound()))
        await hook.on_after_tool_call(
            AfterToolCallEvent("lookup", "3 rows", None, tool_call_id="c1", run=_Bound())
        )

        inner = BeforeToolCallEvent("lookup", "code:0", {}, run=_RunOnly())
        await hook.on_before_tool_call(inner)

        assert inner.cancel, "the thread's plan is past the counting step"

    @pytest.mark.asyncio
    async def test_skills_allowed_tools_use_the_run_of_the_call_in_flight(self) -> None:
        from locus.hooks.provider import BeforeToolCallEvent
        from locus.skills import Skill, SkillsPlugin
        from locus.tools.context import bind_tool_context

        reading = Skill(
            name="reading",
            description="Read tables.",
            instructions="Read only.",
            allowed_tools=["lookup"],
        )
        plugin = SkillsPlugin(skills=[reading], enforce_allowed_tools=True)
        # The model activated the skill in run-3, through the activation tool.
        with bind_tool_context(_context_of("run-3")):
            plugin._note_activation("reading")

        inner = BeforeToolCallEvent("report", "code:0", {"summary": "x"})
        with bind_tool_context(_context_of("run-3")):
            await plugin.on_before_tool_call(inner)

        assert inner.cancel, "the run's active skill does not allow this tool"
        assert "not available" in str(inner.cancel)
