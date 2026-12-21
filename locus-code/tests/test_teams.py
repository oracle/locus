# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Saved teams: the file, what its lead is told, and ``/team``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import RecordingHost, say
from locus_code.engine import teams
from locus_code.engine.session import Session

SQUAD = """\
---
description: Review a change from two sides
members:
  - name: security
    agent: explore
    role: Look for ways the change can be misused.
      Report file:line and why.
  - name: tests
    role: Check that the tests cover the change.
---
Start both at once. Drop what both found.
"""


def write(folder: Path, name: str, text: str = SQUAD) -> Path:
    directory = folder / "teams"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.md"
    path.write_text(text, encoding="utf-8")
    return path


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


def sent(session: Session) -> str:
    """What the model was last sent by the person's side of the conversation."""
    messages = session.agent.model.received_messages[-1]
    return "\n".join(
        m.content or "" for m in messages if getattr(m.role, "value", m.role) == "user"
    )


# ---------------------------------------------------------------- the file --


def test_a_team_file_is_read(project: Path) -> None:
    path = write(project / ".locus", "review-squad")
    problems: list[str] = []
    (team,) = teams.load(project, problems).values()
    assert problems == []
    assert (team.name, team.source, team.path) == ("review-squad", "project", path)
    assert team.description == "Review a change from two sides"
    assert team.members == (
        teams.Member(
            "security",
            "explore",
            "Look for ways the change can be misused. Report file:line and why.",
        ),
        teams.Member("tests", "general", "Check that the tests cover the change."),
    )
    assert team.playbook == "Start both at once. Drop what both found."


def test_a_member_can_be_a_line_of_text(project: Path) -> None:
    write(project / ".locus", "pair", "---\nmembers:\n  - Read the code\n  - Run the tests\n---\n")
    (team,) = teams.load(project).values()
    assert [(m.name, m.agent, m.role) for m in team.members] == [
        ("member-1", "general", "Read the code"),
        ("member-2", "general", "Run the tests"),
    ]
    assert team.playbook == "" and team.description == ""


def test_what_is_wrong_with_a_file_is_said_and_the_rest_load(project: Path) -> None:
    folder = project / ".locus"
    write(folder, "good")
    write(folder, "no-front", "Just some words.\n")
    write(folder, "no-members", "---\ndescription: nobody\n---\nplaybook\n")
    write(folder, "bad-yaml", "---\nmembers: [\n---\n")
    write(folder, "Bad_Name")
    write(folder, "a-list", "---\n- one\n---\n")
    problems: list[str] = []
    assert sorted(teams.load(project, problems)) == ["good"]
    said = "\n".join(problems)
    assert "no-front.md: a team file starts with a front matter block" in said
    assert "no-members.md: a team needs at least one member with a role" in said
    assert "bad-yaml.md: the front matter cannot be read" in said
    assert "Bad_Name.md: a team is named in lower-case words joined by hyphens" in said
    assert "a-list.md: the front matter is not a set of keys" in said


def test_a_projects_team_wins_over_the_persons(project: Path, home: Path) -> None:
    write(home, "review-squad", SQUAD.replace("two sides", "the person's sides"))
    write(home, "mine")
    assert {name: team.source for name, team in teams.load(project).items()} == {
        "review-squad": "user",
        "mine": "user",
    }
    write(project / ".locus", "review-squad")
    found = teams.load(project)
    assert found["review-squad"].source == "project"
    assert found["review-squad"].description == "Review a change from two sides"
    assert "- mine: " in teams.listing(found) and "(user)" in teams.listing(found)


def test_the_lead_is_told_who_is_on_the_team_and_how_to_run_it(project: Path) -> None:
    write(project / ".locus", "review-squad")
    team = teams.load(project)["review-squad"]
    told = teams.lead_prompt(team, "review the login change", ["explore", "general"])
    assert told.startswith(
        'Work on the goal below as the lead of the saved team "review-squad": Review a change'
    )
    assert "- security: subagent type `explore`. Look for ways the change can be misused." in told
    assert "- tests: subagent type `general`. Check that the tests cover the change." in told
    assert "The playbook, as the team's file gives it:\n\nStart both at once." in told
    assert told.endswith("Goal: review the login change")

    # A type that is not defined here is not passed on: the subagent would not start.
    elsewhere = teams.lead_prompt(team, "x", ["general"])
    assert (
        "- security: subagent type `general` (the team names `explore`, which is not" in elsewhere
    )


def test_nothing_saved_is_said_with_how_to_save(project: Path) -> None:
    assert teams.listing(teams.load(project)).startswith("No team is saved yet. /team save")


# -------------------------------------------------------------- in a session --


async def test_the_command_lists_runs_and_saves(project: Path, host: RecordingHost) -> None:
    write(project / ".locus", "review-squad")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert {"team", "workflow"} <= {info.name for info in session.command_infos()}

    await session.prompt(say("/team"))
    severity, title, detail = host.notices[-1]
    assert (severity, title) == ("info", "1 saved team")
    assert "- review-squad: Review a change from two sides. Members: security, tests" in detail

    await session.prompt(say("/team nobody do it"))
    assert host.notices[-1][:2] == ("warning", "No saved team nobody")
    await session.prompt(say("/team review-squad"))
    assert host.notices[-1][:2] == ("warning", "Say what the team is to work on")
    await session.prompt(say("/team save Review Squad"))
    assert host.notices[-1][:2] == ("warning", "Give the team a name")
    assert session.meta.turns == 0, "none of those reached the model"

    await session.prompt(say("/team review-squad review the login change"))
    told = sent(session)
    assert 'the lead of the saved team "review-squad"' in told
    assert "Goal: review the login change" in told

    await session.prompt(say("/team save docs-crew keeping the docs in step"))
    told = sent(session)
    assert 'Write a saved team named "docs-crew"' in told
    assert "What it is for: keeping the docs in step" in told
    assert "`.locus/teams/docs-crew.md`" in told and "members:" in told
    assert "The subagent types defined here: explore, general." in told
    await session.close()


async def test_the_tool_gives_the_lead_its_instructions(project: Path, host: RecordingHost) -> None:
    write(project / ".locus", "review-squad")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert teams.NAME in session.status()["tools"]
    assert teams.NAME not in [tool.name for tool in session._subagent_pool], "the lead's alone"
    (made,) = [tool for tool in session.agent.tools if tool.name == teams.NAME]
    assert made.description.endswith("Saved here: review-squad.")

    await session.prompt(call("team", name="review-squad", goal="review the login change"))
    assert host.requests == [], "reading a team asks nobody"
    (view,) = host.by_tool("team")
    assert view.title == "Team(review-squad)" and view.status == "completed"
    assert 'the lead of the saved team "review-squad"' in host.text

    await session.prompt(call("team"))
    assert "- review-squad: Review a change from two sides." in host.text
    await session.prompt(call("team", name="nobody"))
    assert "Error: no saved team 'nobody'." in host.text
    await session.close()
