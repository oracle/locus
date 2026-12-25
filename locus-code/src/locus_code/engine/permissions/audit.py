# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The audit trail: every decision admitted, held or refused, on the record."""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any

from locus.control import (
    VERDICT_POLICY,
    AdmissionError,
    admit,
    verdict_action,
)
from locus.harness import KIND_EXEC

from locus_code.engine import render
from locus_code.engine.permissions.base import PLAN_REFUSAL, Decision, Pending

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


def _acted_on(call: Pending) -> str:
    """What the record says ``call`` acted on.

    The SDK labels a patch with the one word "patch". The record names the
    files instead: the ones the patch adds, updates and deletes, and the
    places it moves a file to.
    """
    if call.tool == "apply_patch":
        files = render.patch_paths(str(call.arguments.get("input", "")))
        if files:
            return ", ".join(files)
    return call.asset


def _action(self: PermissionGate, call: Pending, outcome: str) -> Any:
    return verdict_action(
        call.tool,
        outcome,
        asset=_acted_on(call)[:500],
        kind=call.kind,
        environment=self.environment,
    )


def _context(self: PermissionGate, decision: Decision) -> Mapping[str, Any]:
    context: dict[str, Any] = {"mode": self.mode, "decided_by": decision.by}
    if decision.rule:
        context["rule"] = decision.rule
    if decision.look:
        context["check"] = dict(decision.look)
    return context


async def _admit(
    self: PermissionGate,
    call: Pending,
    outcome: str,
    perform: Callable[[], Awaitable[Any]],
    decision: Decision,
    approved_by: str | None = None,
) -> Any:
    return await admit(
        self._action(call, outcome),
        perform,
        policy=VERDICT_POLICY,
        trail=self.trail,
        approved_by=approved_by,
        context=self._context(decision),
    )


async def _never(self: PermissionGate) -> Any:  # pragma: no cover - admit refuses before calling it
    raise AssertionError("a refused call was performed")


async def _refuse(self: PermissionGate, call: Pending, decision: Decision) -> str:
    """Record a denial and word it for the model."""
    # ``admit`` writes the refusal on the trail and raises; the raise is expected.
    with contextlib.suppress(AdmissionError):
        await admit(
            self._action(call, "deny"),
            self._never,
            policy=VERDICT_POLICY,
            trail=self.trail,
            context=self._context(decision),
        )
    if decision.by == "plan":
        return PLAN_REFUSAL
    if decision.say:
        return decision.say
    rule = f" ({decision.rule})" if decision.rule else ""
    return (
        f"Refused: {decision.reason}{rule}. Do not retry it or look for another way to do "
        "the same thing. If the task cannot be done without it, tell the user."
    )


async def refuse_unasked(self: PermissionGate, name: str, asset: str, reason: str) -> None:
    """Put on the trail something the session refused before it was a tool call.

    A command in a prompt nobody typed is one: it never reaches a tool, so
    without this the trail would not show that it was tried.
    """
    call = Pending(tool=name, arguments={}, kind=KIND_EXEC, asset=asset)
    await self._refuse(call, Decision("deny", reason, by="guard"))


async def _hold(self: PermissionGate, call: Pending, decision: Decision, why: str) -> None:
    """Record a call that needed a person and did not get a yes."""
    with contextlib.suppress(AdmissionError):
        await admit(
            self._action(call, "ask"),
            self._never,
            policy=VERDICT_POLICY,
            trail=self.trail,
            context={**self._context(decision), "answer": why},
        )
