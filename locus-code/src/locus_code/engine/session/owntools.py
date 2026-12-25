# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The session's own tools that change something lasting, each behind the gate.

``remember`` keeps a note and ``task`` starts a subagent. Most calls of
either are the agent's own bookkeeping and are weighed like a read. Two are
not: a note kept for every project, and a subagent that is given a worktree
of its own. How the gate reads a call of each is said here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from locus.harness import KIND_EXEC, KIND_READ

from locus_code.engine.permissions import KIND_NOTE

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.permissions import PermissionGate


def _makes_worktree(arguments: dict[str, Any]) -> bool:
    """Whether a call of ``task`` would add a worktree and a branch to the repository."""
    wanted = str(arguments.get("isolation") or "").strip().lower()
    return wanted == "worktree" and not arguments.get("task_id")


def _task_kind(arguments: dict[str, Any]) -> str:
    """A subagent's own calls are each decided when it makes them, so starting one
    is weighed like a read. One that is given a worktree changes the repository
    first, like ``enter_worktree``: that is decided before anything is made.
    """
    return KIND_EXEC if _makes_worktree(arguments) else KIND_READ


def _task_asset(arguments: dict[str, Any]) -> str:
    label = str(arguments.get("description") or arguments.get("subagent_type") or "")
    if _makes_worktree(arguments):
        return f"git worktree add (a subagent: {label})"
    return f"a subagent: {label}"


def gated_task(gate: PermissionGate, task: Tool) -> Tool:
    """The ``task`` tool behind ``gate``."""
    return gate.guard(task, kind=_task_kind, asset=_task_asset)


def _note_kind(arguments: dict[str, Any]) -> str:
    """A note for this project is the agent's own record of it and is weighed like a
    read. A note for the person is read by every later session in every project,
    so the person is asked about it and shown the note.
    """
    return KIND_NOTE if arguments.get("scope") == "user" else KIND_READ


def _note_asset(arguments: dict[str, Any]) -> str:
    scope = "user" if arguments.get("scope") == "user" else "project"
    return f"{scope} note {arguments.get('title') or ''}".strip()


def gated_notes(gate: PermissionGate, tools: list[Tool]) -> list[Tool]:
    """The note tools, with ``remember`` behind ``gate``."""
    return [
        gate.guard(tool, kind=_note_kind, asset=_note_asset) if tool.name == "remember" else tool
        for tool in tools
    ]
