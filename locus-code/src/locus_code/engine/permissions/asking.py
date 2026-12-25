# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Asking the person: the request they see, and what their answer allows."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from locus.control import (
    PermissionRules,
)

from locus_code.engine import render
from locus_code.engine.permissions import signins
from locus_code.engine.permissions.base import _EVERY_TIME, FILE_TOOLS, Decision, Pending
from locus_code.engine.permissions.rulesets import _Views
from locus_code.engine.permissions.shell import _read, always_rule_for_command
from locus_code.engine.permissions.targets import _GREP_LINE, GREP_NOTE
from locus_code.engine.views import (
    Diff,
    PermissionOption,
    PermissionRequest,
)

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


def _request(
    self: PermissionGate, call: Pending, call_id: str, decision: Decision
) -> tuple[PermissionRequest | None, str]:
    """The question to put to the person, or the reason there is none to put."""
    view = render.view_for(call_id, call.tool, call.arguments, str(self.cwd))
    view.status = "pending"
    rule: str | None = None
    always: str | None = None

    if call.tool in FILE_TOOLS:
        diffs, refusal = self._planned(call)
        if refusal is not None:
            return None, refusal
        view.diffs = diffs
        always = "Yes, and accept edits for the rest of this session"
    elif call.tool == "bash":
        command = str(call.arguments.get("command", ""))
        view.text = command
        offered = always_rule_for_command(command, self.language)
        # Offered only when saving it would settle this very line next time.
        if offered is not None and self._would_allow(offered[0], command):
            rule, label = offered
            always = f"Yes, and don't ask again for {label} in this session"
    elif call.tool == "web_fetch":
        url = str(call.arguments.get("url", ""))
        view.text = url
        host = urlparse(url).hostname or ""
        if host:
            rule = f"WebFetch(domain:{host})"
            always = f"Yes, and don't ask again for {host} in this session"
    elif call.tool == "run_code":
        # The program is what the person decides on: shown as it will run.
        view.text = str(call.arguments.get("code", ""))
    elif call.tool == "write_stdin":
        # Each text typed into a background command is the person's to judge:
        # a rule for the tool would let every later line through unread.
        view.text = json.dumps(call.arguments, indent=2, default=str)
    else:
        shows = self._shows.get(call.tool)
        named = shows(call.arguments) if shows is not None else None
        if named is not None:
            # The arguments only name what would run. The person is shown
            # the thing itself, and the tool is held to what was shown.
            self.record(call_id).shown = named
        view.text = named or json.dumps(call.arguments, indent=2, default=str)
        # Read to judge the call: what it is about is not cut to a line.
        view.title = render.tool_title(call.tool, view.raw_input, whole=True)
        rule = call.tool
        always = f"Yes, and don't ask again for {render.display_name(call.tool)} in this session"
    if _EVERY_TIME & call.tags:
        rule = always = None
    if not self.lasting or (call.tool in FILE_TOOLS and not self.lasting_edits):
        always = None  # the administrator's settings: every call is asked for

    options = [PermissionOption("allow_once", "allow_once", "Yes")]
    # A rule that says "ask" means ask every time: no shortcut around it.
    if always is not None and decision.by != "rule":
        options.append(PermissionOption("allow_always", "allow_always", always))
    options.append(
        PermissionOption("reject_once", "reject_once", "No, and tell the agent what to do instead")
    )
    return PermissionRequest(view=view, options=options, reason=decision.reason, rule=rule), ""


def _would_allow(self: PermissionGate, rule: str, command: str) -> bool:
    """Whether ``rule``, saved for the session, would let ``command`` run unasked."""
    try:
        saved = PermissionRules.from_settings({"allow": [rule]}, root=self.cwd)
    except (ValueError, TypeError):
        return False
    reading = _read(command, self.language)
    return self._bash_allow(_Views.of(saved, self.cwd), reading) is not None


def _screened(self: PermissionGate, result: str, pattern: str) -> str:
    """A ``grep`` result without the lines of files that are not for the agent to read.

    The tool searches a tree. A ``Read`` rule names files in it, and the
    stored sign-ins may be in it: the tree is then the person's home folder,
    or holds the Locus Code home. What is returned depends only on the lines
    that may be shown: a search whose every hit was in a protected file reads
    exactly like a search with no hit at all, so searching cannot be used to
    learn what such a file holds one pattern at a time.
    """
    ruled = self._views.limits_read
    places = signins.Places.now() if signins.held_by(self.cwd) else None
    if not ruled and places is None:
        return result
    hidden: dict[str, bool] = {}
    kept: list[str] = []
    shown = 0
    for line in result.split("\n"):
        found = _GREP_LINE.match(line)
        if found is None:
            kept.append(line)
            continue
        name = found.group(1)
        if name not in hidden:
            limit = self._path_match(self._views.limit_paths, "read", name) if ruled else None
            hidden[name] = limit is not None or (
                places is not None and places.which(self.cwd / name) is not None
            )
        if not hidden[name]:
            kept.append(line)
            shown += 1
    if any(hidden.values()) and not shown:
        kept = [line for line in kept if line.startswith("... more matches")]
        kept = kept or [f"no matches for {pattern}"]
    if not ruled:
        return "\n".join(kept)
    return "\n".join(
        line + GREP_NOTE if line.startswith("no matches for ") else line for line in kept
    )


def _planned(self: PermissionGate, call: Pending) -> tuple[list[Diff], str | None]:
    """The change a file tool would make, or why it would be refused."""
    if self.harness is None:
        return [], None
    from locus.harness.tools import PLANNERS

    planner = PLANNERS.get(call.tool)
    if planner is None:
        return [], None
    try:
        plan = planner(self.harness.context, **call.arguments)
    except TypeError as exc:
        return [], f"Error: {call.tool} was called with the wrong arguments: {exc}"
    except Exception as exc:
        return [], f"Error: {exc}"
    if isinstance(plan, str):
        return [], plan
    return [Diff(path=str(c.path), old=c.before, new=c.after or "") for c in plan.changes], None
