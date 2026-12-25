# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The never-run list holds behind every wrapper, and a line too long to read asks.

A program such as ``nice`` or ``timeout`` runs the command given as its
arguments. The gate takes the wrapper off and judges the command behind it
against the never-run list, whether or not the two readings of the line
agree. A line too long to be read at all is put to the person in every mode,
the one that takes the questions away included: nothing has checked it.

Nothing here reaches a shell: the tests assert on the decision.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import RecordingHost
from locus_code.engine import shellguard
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.shellguard.reading import WRAPPERS
from locus_code.engine.views import BYPASS

#: A line the never-run list holds. It is only ever weighed here, never run.
FLOOR_LINE = "git reset --hard"


async def make(project: Path, mode: str) -> Session:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    # The gate is asked directly: the mode is set on it without the dialog
    # that turns the bypass mode on for a person.
    session.gate.mode = mode
    return session


def decide(session: Session, tool: str, **args: str) -> tuple[str, str]:
    """What the gate decides for the call, as the SDK labels it. Never run."""
    action = session.harness.specs[tool](tool, args)
    decision = session.gate.decide(
        Pending(
            tool=tool,
            arguments=args,
            kind=str(action.kind),
            tags=frozenset(action.tags),
            asset=str(action.asset),
        )
    )
    return decision.outcome, decision.by


@pytest.mark.parametrize("mode", ["default", "auto", BYPASS])
async def test_the_never_run_list_holds_behind_every_wrapper(project: Path, mode: str) -> None:
    session = await make(project, mode)
    assert decide(session, "bash", command=FLOOR_LINE) == ("deny", "floor")
    for wrapper in sorted(WRAPPERS):
        line = f"{wrapper} {FLOOR_LINE}"
        assert decide(session, "bash", command=line) == ("deny", "floor"), line
        assert decide(session, "write_stdin", handle="sh1", text=line + "\n") == (
            "deny",
            "floor",
        ), line
    await session.close()


async def test_a_wrapper_in_front_of_an_ordinary_command_is_decided_as_before(
    project: Path,
) -> None:
    session = await make(project, "default")
    assert decide(session, "bash", command="nice make all") == ("ask", "mode")
    assert decide(session, "bash", command="timeout 5 git status") == ("ask", "mode")
    session.gate.mode = "auto"
    assert decide(session, "bash", command="nice make all") == ("allow", "mode")
    await session.close()


@pytest.mark.parametrize("mode", ["default", "accept-edits", "auto", BYPASS])
async def test_a_line_too_long_to_read_asks_in_every_mode(project: Path, mode: str) -> None:
    session = await make(project, mode)
    long_line = "echo " + "a" * (shellguard.MAX_LINE + 1)
    assert decide(session, "bash", command=long_line) == ("ask", "guard")
    assert decide(session, "write_stdin", handle="sh1", text=long_line + "\n") == (
        "ask",
        "guard",
    )
    await session.close()


async def test_plan_mode_refuses_a_line_too_long_to_read(project: Path) -> None:
    session = await make(project, "plan")
    long_line = "echo " + "a" * (shellguard.MAX_LINE + 1)
    assert decide(session, "bash", command=long_line) == ("deny", "plan")
    await session.close()
