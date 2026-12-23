# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Bypass permissions: when the mode is offered, and the question asked before it starts."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from locus_code.engine import login as login_mod
from locus_code.engine.session.common import BYPASS_WARNING, _HostPrompter
from locus_code.engine.settings import accept_bypass, bypass_accepted
from locus_code.engine.views import (
    BYPASS,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

BYPASS_QUESTION = (
    "Turn on the bypass-permissions mode? Every command, edit and tool call then runs without "
    "asking you first. Only the never-run list, your deny and ask rules and your hooks still "
    "stop a call. A mistake, or a file written to mislead the agent, can delete or send away "
    "things before you see it. Use it where that is cheap: a throwaway folder, a container, a "
    "machine without secrets."
)


def _is_administrator() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return bool(geteuid is not None and geteuid() == 0)


def _bypass_refusal(self: Session) -> str | None:
    """Why the bypass-permissions mode is not available here; ``None`` when it is."""
    if self.settings.disable_bypass:
        return 'a settings file turns it off ("permissions": {"disableBypass": true})'
    if _is_administrator() and os.environ.get("LOCUS_CODE_IN_SANDBOX") != "1":
        return (
            "this is the administrator account (root), where a wrong command can damage "
            "the whole machine. Inside a container made for it, set LOCUS_CODE_IN_SANDBOX=1"
        )
    if not (self.settings.allow_bypass or self._bypass_asked):
        return (
            "it is off. Turn it on for one run by starting with "
            "--dangerously-skip-permissions, or for good with "
            '"permissions": {"allowBypass": true} in ~/.locus/settings.json'
        )
    return None


def _start_in_bypass(self: Session) -> None:
    """Begin in the bypass-permissions mode, where that is allowed; say so either way."""
    why = self._bypass_refusal()
    if why is not None:
        self._opening.append(
            (
                "Bypass permissions is not available",
                f"The session is in the {self.meta.mode} mode instead: {why}.",
            )
        )
        return
    if getattr(self._raw_host, "can_ask", False) and not bypass_accepted():
        # Somebody is there to ask, and has not been asked yet.
        self._opening.append(
            (
                "Bypass permissions is offered, and not on yet",
                "It has to be accepted once. Press Shift+Tab until the mode reads bypass "
                "permissions, and confirm. Until then the session asks as usual.",
            )
        )
        return
    self.meta.mode = BYPASS
    if hasattr(self, "gate"):
        self.gate.mode = BYPASS
    self._opening.append(("Bypass permissions is on", BYPASS_WARNING))


async def _confirm_bypass(self: Session) -> None:
    """Let the person accept the bypass-permissions mode, once. Raises when it is not theirs."""
    why = self._bypass_refusal()
    if why is not None:
        raise ValueError(f"the bypass-permissions mode is not available: {why}")
    host = self._raw_host
    if bypass_accepted() or not getattr(host, "can_ask", False):
        # Accepted before; or nobody is there to ask, and starting the run
        # with the flag was the answer.
        return
    yes = "Yes, I accept"
    picked = await _HostPrompter(host).choose(
        BYPASS_QUESTION,
        [
            login_mod.Option("No, keep asking me", "Stay in the mode the session is in."),
            login_mod.Option(yes, "Asked once on this machine, not again."),
        ],
        header="Bypass permissions",
    )
    if picked != yes:
        raise ValueError("the bypass-permissions mode was not accepted")
    accept_bypass()
