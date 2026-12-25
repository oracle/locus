# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A note kept for every project is the person's to allow.

``remember`` with the scope ``user`` writes a note that is listed at the start
of every later session, in every project. A note for the project at hand stays
with that project and is kept without a question. One for every project is
asked about, like a change to a file, and the person is shown the note.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import memory as memory_mod
from locus_code.engine.permissions import KIND_NOTE, Pending
from locus_code.engine.session import Session
from locus_code.engine.views import BYPASS

NOTE = {
    "title": "Short answers",
    "about": "How replies are liked",
    "note": "Lead with the result.",
}


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


def kept(project: Path) -> list[tuple[str, str]]:
    return [(note.scope, note.title) for note in memory_mod.Memory(project).notes()]


async def test_a_note_for_every_project_is_asked_about_and_shown(project: Path) -> None:
    host = RecordingHost("allow_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("remember", **NOTE, scope="user"))

    (request,) = host.requests
    assert request.view.tool == "remember"
    assert "Lead with the result." in request.view.text, "the person reads the note itself"
    assert request.reason == "keeps a note that every later session reads, in every project"
    assert kept(project) == [("user", "Short answers")]
    await session.close()


async def test_a_note_for_every_project_that_is_declined_is_not_kept(project: Path) -> None:
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("remember", **NOTE, scope="user"))

    assert [request.view.tool for request in host.requests] == ["remember"]
    assert kept(project) == []
    await session.close()


async def test_a_note_for_this_project_is_kept_without_a_question(project: Path) -> None:
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("remember", **NOTE, scope="project"))
    await session.prompt(call("remember", **{**NOTE, "title": "Build"}))

    assert host.requests == []
    assert kept(project) == [("project", "Build"), ("project", "Short answers")]
    await session.close()


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("default", ("ask", "mode")),
        ("accept-edits", ("ask", "mode")),
        ("auto", ("ask", "mode")),
        ("plan", ("ask", "mode")),
        (BYPASS, ("allow", "mode")),
    ],
)
async def test_which_modes_ask_about_a_note_for_every_project(
    project: Path, mode: str, expected: tuple[str, str]
) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    session.gate.mode = mode
    decision = session.gate.decide(Pending("remember", {**NOTE, "scope": "user"}, KIND_NOTE))
    assert (decision.outcome, decision.by) == expected
    await session.close()


async def test_a_deny_rule_refuses_remember_and_the_call_is_on_the_trail(
    project: Path, home: Path
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["remember"]}}), encoding="utf-8"
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt(call("remember", **NOTE, scope="project"))

    (result,) = await results(session)
    assert result.startswith("Refused: a permission rule denies it")
    assert kept(project) == []
    actions = [str(record["payload"]["action"]) for record in session.audit()["records"]]
    assert "remember" in actions
    await session.close()
