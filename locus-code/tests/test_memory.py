# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Notes kept from one session to the next."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import RecordingHost, git_init, say, shown
from locus_code.engine import memory as memory_mod
from locus_code.engine.session import Session


def tools_for(project: Path) -> tuple[memory_mod.Memory, dict[str, object]]:
    memory = memory_mod.Memory(project)
    return memory, {tool.name: tool.fn for tool in memory_mod.make_tools(memory)}


async def test_a_note_is_saved_read_replaced_and_deleted(project: Path, home: Path) -> None:
    memory, tools = tools_for(project)

    saved = await tools["remember"](  # type: ignore[operator]
        "Blog guidelines", "Where the blog rules live", "The wiki space BLOG, page Guidelines."
    )
    (note,) = memory.notes()
    assert note.path.parent.parent == home / "memory" and note.path.name == "blog-guidelines.md"
    assert 'Saved "Blog guidelines" (project)' in saved and str(note.path) in saved

    read = await tools["recall"]("blog guidelines")  # type: ignore[operator]
    assert read.startswith("Blog guidelines (project, saved ")
    assert "Where the blog rules live" in read and "page Guidelines." in read

    await tools["remember"]("Blog guidelines", "Where the blog rules live", "Moved to space PR.")  # type: ignore[operator]
    (note,) = memory.notes()
    assert note.body == "Moved to space PR.", "the same title is the same note"

    assert await tools["forget"]("Blog guidelines") == 'Deleted "Blog guidelines" (project).'  # type: ignore[operator]
    assert memory.notes() == []
    assert (await tools["recall"]("Blog guidelines")).startswith("Error: there is no note")  # type: ignore[operator]
    assert await tools["recall"]() == "There are no notes yet."  # type: ignore[operator]


async def test_a_note_about_the_person_comes_along_to_every_project(
    project: Path, tmp_path: Path, home: Path
) -> None:
    _, tools = tools_for(project)
    await tools["remember"]("Short answers", "How I like replies", "Lead with the result.", "user")  # type: ignore[operator]
    await tools["remember"]("Build", "How to build this", "make all")  # type: ignore[operator]

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    other = memory_mod.Memory(elsewhere)
    assert [(n.scope, n.title) for n in other.notes()] == [("user", "Short answers")]
    assert other.index() == "- [user] Short answers: How I like replies"
    assert (home / "memory" / "user" / "short-answers.md").is_file()


async def test_what_should_not_be_a_note_is_refused_in_words(project: Path) -> None:
    memory, tools = tools_for(project)
    remember = tools["remember"]

    assert "scope is" in await remember("A", "b", "c", "team")  # type: ignore[operator]
    assert "needs a title" in await remember("", "b", "c")  # type: ignore[operator]
    assert "the most is 8,000" in await remember("A", "b", "x" * 9_000)  # type: ignore[operator]
    # Made-up values, written in parts so that this file holds nothing that reads like one.
    for secret in ("api_key = " + "abcd1234" + "efgh5678", "-----BEGIN RSA " + "PRIVATE KEY-----"):
        refused = await remember("Keys", "the key", f"Use {secret} to sign in.")  # type: ignore[operator]
        assert "reads like a credential" in refused and "Nothing was saved" in refused
    where = await remember("Keys", "where the key is kept", "The key is in the team vault.")  # type: ignore[operator]
    assert where.startswith('Saved "Keys"'), "where a secret lives is not the secret"
    assert [n.title for n in memory.notes()] == ["Keys"]


async def test_a_session_starts_with_the_notes_it_has(project: Path, home: Path) -> None:
    git_init(project)
    (project / "src").mkdir(exist_ok=True)
    memory_mod.Memory(project).save("Build", "How to build this", "make all", "project")

    host = RecordingHost()
    session = await Session.create(cwd=project / "src", host=host, model="demo:coder")
    assert "# Memory" in session.system_prompt
    assert "- [project] Build: How to build this" in session.system_prompt, (
        "a folder inside the project has the project's notes"
    )
    assert set(memory_mod.NAMES) <= set(session.status()["tools"])
    assert {"memory", "remember"} <= {c.name for c in session.command_infos()}

    # A note saved now is listed from the next session on: the instructions
    # do not change under a conversation.
    before = session.system_prompt
    assert session.memory is not None
    session.memory.save("Deploy", "How to deploy", "make deploy", "project")
    await session.set_model("demo:coder")
    assert session.system_prompt == before

    await session.prompt(say("/memory"))
    severity, title, text = host.notices[-1]
    assert (severity, title) == ("info", "Memory: 2 notes")
    assert text.startswith("Build (project); Deploy (project). Kept in ")
    assert shown(home / "memory" / "user") in text
    await session.close()

    later = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert "- [project] Deploy: How to deploy" in later.system_prompt
    await later.close()


async def test_a_session_with_no_notes_says_so_and_can_be_told_to_keep_one(
    project: Path,
) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert "There are no notes yet." in session.system_prompt
    asked = session.commands["remember"].expand("we deploy on Fridays")
    assert "remember tool" in asked and asked.endswith("we deploy on Fridays")
    await session.close()


async def test_remember_has_the_agent_keep_the_note_it_was_given(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine.demo_model import DemoModel

    sent: list[str] = []
    steps = [
        tool_call(
            "remember",
            call_id="m1",
            arguments={
                "title": "Deploy day",
                "about": "When this team deploys",
                "note": "We deploy on Fridays.",
                "scope": "project",
            },
        ),
        text("Saved the deploy day."),
    ]

    def script(
        self: object, request: object, prompt: str, results: list[str], offered: set[str]
    ) -> object:
        sent.append(prompt)
        return steps[min(len(results), 1)]

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/remember we deploy on Fridays"))

    assert sent[0].startswith("Keep what follows for later sessions, with the remember tool")
    assert sent[0].endswith("we deploy on Fridays")
    assert session.memory is not None
    assert [(n.scope, n.title) for n in session.memory.notes()] == [("project", "Deploy day")]
    assert host.text == "Saved the deploy day."
    await session.prompt(say("/memory"))
    assert host.notices[-1][1] == "Memory: 1 note"
    assert host.notices[-1][2].startswith("Deploy day (project). Kept in ")
    await session.close()


async def test_the_settings_can_turn_memory_off(project: Path, home: Path) -> None:
    (home / "settings.json").write_text(json.dumps({"memory": False}))
    memory_mod.Memory(project).save("Build", "How to build this", "make all", "project")

    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "# Memory" not in session.system_prompt and "make all" not in session.system_prompt
    assert not set(memory_mod.NAMES) & set(session.status()["tools"])

    await session.prompt(say("/memory"))
    assert host.notices[-1][1] == "Memory is off"
    await session.close()
