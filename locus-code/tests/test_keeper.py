# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Notes kept without being asked: the pass behind the conversation, and the tidy-up."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import keeper
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings

SQUASH = {
    "title": "No squash merges",
    "about": "How pull requests are merged in this repository",
    "note": "The user said on 2026-12-18 that this repository never squashes: merge commits only.",
    "scope": "project",
}
SHORT = {
    "title": "Short answers",
    "about": "How the user likes replies",
    "note": "Lead with the result, then the detail.",
    "scope": "user",
}


class Seen:
    def __init__(self) -> None:
        #: What the pass was asked on each look.
        self.looks: list[str] = []
        #: What the agent was sent on each call.
        self.agent: list[str] = []


def scripted(monkeypatch: pytest.MonkeyPatch, found: list[Any]) -> Seen:
    """Script the agent to answer "ok" and the notes pass to find ``found``, look by look."""
    seen = Seen()

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        messages = self.received_messages[-1]
        system = next((m.content or "" for m in messages if m.role == "system"), "")
        if system.startswith("You decide what an AI coding agent should remember"):
            seen.looks.append(str(messages[-1].content or ""))
            reply = found[min(len(seen.looks), len(found)) - 1]
            return text(reply if isinstance(reply, str) else json.dumps({"notes": reply}))
        seen.agent.append(prompt)
        return text("ok")

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


async def opened(project: Path, **memory: Any) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.create(
        cwd=project, host=host, model="demo:coder", settings=Settings(memory=memory)
    )
    return session, host


async def looked(session: Session) -> None:
    """Wait for the look that was started behind the last turn."""
    if session._keeping is not None:
        await session._keeping


def titles(host: RecordingHost) -> list[str]:
    return [title for _, title, _ in host.notices]


# ------------------------------------------------------------ the reply --


def test_the_notes_are_read_from_the_reply() -> None:
    (note,) = keeper.read_notes(json.dumps({"notes": [SQUASH]}))
    assert note == keeper.Proposed(**SQUASH)
    fenced = "Here:\n```json\n" + json.dumps({"notes": [SHORT]}) + "\n```"
    assert keeper.read_notes(fenced)[0].scope == "user"
    assert keeper.read_notes('{"notes": []}') == []
    odd = {"notes": [{"title": "x"}, "words", {"title": " ", "note": "y"}, {**SQUASH, "scope": 7}]}
    (kept,) = keeper.read_notes(json.dumps(odd))
    assert kept.scope == "project", "an unknown scope is the project's"
    many = {"notes": [{**SQUASH, "title": f"Note {n}"} for n in range(9)]}
    assert len(keeper.read_notes(json.dumps(many))) == keeper.MOST


@pytest.mark.parametrize("answer", ["Nothing to keep.", "{not json}", '{"notes": "none"}', "[]"])
def test_a_reply_without_a_list_is_an_error(answer: str) -> None:
    with pytest.raises(keeper.KeeperError):
        keeper.read_notes(answer)


def test_the_settings_choose_when_and_with_which_model() -> None:
    assert keeper.enabled(Settings())
    assert not keeper.enabled(Settings(memory={"extract": False}))
    assert not keeper.enabled(Settings(memory={"enabled": False}))
    assert keeper.every(Settings()) == keeper.EVERY
    assert keeper.every(Settings(memory={"every": 2})) == 2
    assert keeper.every(Settings(memory={"every": 0})) == 1
    assert keeper.every(Settings(memory={"every": "often"})) == keeper.EVERY
    assert keeper.model_name(Settings(), "demo:coder") == "demo:coder"
    assert keeper.model_name(Settings(memory={"model": "demo:small"}), "demo:coder") == "demo:small"


# ---------------------------------------------------------- the session --


async def test_every_few_turns_the_conversation_is_looked_through_and_a_note_is_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    seen = scripted(monkeypatch, [[SQUASH], []])
    session, host = await opened(project, every=2)
    assert session.memory is not None

    await session.prompt(say("we never squash on this repo, merge commits only"))
    await looked(session)
    assert not seen.looks, "one turn is not enough to look"

    await session.prompt(say("now fix the parser"))
    await looked(session)

    assert len(seen.looks) == 1
    assert "we never squash on this repo" in seen.looks[0]
    assert "<notes>\n(no notes yet)\n</notes>" in seen.looks[0]
    (note,) = session.memory.notes()
    assert (note.title, note.scope) == ("No squash merges", "project")
    assert "merge commits only" in note.body
    assert ("info", "Kept 1 note for later sessions") in [n[:2] for n in host.notices]

    await session.prompt(say("go on"))
    assert "A separate pass over this conversation saved notes" in seen.agent[-1]
    assert "No squash merges (project)" in seen.agent[-1]
    await looked(session)
    assert len(seen.looks) == 1, "the next look waits for two more turns"

    await session.prompt(say("and the tests"))
    await looked(session)
    assert len(seen.looks) == 2
    assert "we never squash on this repo" not in seen.looks[1], "a look reads what is new"
    assert "- [project] No squash merges: How pull requests are merged" in seen.looks[1]
    assert len(session.memory.notes()) == 1
    await session.close()


async def test_a_credential_the_pass_names_is_not_saved(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = {**SQUASH, "title": "Deploy key", "note": "api_key = " + "abcd1234" + "efgh5678"}
    scripted(monkeypatch, [[secret, SHORT]])
    session, host = await opened(project, every=1)
    assert session.memory is not None

    await session.prompt(say("deploy it"))
    await looked(session)

    assert [note.title for note in session.memory.notes()] == ["Short answers"]
    assert "Kept 1 note for later sessions" in titles(host)
    await session.close()


async def test_a_look_that_fails_behind_the_person_says_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, ["I could not decide."])
    session, host = await opened(project, every=1)
    assert session.memory is not None

    result = await session.prompt(say("hello"))
    await looked(session)

    assert result.error is None and len(seen.looks) == 1
    assert session.memory.notes() == []
    assert not [n for n in host.notices if n[0] != "info"]
    await session.close()


async def test_the_pass_can_be_turned_off(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = scripted(monkeypatch, [[SQUASH]])
    session, _ = await opened(project, every=1, extract=False)

    await session.prompt(say("we never squash"))
    await looked(session)

    assert not seen.looks and session._keeping is None
    await session.close()


async def test_memory_save_looks_now_and_says_what_it_found(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [[SHORT], [], "no list here"])
    session, host = await opened(project)
    assert session.memory is not None
    await session.prompt(say("lead with the result when you answer me"))

    await session.prompt(say("/memory save"))
    assert len(seen.looks) == 1
    assert [(n.title, n.scope) for n in session.memory.notes()] == [("Short answers", "user")]
    assert "Kept 1 note for later sessions" in titles(host)

    await session.prompt(say("thanks"))
    await session.prompt(say("/memory save"))
    assert len(seen.looks) == 2
    assert "lead with the result" not in seen.looks[1]
    assert "Nothing new worth keeping" in titles(host)

    await session.prompt(say("more"))
    await session.prompt(say("/memory save"))
    assert ("warning", "The conversation was not looked through") in [n[:2] for n in host.notices]

    await session.prompt(say("/memory sideways"))
    assert "/memory sideways is not a thing" in titles(host)
    await session.close()


async def test_memory_tidy_is_work_for_the_agent(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [[]])
    session, _ = await opened(project)

    result = await session.prompt(say("/memory tidy and drop anything about the old CI"))

    assert result.text == "ok"
    assert seen.agent[-1].startswith("Go through the notes kept between sessions")
    assert "and drop anything about the old CI" in seen.agent[-1]
    assert "$ARGUMENTS" not in seen.agent[-1]
    await session.close()


async def test_with_memory_off_there_is_nothing_to_save_or_tidy(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [[SQUASH]])
    session, host = await opened(project, enabled=False)

    await session.prompt(say("/memory save"))
    await session.prompt(say("/memory tidy"))

    assert titles(host).count("Memory is off") == 2
    assert not seen.looks and not seen.agent
    await session.close()


async def test_compacting_looks_first_at_what_the_summary_would_leave_out(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [[SQUASH]])
    session, _ = await opened(project)
    assert session.memory is not None
    await session.prompt(say("we never squash on this repo"))

    await session.prompt(say("/compact"))

    assert len(seen.looks) == 1 and "we never squash on this repo" in seen.looks[0]
    assert [note.title for note in session.memory.notes()] == ["No squash merges"]
    await asyncio.sleep(0)
    await session.close()
