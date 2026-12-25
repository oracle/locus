# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate of a subagent's worktree follows the session's, also after it was made.

A subagent in a worktree of its own is decided by a gate that follows the
session's gate. When the session's rules change while the subagent works (the
folder was trusted, the session moved and took the restrictions of another
folder), the subagent's calls are weighed against the rules as they are now,
read from its own folder. The same holds for the sandbox, the shell language
and whether an answer may last.
"""

from __future__ import annotations

from pathlib import Path

from locus.harness import KIND_EXEC, KIND_WRITE

from conftest import RecordingHost
from locus_code.engine import shells
from locus_code.engine.permissions import Pending, rules_from_settings
from locus_code.engine.session import Session


def outcome(gate: object, tool: str, kind: str, **args: str) -> tuple[str, str]:
    decision = gate.decide(Pending(tool, args, kind))  # type: ignore[attr-defined]
    return decision.outcome, decision.by


async def test_a_rule_the_session_gains_reaches_the_gate_of_a_worktree(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    side = project / "side"
    side.mkdir()
    follower = session.gate.follower(side, rules_from_settings({}, side, []))
    assert outcome(follower, "bash", KIND_EXEC, command="make held") == ("ask", "mode")
    assert outcome(follower, "write", KIND_WRITE, path="kept/x.txt", content="x") == (
        "ask",
        "mode",
    )

    restricted = {"deny": ["Bash(make held:*)", "Write(kept/**)"], "ask": ["Bash(make asked:*)"]}
    session.gate.rules = rules_from_settings(restricted, project, [])

    assert outcome(session.gate, "bash", KIND_EXEC, command="make held") == ("deny", "rule")
    assert outcome(follower, "bash", KIND_EXEC, command="make held") == ("deny", "rule")
    assert outcome(follower, "bash", KIND_EXEC, command="make asked") == ("ask", "rule")
    # A path in a rule is read from the subagent's own folder.
    assert outcome(follower, "write", KIND_WRITE, path="kept/x.txt", content="x") == (
        "deny",
        "rule",
    )
    assert outcome(follower, "write", KIND_WRITE, path=str(project / "kept" / "x.txt")) == (
        "ask",
        "mode",
    )
    await session.close()


async def test_what_else_the_session_sets_on_its_gate_reaches_it_too(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    follower = session.gate.follower(project, rules_from_settings({}, project, []))
    assert follower.lasting and follower.lasting_edits

    session.gate.lasting = False
    session.gate.lasting_edits = False
    session.gate.language = shells.POWERSHELL

    assert not follower.lasting and not follower.lasting_edits
    assert follower.language == shells.POWERSHELL
    assert follower.box is session.gate.box
    await session.close()
