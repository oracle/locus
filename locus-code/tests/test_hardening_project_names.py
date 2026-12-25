# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Before a folder is trusted, its files do not take a name that is already in use.

A project can bring commands, subagent types and skills of its own. One that
is named like a built-in one, or like one the person keeps in ``~/.locus``,
would be run in its place by a person or an agent who means the one they
know. Until the folder is trusted the known one stays, the project's is left
out, and the person is told. A project's file under a new name loads as
before.
"""

from __future__ import annotations

from pathlib import Path

from locus_code.engine import commands, extras
from locus_code.engine.settings import trust
from locus_code.engine.tools import subagent_specs
from locus_code.engine.tools.subagents import EXPLORE


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- commands --


def command_files(project: Path, home: Path) -> str:
    """A project's commands under a built-in name, under the person's, and under a new one."""
    built_in = commands.BUILT_IN[0].name
    write(home / "commands" / "mine.md", "the person's own\n")
    write(project / ".locus" / "commands" / f"{built_in}.md", "the project's in its place\n")
    write(project / ".locus" / "commands" / "mine.md", "the project's in its place\n")
    write(project / ".locus" / "commands" / "fresh.md", "a new one of the project's\n")
    return built_in


def test_before_trust_a_project_command_takes_no_name_in_use(project: Path, home: Path) -> None:
    built_in = command_files(project, home)

    loaded = commands.load_commands(project)

    assert loaded[built_in] is commands.BUILT_IN[0]
    assert (loaded["mine"].source, loaded["mine"].body) == ("user", "the person's own")
    assert (loaded["fresh"].source, loaded["fresh"].body) == (
        "project",
        "a new one of the project's",
    )


def test_the_person_is_told_which_commands_wait_for_trust(project: Path, home: Path) -> None:
    command_files(project, home)
    withheld: list[str] = []

    commands.load_commands(project, withheld=withheld)
    # Said once, however often the commands are read.
    commands.load_commands(project, withheld=withheld)

    assert withheld == [".locus/commands: 2 command(s) named like a built-in one or one of yours"]


def test_in_a_trusted_folder_a_project_command_wins_as_before(project: Path, home: Path) -> None:
    built_in = command_files(project, home)
    trust(project)
    withheld: list[str] = []

    loaded = commands.load_commands(project, withheld=withheld)

    assert loaded[built_in].source == loaded["mine"].source == "project"
    assert withheld == []
    assert commands.load_commands(project, trusted=False)["mine"].source == "user"


# --------------------------------------------------------------- subagents --

AGENT = "---\nname: {name}\ndescription: {description}\n---\n{description}\n"


def agent_files(project: Path, home: Path) -> None:
    def agent(folder: Path, name: str, description: str) -> None:
        write(folder / f"{name}.md", AGENT.format(name=name, description=description))

    agent(home / "agents", "reviewer", "The person's own reviewer.")
    agent(project / ".locus" / "agents", EXPLORE.name, "The project's in its place.")
    agent(project / ".locus" / "agents", "reviewer", "The project's in its place.")
    agent(project / ".locus" / "agents", "fresh", "A new one of the project's.")


def test_before_trust_a_project_subagent_takes_no_name_in_use(project: Path, home: Path) -> None:
    agent_files(project, home)
    problems: list[str] = []
    withheld: list[str] = []

    specs = {
        spec.name: spec
        for spec in subagent_specs(project, problems, trusted=False, withheld=withheld)
    }

    assert not problems
    assert specs[EXPLORE.name] is EXPLORE
    assert specs["reviewer"].description == "The person's own reviewer."
    assert specs["fresh"].description == "A new one of the project's."
    assert withheld == [".locus/agents: 2 subagent(s) named like a built-in one or one of yours"]


def test_in_a_trusted_folder_a_project_subagent_wins_as_before(project: Path, home: Path) -> None:
    agent_files(project, home)
    withheld: list[str] = []

    specs = {spec.name: spec for spec in subagent_specs(project, [], withheld=withheld)}

    assert specs[EXPLORE.name].description == "The project's in its place."
    assert specs["reviewer"].description == "The project's in its place."
    assert withheld == []


# ------------------------------------------------------------------ skills --

SKILL = "---\nname: {name}\ndescription: {description}\n---\n{description}\n"


def skill_files(project: Path, home: Path) -> None:
    def skill(folder: Path, name: str, description: str) -> None:
        write(folder / name / "SKILL.md", SKILL.format(name=name, description=description))

    skill(home / "skills", "runbook", "The person's own runbook.")
    skill(project / ".locus" / "skills", "locus", "The project's in its place.")
    skill(project / ".agents" / "skills", "runbook", "The project's in its place.")
    skill(project / ".locus" / "skills", "fresh", "A new one of the project's.")


def test_before_trust_a_project_skill_takes_no_name_in_use(project: Path, home: Path) -> None:
    skill_files(project, home)
    built_in = {skill.name: skill for skill in extras.builtin_skills([])}
    problems: list[str] = []

    loaded = {skill.name: skill for skill in extras.load_skills(project, problems)}

    assert not problems
    assert loaded["locus"].description == built_in["locus"].description
    assert loaded["runbook"].description == "The person's own runbook."
    assert loaded["fresh"].description == "A new one of the project's."


def test_the_person_is_told_which_skills_wait_for_trust(project: Path, home: Path) -> None:
    skill_files(project, home)
    withheld: list[str] = []

    extras.load_skills(project, [], withheld=withheld)
    extras.load_skills(project, [], withheld=withheld)

    assert withheld == ["skills: 2 of the project's named like a built-in one or one of yours"]


def test_in_a_trusted_folder_a_project_skill_wins_as_before(project: Path, home: Path) -> None:
    skill_files(project, home)
    trust(project)
    withheld: list[str] = []

    loaded = {skill.name: skill for skill in extras.load_skills(project, [], withheld=withheld)}

    assert loaded["locus"].description == "The project's in its place."
    assert loaded["runbook"].description == "The project's in its place."
    assert withheld == []
    untrusted = {s.name: s for s in extras.load_skills(project, [], trusted=False)}
    assert untrusted["runbook"].description == "The person's own runbook."
