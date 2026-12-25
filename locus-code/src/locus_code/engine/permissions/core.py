# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate itself: one per session, with what it holds between calls. Its methods are in the
modules of this package, by what they do.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import (
    AuditTrail,
    PermissionRules,
)

from locus_code.engine import autocheck, sandbox, shells
from locus_code.engine.permissions import (
    asking,
    audit,
    calls,
    deciding,
    records,
    shell,
    targets,
    wrapping,
)
from locus_code.engine.permissions.base import CallRecord
from locus_code.engine.permissions.rulesets import _Views
from locus_code.engine.views import (
    Host,
)

if TYPE_CHECKING:
    from locus.harness import Harness


class PermissionGate:
    """Decides, asks, records, and only then runs."""

    def __init__(
        self,
        *,
        cwd: Path,
        mode: str,
        rules: PermissionRules,
        host: Host,
        trail: AuditTrail,
        environment: str = "local",
        on_mode: Callable[[str], Awaitable[None]] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self.cwd = cwd
        self.mode = mode
        self.rules = rules
        self.host = host
        self.trail = trail
        self.environment = environment
        self.harness: Harness | None = None
        #: The sandbox shell commands run in, when the session has one.
        self.box: sandbox.Sandbox | None = None
        #: The language a command line is read as: that of the shell that runs it.
        self.language: str = shells.BASH
        self._on_mode = on_mode
        self._on_stop = on_stop
        self._session_allow: list[str] = []
        self._session = _Views.of(PermissionRules(root=cwd), cwd)
        self._prompt = asyncio.Lock()
        self._lock = threading.Lock()
        self._records: dict[str, CallRecord] = {}
        #: What a PreToolUse hook said about a call that is about to arrive.
        self._hooked: dict[tuple[str, str], tuple[str, str]] = {}
        #: By tool: what a call would run, as text for the person, when the
        #: arguments only name it. ``None`` from one means the usual view.
        self._shows: dict[str, Callable[[dict[str, Any]], str | None]] = {}
        #: Set when the person declines without a reason: the turn is over, and
        #: calls still queued in the same step are not offered.
        self.halted = False
        #: Whether an answer may allow a kind of call from then on, and whether
        #: one may allow every file change. Off where the administrator's
        #: settings say that each call is asked for.
        self.lasting = True
        self.lasting_edits = True
        #: The second look at what automatic mode runs unasked, when the
        #: session has one.
        self.reviewer: autocheck.Reviewer | None = None

    def follower(self, cwd: Path, rules: PermissionRules) -> PermissionGate:
        """The gate of another folder of the same session: a subagent's worktree.

        The same person is asked, one question at a time, in the mode this
        gate is in when each call arrives, and every decision goes to the same
        record. What is weighed from ``cwd`` is which paths are inside the
        folder, and how the rules read from there.
        """
        return _Follower(self, cwd, rules)

    @staticmethod
    def _hook_key(tool: str, arguments: Mapping[str, Any]) -> tuple[str, str]:
        try:
            return tool, json.dumps(arguments, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return tool, repr(arguments)

    @property
    def rules(self) -> PermissionRules:
        """The rules from the settings files."""
        return self._views.rules

    @rules.setter
    def rules(self, rules: PermissionRules) -> None:
        self._views = _Views.of(rules, self.cwd)

    @property
    def session_rules(self) -> list[str]:
        return list(self._session_allow)

    # Shell lines: ``shell``
    _weighed = shell._weighed
    _weighed_input = shell._weighed_input
    _leaves_sandbox = shell._leaves_sandbox
    _names_sign_ins = shell._names_sign_ins
    _bash_limit = shell._bash_limit
    _bash_allow = shell._bash_allow
    _bash_rest = shell._bash_rest

    # File targets: ``targets``
    _names = targets._names
    _path_match = targets._path_match
    _file_match = targets._file_match
    _match = targets._match
    _unsafe_target = targets._unsafe_target
    _runs_later = targets._runs_later
    _weighed_change = targets._weighed_change

    # What the gate remembers: ``records``
    record = records.record
    _emptied_note = records._emptied_note
    refused = records.refused
    take = records.take
    on_change = records.on_change
    start_turn = records.start_turn
    move = records.move
    hook_decision = records.hook_decision
    allow_for_session = records.allow_for_session

    # The decision: ``deciding``
    decide = deciding.decide
    _mode_default = deciding._mode_default

    # Wrapping a tool so that every call of it passes the gate: ``wrapping``
    wrap = wrapping.wrap
    guard = wrapping.guard
    _gated = wrapping._gated

    # One call through the gate: ``calls``
    _call = calls._call
    _looked = calls._looked
    _answered = calls._answered
    _remember = calls._remember

    # Asking the person: ``asking``
    _request = asking._request
    _would_allow = asking._would_allow
    _screened = asking._screened
    _planned = asking._planned

    # The audit trail: ``audit``
    _action = audit._action
    _context = audit._context
    _admit = audit._admit
    _never = audit._never
    _refuse = audit._refuse
    _hold = audit._hold


class _Follower(PermissionGate):
    """A gate for another folder that follows the session's own gate."""

    def __init__(self, leader: PermissionGate, cwd: Path, rules: PermissionRules) -> None:
        self._leader = leader
        super().__init__(
            cwd=cwd,
            mode=leader.mode,
            rules=rules,
            host=leader.host,
            trail=leader.trail,
            environment=leader.environment,
            on_mode=leader._on_mode,
            on_stop=leader._on_stop,
        )
        # One question at a time for the person, and one record of the calls:
        # the session reads a call's diffs from its own gate.
        self._prompt = leader._prompt
        self._lock = leader._lock
        self._records = leader._records
        self._hooked = leader._hooked
        self._shows = leader._shows
        self.box = leader.box
        self.language = leader.language
        self.lasting = leader.lasting
        self.lasting_edits = leader.lasting_edits

    @property
    def mode(self) -> str:
        return self._leader.mode

    @mode.setter
    def mode(self, value: str) -> None:
        """The mode is the session's: it is changed there."""

    @property
    def reviewer(self) -> autocheck.Reviewer | None:
        return self._leader.reviewer

    @reviewer.setter
    def reviewer(self, value: autocheck.Reviewer | None) -> None:
        """The check is the session's: it is set on its own gate."""

    @property
    def halted(self) -> bool:
        return self._leader.halted

    @halted.setter
    def halted(self, value: bool) -> None:
        if value:
            self._leader.halted = True
