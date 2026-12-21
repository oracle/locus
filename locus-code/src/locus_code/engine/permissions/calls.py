# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One call through the gate: decided, asked about where it must be, and remembered."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from locus_code.engine import autocheck
from locus_code.engine.permissions.base import (
    _REFUSED_AS,
    AUTO_MODE,
    FILE_TOOLS,
    IN_BACKGROUND,
    STOPPED_REFUSAL,
    UNLOOKED,
    CallRecord,
    Decision,
    Pending,
)
from locus_code.engine.views import (
    PermissionReply,
    PermissionRequest,
)

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


async def _call(
    self: PermissionGate, call: Pending, call_id: str, perform: Callable[[], Awaitable[Any]]
) -> Any:
    record = self.record(call_id)
    background = IN_BACKGROUND.get()
    if self.halted and not background:
        record.refused, record.label = True, "Not run"
        return STOPPED_REFUSAL
    decision = self.decide(call)
    held = False
    if decision.outcome == "allow":
        look = await self._looked(call, decision)
        if look is not None and self.halted and not background:
            record.refused, record.label = True, "Not run"
            return STOPPED_REFUSAL  # stopped while the call was looked at
        if look is not None:
            decision = replace(decision, look=look.record())
        if look is None or not look.held:
            record.decision = decision.reason
            return await self._admit(call, "allow", perform, decision)
        # The check takes the mode's yes back to a question for the person.
        held = True
        decision = Decision("ask", look.reason(), by="check", look=look.record())
    if decision.outcome == "deny":
        record.refused, record.label = True, _REFUSED_AS.get(decision.by, "Denied")
        return await self._refuse(call, decision)

    # It needs a person. One question at a time, and the answer to the
    # previous one may have settled this one. The question is what waits
    # its turn, not the work: a call that was approved runs after the
    # lock is released, so that a call it makes itself (a program's tool
    # call) or one beside it can be put to the person while it runs.
    approved_by: str | None = None
    async with self._prompt:
        if self.halted and not background:
            record.refused, record.label = True, "Not run"
            return STOPPED_REFUSAL
        again = self.decide(call)
        if not (held and again.outcome == "allow" and again.reason == AUTO_MODE):
            # Anything but the mode's same yes is newer than the look: a
            # rule the person added with their last answer, another mode.
            decision = again
        if decision.outcome == "allow":
            record.decision = decision.reason
            outcome = "allow"
        elif decision.outcome == "deny":
            record.refused, record.label = True, _REFUSED_AS.get(decision.by, "Denied")
            return await self._refuse(call, decision)
        elif not self.host.can_approve:
            record.refused, record.label = True, "Needs approval"
            await self._hold(call, decision, "nobody is attending this run")
            return (
                f"Refused: this call needs the user's approval ({decision.reason}) and nobody "
                "is attending this run. Do not retry it. Say what you could not do and why."
            )
        else:
            request, refusal = self._request(call, call_id, decision)
            if request is None:
                # The tool itself would refuse (an edit to a file not read yet):
                # say so without bothering the person.
                record.refused, record.label = True, "Refused"
                return refusal
            reply = await self.host.permission(request)
            declined = await self._answered(call, record, decision, request, reply)
            if declined is not None:
                return declined
            outcome, approved_by = "ask", "user"
    if approved_by is None:
        return await self._admit(call, outcome, perform, decision)
    return await self._admit(call, outcome, perform, decision, approved_by=approved_by)


async def _looked(self: PermissionGate, call: Pending, decision: Decision) -> autocheck.Look | None:
    """The second look at a call that only automatic mode lets run, when one is taken."""
    reviewer = self.reviewer
    if reviewer is None or decision.reason != AUTO_MODE or call.tool in UNLOOKED:
        return None
    return await reviewer.look(call.tool, call.arguments, call.kind, self.cwd)


async def _answered(
    self: PermissionGate,
    call: Pending,
    record: CallRecord,
    decision: Decision,
    request: PermissionRequest,
    reply: PermissionReply,
) -> str | None:
    """Take the person's answer. ``None`` when they approved, else what the model is told."""
    chosen = next((o for o in request.options if o.id == reply.option), None)
    if chosen is not None and chosen.kind in ("allow_once", "allow_always"):
        if chosen.kind == "allow_always":
            await self._remember(call, request)
        record.decision = "approved by the user"
        return None
    record.refused, record.label = True, "Declined"
    feedback = (reply.feedback or "").strip()
    await self._hold(call, decision, "the user declined" + (": " + feedback if feedback else ""))
    if feedback:
        return (
            "The user declined this call and said:\n"
            f"{feedback}\n"
            "Follow that instead of retrying the same call."
        )
    if IN_BACKGROUND.get():
        # A background subagent's call: it ends, and the turn the person is
        # watching goes on.
        return (
            "The user declined this call. Stop here: do not retry it or try another way. "
            "Report what you did and what you could not do."
        )
    # No reason given: stop and let them say what they want.
    self.halted = True
    if self._on_stop is not None:
        self._on_stop()
    return (
        "The user declined this call. Stop here: do not retry it or try another way. "
        "Wait for the user to say what they want."
    )


async def _remember(self: PermissionGate, call: Pending, request: PermissionRequest) -> None:
    """Apply a "don't ask again" answer."""
    if call.tool in FILE_TOOLS:
        if self.mode == "default" and self._on_mode is not None:
            await self._on_mode("accept-edits")
        return
    if request.rule:
        self.allow_for_session(request.rule)
