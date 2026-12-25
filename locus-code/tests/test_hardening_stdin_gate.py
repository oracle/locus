# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Text written to a background command is a command line to the gate.

``write_stdin`` types into whatever reads the input of a background command,
and that may be a shell. The gate reads the text the way it reads a line
given to ``bash``: the never-run list, and the person's deny, ask and allow
rules for commands. Nothing here reaches a shell: the tests assert on the
decision, and the lines are ``echo`` and ``true``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.views import BYPASS
from locus_code.engine.workspace import Workspace

#: A line the never-run list holds. It is only ever weighed here, never run.
FLOOR_LINE = "git reset --hard"


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


def settings(project: Path, **data: Any) -> None:
    directory = project / ".locus"
    directory.mkdir(exist_ok=True)
    (directory / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    trust(project)


async def make(project: Path, mode: str = "default", host: RecordingHost | None = None) -> Session:
    session = await Session.create(cwd=project, host=host or RecordingHost(), model="demo:coder")
    # The gate is asked directly: the mode is set on it without the dialog
    # that turns the bypass mode on for a person.
    session.gate.mode = mode
    return session


def decide(session: Session, tool: str, **args: Any) -> tuple[str, str]:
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


def typed(session: Session, text: str) -> tuple[str, str]:
    return decide(session, "write_stdin", handle="sh1", text=text)


@pytest.mark.parametrize("mode", ["default", "accept-edits", "auto", BYPASS])
async def test_a_typed_line_is_held_to_the_never_run_list(project: Path, mode: str) -> None:
    session = await make(project, mode)

    assert decide(session, "bash", command=FLOOR_LINE) == ("deny", "floor")
    assert typed(session, FLOOR_LINE + "\n") == ("deny", "floor")
    assert typed(session, "echo first\n" + FLOOR_LINE + "\n") == ("deny", "floor")
    await session.close()


@pytest.mark.parametrize("mode", ["auto", BYPASS])
async def test_a_deny_rule_for_commands_covers_a_typed_line(project: Path, mode: str) -> None:
    settings(project, permissions={"deny": ["Bash(echo forbidden:*)"]})
    session = await make(project, mode)

    assert decide(session, "bash", command="echo forbidden word") == ("deny", "rule")
    assert typed(session, "echo forbidden word\n") == ("deny", "rule")
    assert typed(session, "true\necho forbidden word\n") == ("deny", "rule")
    assert typed(session, "echo another word\n")[0] == "allow", "the rule names one command"
    await session.close()


@pytest.mark.parametrize("mode", ["auto", BYPASS])
async def test_a_rule_that_denies_every_command_denies_every_typed_line(
    project: Path, mode: str
) -> None:
    settings(project, permissions={"deny": ["Bash"]})
    session = await make(project, mode)

    assert typed(session, "true\n") == ("deny", "rule")
    await session.close()


@pytest.mark.parametrize("mode", ["auto", BYPASS])
async def test_an_ask_rule_for_commands_covers_a_typed_line(project: Path, mode: str) -> None:
    settings(project, permissions={"ask": ["Bash(echo careful:*)"]})
    session = await make(project, mode)

    assert decide(session, "bash", command="echo careful now") == ("ask", "rule")
    assert typed(session, "echo careful now\n") == ("ask", "rule")
    await session.close()


async def test_an_allow_rule_for_commands_covers_a_typed_line(project: Path) -> None:
    settings(project, permissions={"allow": ["Bash(echo:*)"]})
    session = await make(project)

    assert decide(session, "bash", command="echo hello") == ("allow", "rule")
    assert typed(session, "echo hello\n") == ("allow", "rule")
    assert typed(session, "true\n") == ("ask", "mode"), "no rule covers it: the mode asks"
    await session.close()


async def test_a_typed_line_is_never_weighed_as_a_read(project: Path) -> None:
    """``ls`` typed into another program's prompt is not ``ls``: it asks."""
    session = await make(project)

    assert decide(session, "bash", command="ls") == ("allow", "mode")
    assert typed(session, "ls\n") == ("ask", "mode")
    await session.close()


async def test_plan_mode_refuses_a_typed_line(project: Path) -> None:
    session = await make(project, "plan")

    assert typed(session, "echo hello\n") == ("deny", "plan")
    await session.close()


async def test_the_dialog_for_a_typed_line_offers_no_lasting_rule(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wrote: list[bytes] = []

    def write_background(self: Workspace, handle: str, data: bytes, close: bool = False) -> None:
        wrote.append(data)

    monkeypatch.setattr(Workspace, "write_background", write_background)
    # The host answers with "don't ask again", which must not be on offer.
    host = RecordingHost("allow_always")
    session = await make(project, host=host)

    await session.prompt(call("write_stdin", handle="sh1", text="echo hello\n"))

    (request,) = host.requests
    assert [option.kind for option in request.options] == ["allow_once", "reject_once"]
    assert request.rule is None
    assert session.gate.session_rules == []
    assert wrote == [], "an answer that was not offered approves nothing"
    await session.close()
