# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Skills as a person meets them: ``/skills`` lists them, ``/<name> [request]`` runs one."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say, shown
from locus_code.engine import commands, extras
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session, skilluse

RELEASE_NOTES = (
    "Write the release notes for a tag from the merged pull requests. Use when cutting a release."
)


def skill(root: Path, name: str, description: str = "Does one thing. Use it for that.") -> Path:
    """Writes a skill folder under ``root`` and returns its ``SKILL.md``."""
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "SKILL.md"
    path.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n\n1. Do it.\n",
        encoding="utf-8",
    )
    return path


def recorder(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every prompt the model is sent from now on; it answers ``ok`` to each."""
    sent: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent.append(prompt)
        return text("ok")

    monkeypatch.setattr(DemoModel, "_script", script)
    return sent


def listing(host: RecordingHost) -> tuple[str, list[str]]:
    """The title and the lines of the last ``/skills`` notice."""
    shown = [notice for notice in host.notices if notice[1].startswith(("Skills:", "No skills"))]
    severity, title, detail = shown[-1]
    assert severity == "info"
    return title, detail.splitlines()


def catalog(session: Session) -> str:
    """What the model was sent with its last call, as one text."""
    return "".join(m.content or "" for m in session.agent.model.received_messages[-1])


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        (RELEASE_NOTES, "Write the release notes for a tag from the merged pull requests."),
        ("No full stop at the end", "No full stop at the end"),
        ("Spread over\n  two lines. Then more.", "Spread over two lines."),
        ("Use e.g. a short one. Then more.", "Use e.g. a short one."),
        ("Reads v1.2 files. Then more.", "Reads v1.2 files."),
        ("word " * 40, ("word " * 19).strip() + "\u2026"),
    ],
)
def test_a_description_is_shown_as_its_first_sentence(description: str, expected: str) -> None:
    assert commands.first_sentence(description) == expected
    assert len(commands.first_sentence(description)) <= commands.SKILL_SENTENCE_CHARS


async def test_skills_lists_each_skill_with_where_it_comes_from(
    project: Path, home: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    skill(project / ".agents" / "skills", "db-migration", "Write a migration with its rollback.")
    skill(home / "skills", "runbook", "Follow the on-call runbook for an alert.")
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    turns = session.meta.turns

    result = await session.prompt(say("/skills"))

    assert result.stop_reason == "end_turn"
    assert sent == [] and session.meta.turns == turns, "the engine answers; no model is called"
    title, lines = listing(host)
    assert title == "Skills: 4"
    assert lines == [
        "db-migration (project, .agents/skills): Write a migration with its rollback.",
        "locus (built-in): Build, govern, test and run AI agents with Locus (`locus-sdk`), "
        "Oracle's Python agent SDK.",
        "release-notes (project, .locus/skills): Write the release notes for a tag from the "
        "merged pull requests.",
        f"runbook (user, {shown(home / 'skills')}): Follow the on-call runbook for an alert.",
        "/<name> [request] runs a skill. To add one: a folder with a SKILL.md in "
        ".locus/skills/<name>/, or /learn.",
    ]
    await session.close()


async def test_a_users_skill_folder_under_the_home_folder_is_shown_with_a_tilde(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill(home / "skills", "runbook")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home.parent))
    loaded = {str(s.name): s for s in extras.load_skills(project, [])}

    assert extras.skill_origin(loaded["runbook"], project) == "user, ~/home/skills"
    assert extras.skill_origin(loaded["locus"], project) == "built-in"


async def test_skills_says_so_when_there_are_none(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extras, "builtin_skills", lambda problems: [])
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/skills"))

    assert listing(host) == ("No skills", [skilluse.HOW_TO_ADD])
    assert "skills" in {c.name for c in session.command_infos()}, "the command is always offered"
    await session.close()


async def test_a_skill_folder_that_does_not_load_is_listed_with_the_reason(
    project: Path, host: RecordingHost
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    broken = project / ".locus" / "skills" / "half-a-skill"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("---\nname: half-a-skill\n---\n\nNo description.\n")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    assert session.problems == [
        "the skill in .locus/skills/half-a-skill did not load: "
        "SKILL.md missing required field: description"
    ], "a session says at its start what it left out"
    await session.prompt(say("/skills"))

    title, lines = listing(host)
    assert title == "Skills: 2, 1 folder did not load"
    assert lines[2] == (
        "Did not load: .locus/skills/half-a-skill/SKILL.md: "
        "SKILL.md missing required field: description."
    )
    assert "half-a-skill" not in {c.name for c in session.command_infos()}
    await session.close()


async def test_a_skill_that_was_put_right_is_no_longer_reported(
    project: Path, host: RecordingHost
) -> None:
    broken = project / ".locus" / "skills" / "half-a-skill"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("---\nname: half-a-skill\n---\n\nNo description.\n")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert any(extras.is_skill_problem(p) for p in session.problems)

    skill(project / ".locus" / "skills", "half-a-skill", "Now it says what it is for.")
    await session.prompt(say("/skills"))

    assert session.problems == []
    title, lines = listing(host)
    assert title == "Skills: 2" and lines[0].startswith("half-a-skill (project, .locus/skills)")
    await session.close()


async def test_a_skill_is_run_by_its_name_with_a_request(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/release-notes for v2.1.0"))

    assert sent == [
        "Use the release-notes skill. Before anything else, load it: call the skills tool "
        'with skill_name "release-notes". Then follow what it says, and apply it to this '
        "request:\n\nfor v2.1.0"
    ]
    assert "skills" in session.agent.model.offered_tools[-1], "the tool it is told to call"
    assert not [n for n in host.notices if n[1].startswith("Unknown command")]
    await session.close()


async def test_a_skill_run_without_a_request_is_applied_to_the_task_at_hand(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/release-notes"))

    assert sent == [
        "Use the release-notes skill. Before anything else, load it: call the skills tool "
        'with skill_name "release-notes". Then follow what it says, and apply it to the task '
        "at hand."
    ]
    await session.close()


async def test_the_built_in_guide_is_run_by_its_name_too(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/locus how do I add a tool"))

    assert sent[0].startswith("Use the locus skill.")
    assert sent[0].endswith("this request:\n\nhow do I add a tool")
    await session.close()


async def test_a_command_wins_over_a_skill_of_the_same_name(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("review", "deploy", "memory", "status"):
        skill(project / ".locus" / "skills", name, f"The team's own way to {name}.")
    (project / ".locus" / "commands").mkdir(parents=True)
    (project / ".locus" / "commands" / "deploy.md").write_text("Deploy $ARGUMENTS to staging.\n")
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/review"))
    await session.prompt(say("/deploy the api"))
    assert sent[0].startswith("Review the changes on this branch"), "the built-in command"
    assert sent[1] == "Deploy the api to staging.", "the project's own command"

    await session.prompt(say("/memory"))
    assert len(sent) == 2 and [n for n in host.notices if n[1].startswith("Memory:")], (
        "the command the engine answers"
    )

    await session.prompt(say("/status"))
    assert len(sent) == 2, "a name of the interface's own commands runs no skill"
    assert ("warning", "Unknown command /status", "Type / to see the commands.") in host.notices

    await session.prompt(say("/skills"))
    _, lines = listing(host)
    for name in ("review", "deploy", "memory", "status"):
        (line,) = [text for text in lines if text.startswith(f"{name} (")]
        assert line.endswith(f"The agent loads it by itself: /{name} is a command.")
    offered = {c.name: c for c in session.command_infos()}
    assert offered["memory"] is commands.MEMORY and offered["review"].hint is None
    assert offered["deploy"].description == "Deploy $ARGUMENTS to staging."
    assert "status" not in offered, "the interface lists its own"
    assert "the team's own way to review" in catalog(session).lower(), "it is still offered"
    await session.close()


async def test_an_unknown_name_is_still_an_unknown_command(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/no-such-thing at all"))

    assert sent == []
    assert ("warning", "Unknown command /no-such-thing", "Type / to see the commands.") in (
        host.notices
    )
    await session.close()


async def test_the_command_menu_offers_each_skill_that_runs_by_name(
    project: Path, host: RecordingHost
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    listed = {c.name: c for c in session.command_infos()}

    assert listed["skills"] is commands.SKILLS
    assert listed["release-notes"].hint == "[request]"
    assert listed["release-notes"].description == (
        "Write the release notes for a tag from the merged pull requests."
    )
    assert listed["locus"].hint == "[request]", "the built-in guide is a skill like any other"
    names = [c.name for c in session.command_infos()]
    assert names == sorted(names) and len(names) == len(set(names)), "one entry for a name"
    assert not commands.RESERVED & {c.name for c in session.skill_infos()}
    await session.close()


async def test_a_skill_made_with_learn_is_in_the_menu_from_the_next_message(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = skill(project / "elsewhere", "release-notes", RELEASE_NOTES).read_text()
    steps = [
        tool_call(
            "write",
            call_id="w1",
            arguments={"path": ".locus/skills/release-notes/SKILL.md", "content": written},
        ),
        text("Written."),
    ]
    monkeypatch.setattr(
        DemoModel, "_script", lambda self, r, p, results, o: steps[min(len(results), 1)]
    )
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.announce()
    assert "release-notes" not in host.command_names

    await session.prompt(say("/learn how we write release notes"))

    assert "release-notes" in host.command_names, "the menu was sent again when the turn ended"
    sent = recorder(monkeypatch)
    await session.prompt(say("/release-notes for v2.1.0"))
    assert sent[0].startswith("Use the release-notes skill.")
    await session.close()


async def test_a_skill_written_by_hand_between_two_messages_is_there_for_the_next_one(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("hello"))
    assert "release-notes" not in catalog(session)

    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    await session.prompt(say("/skills"))

    title, lines = listing(host)
    assert title == "Skills: 2" and lines[1].startswith("release-notes (project, .locus/skills)")
    assert ("info", "Skills added release-notes", "Offered from this message on.") in host.notices
    assert "release-notes" in host.command_names

    skill(project / ".locus" / "skills", "changelog", "Write the changelog entry of a change.")
    await session.prompt(say("/changelog for the parser fix"))
    assert sent[-1].startswith("Use the changelog skill."), "run by name a moment after it was made"

    skill(project / ".agents" / "skills", "db-migration", "Write a migration with its rollback.")
    await session.prompt(say("what can you do here?"))
    assert "db-migration" in catalog(session) and "Write a migration with its rollback" in catalog(
        session
    ), "a plain message right after already has it in the catalog"
    await session.close()


async def test_nothing_is_built_again_when_no_skill_file_changed(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill(project / ".locus" / "skills", "release-notes", RELEASE_NOTES)
    recorder(monkeypatch)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    built = session.agent
    host.command_names = []

    await session.prompt(say("hello"))
    await session.prompt(say("/skills"))
    await session.prompt(say("/release-notes"))

    assert session.agent is built, "the same agent, three turns later"
    assert host.command_names == [], "and the menu was not sent again"
    assert not [n for n in host.notices if n[1].startswith("Skills added")]
    await session.close()
