# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the gate remembers: the calls of a turn, what was refused, and the rules allowed for
the session.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import (
    PermissionRule,
    PermissionRules,
)
from locus.tools.context import current_tool_context

from locus_code.engine.permissions.base import CURRENT_CALL, CallRecord
from locus_code.engine.permissions.rulesets import _Views
from locus_code.engine.views import (
    Diff,
)

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


def record(self: PermissionGate, call_id: str) -> CallRecord:
    with self._lock:
        return self._records.setdefault(call_id, CallRecord())


def _emptied_note(self: PermissionGate, tool: str, call_id: str) -> str:
    """A reminder when an edit left a file with nothing in it.

    A model without a tool that deletes tends to "delete" by replacing a
    file's whole content with nothing, then report the file as removed.
    """
    if tool not in ("edit", "multi_edit", "write"):
        return ""
    with self._lock:
        record = self._records.get(call_id)
        emptied = [d.path for d in record.diffs if d.old and not d.new] if record else []
    if not emptied:
        return ""
    names = ", ".join(emptied)
    return (
        f"\nNote: {names} is now empty but still exists. If the file was meant to be "
        f"deleted, remove it with bash (`rm`) or with apply_patch when that tool is offered."
    )


def refused(self: PermissionGate, call_id: str) -> bool:
    """Whether the gate refused the call ``call_id``. Leaves its record where it is."""
    with self._lock:
        record = self._records.get(call_id)
        return bool(record and record.refused)


def take(self: PermissionGate, call_id: str) -> CallRecord:
    """The record of a finished call; it is forgotten once taken."""
    with self._lock:
        return self._records.pop(call_id, CallRecord())


def on_change(self: PermissionGate, change: Any) -> None:
    """The harness's ``on_change`` hook: a file was written. Thread-safe."""
    call_id = CURRENT_CALL.get()
    if call_id is None:
        context = current_tool_context()
        call_id = getattr(context, "tool_call_id", None) if context else None
    if call_id is None:
        return
    self.record(call_id).diffs.append(
        Diff(path=str(change.path), old=change.before, new=change.after or "")
    )


def start_turn(self: PermissionGate) -> None:
    self.halted = False
    self._hooked.clear()


def move(self: PermissionGate, cwd: Path, rules: PermissionRules) -> None:
    """The session works in ``cwd`` from now on: every path is weighed from there.

    ``rules`` are the settings' rules as they read from the new folder.
    What the person allowed for the session is kept, and reads from there too.
    """
    self.cwd = cwd
    self.rules = rules
    self._session = _Views.of(
        PermissionRules.from_settings({"allow": self._session_allow}, source="session", root=cwd),
        cwd,
    )


def hook_decision(
    self: PermissionGate, tool: str, arguments: dict[str, Any], decision: str, reason: str
) -> None:
    """A ``PreToolUse`` hook answered ``allow`` or ``ask`` for an upcoming call."""
    if decision in ("allow", "ask"):
        self._hooked[self._hook_key(tool, arguments)] = (decision, reason)


def started_outside(self: PermissionGate, handles: Iterable[str]) -> None:
    """Background commands were started outside the sandbox, with the person's yes."""
    self._outside.update(handles)


def allow_for_session(self: PermissionGate, rule: str) -> None:
    if rule in self._session_allow:
        return
    try:
        PermissionRule.parse(rule)
    except ValueError:
        return
    self._session_allow.append(rule)
    self._session = _Views.of(
        PermissionRules.from_settings(
            {"allow": self._session_allow}, source="session", root=self.cwd
        ),
        self.cwd,
    )
