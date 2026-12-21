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

from locus_code.engine.permissions.base import PLAN_REFUSAL, Decision, Pending

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


def _action(self: PermissionGate, call: Pending, outcome: str) -> Any:
    return verdict_action(
        call.tool,
        outcome,
        asset=call.asset[:500],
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
