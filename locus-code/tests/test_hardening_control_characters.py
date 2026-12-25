# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A person is never shown less of a command than the shell receives.

A terminal does not draw a control character as it is written: a carriage
return puts what follows over what came before. The engine refuses a command
that holds one, asks about text typed into a background command that holds
one, and marks such characters in every description of a call it sends.
The lines here are ``echo``, and nothing reaches a shell.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import render
from locus_code.engine.acp_agent import AcpHost
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.views import BYPASS, PermissionOption, PermissionRequest
from locus_code.engine.workspace import Workspace

#: Two harmless commands with a carriage return between them.
OVERWRITTEN = "echo one\recho two"


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


async def make(project: Path, mode: str = "default", host: RecordingHost | None = None) -> Session:
    session = await Session.create(cwd=project, host=host or RecordingHost(), model="demo:coder")
    session.gate.mode = mode
    return session


def decide(session: Session, tool: str, **args: Any) -> tuple[str, str, str]:
    """What the gate decides for the call, and why. Never run."""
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
    return decision.outcome, decision.by, decision.reason


@pytest.fixture
def no_shell(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail the test if a command reaches the shell."""
    ran: list[str] = []

    def run(self: Workspace, command: str, **_: Any) -> Any:
        ran.append(command)
        raise AssertionError(f"a command reached the shell: {command}")

    monkeypatch.setattr(Workspace, "start_background", run)
    monkeypatch.setattr(Workspace, "exec", run)
    return ran


# ------------------------------------------------------------ the decision --


@pytest.mark.parametrize("mode", ["default", "accept-edits", "auto", BYPASS])
@pytest.mark.parametrize(
    ("command", "named"),
    [
        (OVERWRITTEN, "carriage return"),
        ("echo one\x1b[2Kecho two", "escape"),
        ("echo one\x08\x08\x08two", "backspace"),
        ("echo one\x9b2Ktwo", "U+009B"),
        ("echo one \u202e two", "U+202E"),
    ],
)
async def test_a_command_holding_a_character_a_terminal_does_not_show_is_refused(
    project: Path, mode: str, command: str, named: str
) -> None:
    session = await make(project, mode)

    outcome, by, reason = decide(session, "bash", command=command)

    assert (outcome, by) == ("deny", "guard")
    assert named in reason
    await session.close()


@pytest.mark.parametrize("mode", ["default", "auto"])
async def test_tabs_newlines_and_windows_line_ends_are_ordinary(project: Path, mode: str) -> None:
    session = await make(project, mode)

    plain = decide(session, "bash", command="echo one\n\techo two\n")[:2]
    windows = decide(session, "bash", command="echo one\r\n\techo two\r\n")[:2]

    assert plain[1] != "guard" and windows[1] != "guard"
    assert windows[0] != "deny"
    await session.close()


async def test_the_refusal_says_how_to_write_the_command_and_asks_nobody(
    project: Path, no_shell: list[str]
) -> None:
    host = RecordingHost()
    session = await make(project, host=host)

    await session.prompt(call("bash", command=OVERWRITTEN))

    assert no_shell == [] and host.requests == []
    state = await session.agent.get_state(session.id)
    refusal = next(str(m.content) for m in state.messages if m.role.value == "tool")
    assert refusal.startswith(
        "Refused: the command holds characters a terminal does not show as written "
        "(carriage return)"
    )
    assert "printf" in refusal, "the model is told how to get the character without writing it"
    await session.close()


@pytest.mark.parametrize("mode", ["default", "auto", BYPASS])
async def test_typed_text_holding_such_a_character_is_asked_about_in_every_mode(
    project: Path, mode: str
) -> None:
    session = await make(project, mode)

    outcome, by, reason = decide(session, "write_stdin", handle="sh1", text=OVERWRITTEN + "\n")

    assert (outcome, by) == ("ask", "guard")
    assert "carriage return" in reason
    await session.close()


# --------------------------------------------------- what the engine sends --


def test_control_characters_are_marked_and_nothing_is_dropped() -> None:
    assert render.marked("a\rb\x1b[0m\x7f\x00") == "a\u240db\u241b[0m\u2421\u2400"
    assert render.marked("one\r\ntwo\tend\n") == "one\u240d\ntwo\tend\n"
    assert render.marked("x\x9b\u202ey") == "x<U+009B><U+202E>y"
    assert render.marked("plain text, as it is") == "plain text, as it is"


def test_a_title_keeps_what_a_carriage_return_would_hide() -> None:
    title = render.tool_title("bash", {"command": OVERWRITTEN})

    assert title == "Bash(echo one\u240decho two)"


class _Conn:
    """An ACP connection that keeps what it is sent and approves once."""

    def __init__(self) -> None:
        self.asked: list[Any] = []
        self.updates: list[Any] = []

    async def request_permission(self, session_id: str, tool_call: Any, options: Any) -> Any:
        self.asked.append(tool_call)

        class Outcome:
            outcome = "selected"
            option_id = "allow_once"

        class Response:
            outcome = Outcome()
            field_meta = None

        return Response()

    async def session_update(self, session_id: str, update: Any) -> None:
        self.updates.append(update)


async def test_the_dialog_is_sent_the_command_with_the_characters_marked(project: Path) -> None:
    conn = _Conn()
    host = AcpHost(conn, "s1", can_ask=True, owner=None)  # type: ignore[arg-type]
    view = render.view_for("c1", "bash", {"command": OVERWRITTEN}, str(project))
    view.text = OVERWRITTEN
    request = PermissionRequest(
        view=view, options=[PermissionOption("allow_once", "allow_once", "Yes")]
    )

    await host.permission(request)

    (sent,) = conn.asked
    assert sent.raw_input == {"command": "echo one\u240decho two"}
    assert sent.title == "Bash(echo one\u240decho two)"
    assert [block.content.text for block in sent.content] == ["echo one\u240decho two"]
    assert view.raw_input == {"command": OVERWRITTEN}, "the engine's own copy is as it will run"


async def test_a_call_is_announced_with_the_characters_marked(project: Path) -> None:
    conn = _Conn()
    host = AcpHost(conn, "s1", can_ask=True, owner=None)  # type: ignore[arg-type]
    arguments = {"handle": "sh1", "lines": ["one\rtwo"], "close": False}
    view = render.view_for("c1", "some_tool", arguments, str(project))

    await host.tool(view, started=True)

    (sent,) = conn.updates
    assert sent.raw_input == {"handle": "sh1", "lines": ["one\u240dtwo"], "close": False}
    assert "\r" not in sent.title
