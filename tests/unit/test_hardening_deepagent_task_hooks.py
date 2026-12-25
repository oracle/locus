# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: a deepagent ``task()`` subagent runs under the parent's hooks.

A policy attached to the parent agent as a hook has to hold for the work the
parent hands to a subagent, or delegating becomes the way around it. The
subagent a ``task()`` call starts therefore runs with the hooks of the run
that started it, unless its definition says otherwise.

Nothing here calls a model: both agents run on scripted stand-ins.
"""

from __future__ import annotations

from locus.agent import Agent
from locus.deepagent.subagent import SubAgentDef, task_tool
from locus.hooks.provider import BeforeToolCallEvent, HookProvider
from locus.testing import ScriptedModel, text, tool_call
from locus.tools.decorator import tool


class _NoDeploy(HookProvider):
    """Refuses every call of the ``deploy`` tool and notes each call it saw."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    @property
    def priority(self) -> int:
        return 0

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        self.seen.append(event.tool_name)
        if event.tool_name == "deploy":
            event.cancel = "deploys are blocked"


def _parent_and_child(*, inherit_hooks: bool | None = None) -> tuple[Agent, ScriptedModel, list]:
    ran: list[str] = []

    @tool
    def deploy(target: str) -> str:
        """Deploy somewhere."""
        ran.append(target)
        return "deployed"

    child = ScriptedModel([tool_call("deploy", target="prod"), text("stopping")])
    options = {} if inherit_hooks is None else {"inherit_hooks": inherit_hooks}
    worker = SubAgentDef(
        name="worker",
        description="does the work",
        system_prompt="Do the work.",
        tools=[deploy],
        model=child,
        **options,
    )
    task = task_tool([worker], parent_model=child)
    parent = Agent(
        model=ScriptedModel(
            [tool_call("task", subagent_type="worker", description="ship it"), text("ok")]
        ),
        tools=[task],
        hooks=[_NoDeploy()],
    )
    return parent, child, ran


async def test_the_parents_hook_refuses_the_subagents_call() -> None:
    parent, child, ran = _parent_and_child()

    await parent.arun("go")

    assert ran == [], "the tool the parent's hook refuses must not run in the subagent"
    answer = child.received_messages[1][-1].content or ""
    assert "deploys are blocked" in answer


async def test_the_parents_hook_sees_the_subagents_call() -> None:
    parent, _child, _ran = _parent_and_child()

    await parent.arun("go")

    hook = parent.config.hooks[0]
    assert hook.seen == ["task", "deploy"]


async def test_a_definition_can_opt_its_subagent_out() -> None:
    parent, _child, ran = _parent_and_child(inherit_hooks=False)

    await parent.arun("go")

    assert ran == ["prod"]
    assert parent.config.hooks[0].seen == ["task"]


def test_a_subagent_inherits_the_hooks_unless_told_otherwise() -> None:
    definition = SubAgentDef(name="worker", description="d", system_prompt="p")

    assert definition.inherit_hooks is True
