# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a line is fed is weighed like what it is handed as an argument.

A command that only reads runs without a question. A command handed the value
of a variable that may be private is asked for, because it may print that
value. The same holds when the variable names the file the command is fed
with ``<``.

Nothing here reaches a shell: the tests assert on the decision.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import RecordingHost
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session


def decide(session: Session, command: str) -> tuple[str, str]:
    """What the gate decides for the line, as the SDK labels it. Never run."""
    args = {"command": command}
    action = session.harness.specs["bash"]("bash", args)
    decision = session.gate.decide(
        Pending(
            tool="bash",
            arguments=args,
            kind=str(action.kind),
            tags=frozenset(action.tags),
            asset=str(action.asset),
        )
    )
    return decision.outcome, decision.by


@pytest.fixture
async def session(project: Path) -> Session:
    return await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")


@pytest.mark.skipif("sys.platform == 'win32'", reason="the POSIX reading of a line")
@pytest.mark.parametrize(
    "line",
    [
        'wc -l < "$EXAMPLE_TOKEN"',
        "wc -l < $EXAMPLE_TOKEN",
        'cat < "$EXAMPLE_TOKEN"',
    ],
)
async def test_a_line_fed_from_a_variable_that_may_be_private_is_asked_for(
    session: Session, line: str
) -> None:
    assert decide(session, line)[0] == "ask", line
    await session.close()


@pytest.mark.skipif("sys.platform == 'win32'", reason="the POSIX reading of a line")
@pytest.mark.parametrize("line", ["wc -l < README.md", "wc -l README.md", 'wc -l < "$HOME/x"'])
async def test_a_line_fed_from_a_plain_file_is_still_a_read(session: Session, line: str) -> None:
    assert decide(session, line)[0] == "allow", line
    await session.close()
