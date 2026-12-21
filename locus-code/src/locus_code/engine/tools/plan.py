# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``enter_plan_mode`` and ``exit_plan_mode``: a plan the person approves before work starts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.tools import tool
from locus.tools.context import ToolContext

from locus_code.engine.permissions import plan_view
from locus_code.engine.tools.base import Services, _call_id
from locus_code.engine.views import (
    PermissionOption,
    PermissionRequest,
)

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


def make_exit_plan_mode(services: Services) -> Tool:
    """The ``exit_plan_mode`` tool: present the plan and ask to start."""

    async def exit_plan_mode(plan: str, ctx: ToolContext | None = None) -> str:
        """Present your plan to the user and ask to start the work.

        Call it in plan mode once you know how you would do the task. It is
        the only way a plan reaches the user for approval: they see it, and
        approve it or say what to change. A plan written as an answer cannot
        be approved.

        Args:
            plan: The plan in Markdown: files to change, the change in each, how you will verify.
        """
        if services.mode != "plan":
            return "Plan mode is not on, so there is nothing to approve. Carry on with the work."
        if not services.host.can_approve:
            return (
                "Nobody is attending this run to approve the plan, so nothing may be changed. "
                "Give the plan as your final answer."
            )
        call_id = _call_id(ctx, "exit_plan_mode")
        request = PermissionRequest(
            view=plan_view(call_id, plan),
            options=[
                PermissionOption("plan_accept_edits", "allow_always", "Yes, and accept edits"),
                PermissionOption("plan_default", "allow_once", "Yes, and ask before each change"),
                PermissionOption(
                    "plan_keep", "reject_once", "No, keep planning and say what to change"
                ),
            ],
            reason="the plan is ready",
        )
        reply = await services.host.permission(request)
        if reply.option == "plan_accept_edits":
            await services.set_mode("accept-edits")
            return (
                "The user approved the plan. Plan mode is off and file edits no longer ask. "
                "Carry out the plan now."
            )
        if reply.option == "plan_default":
            await services.set_mode("default")
            return (
                "The user approved the plan. Plan mode is off; changes ask first. "
                "Carry out the plan now."
            )
        feedback = (reply.feedback or "").strip()
        if feedback:
            return (
                "The user did not approve the plan and said:\n"
                f"{feedback}\n"
                "Plan mode is still on. Revise the plan and call exit_plan_mode again."
            )
        services.stop_turn()
        return (
            "The user did not approve the plan. Plan mode is still on. Stop here and wait for "
            "them to say what to change."
        )

    return tool(name="exit_plan_mode", read_only=True)(exit_plan_mode)


def make_enter_plan_mode(services: Services) -> Tool:
    """The ``enter_plan_mode`` tool: stop changing things and plan first."""

    async def enter_plan_mode(reason: str = "") -> str:
        """Switch to plan mode before work that deserves a plan the user approves.

        Use it when the task is large, touches many files, or can be done in
        ways the user would want to choose between. In plan mode nothing is
        changed: you read and research, then present the plan with
        exit_plan_mode. Do not use it for small or clearly specified work.

        Args:
            reason: One line on why this task needs a plan first.
        """
        if services.mode == "plan":
            return "Plan mode is already on. Research, then present the plan with exit_plan_mode."
        if not services.host.can_approve:
            return (
                "Nobody is attending this run to approve a plan, so plan mode would only stop "
                "the work. Carry on without it."
            )
        await services.set_mode("plan")
        return (
            "Plan mode is on: nothing can be changed until the user approves a plan. Research "
            "with the tools that only read, then present the plan with exit_plan_mode."
        )

    return tool(name="enter_plan_mode", read_only=True)(enter_plan_mode)
