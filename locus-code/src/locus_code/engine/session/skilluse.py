# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Skills as a person meets them: ``/skills`` lists them, ``/<name> [request]`` runs one.

The agent loads a skill by itself when a task matches its description. These
are the two ways a person reaches the same skills: a list that says what the
session has and where each one comes from, and a skill's own name typed as a
command, which sends the agent to it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus_code.engine import commands as commands_mod
from locus_code.engine import extras
from locus_code.engine.session.common import _many
from locus_code.engine.views import CommandInfo, TurnResult

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

HOW_TO_ADD = "To add one: a folder with a SKILL.md in .locus/skills/<name>/, or /learn."
HOW_TO_RUN = "/<name> [request] runs a skill."


def _by_name(self: Session, name: str) -> bool:
    """Whether typing ``/name`` reaches a skill: no command has the name."""
    return name not in self.commands and name not in commands_mod.RESERVED


def _skill_prompt(self: Session, name: str, request: str) -> str | None:
    """The prompt for ``/<skill name> [request]``; ``None`` when ``name`` runs no skill."""
    if not _by_name(self, name):
        return None
    if not any(str(skill.name) == name for skill in self.skills):
        return None
    return commands_mod.skill_prompt(name, request)


def skill_infos(self: Session) -> list[CommandInfo]:
    """The skills a person can run by name, as entries of the command menu."""
    return [
        CommandInfo(
            name=str(skill.name),
            description=commands_mod.first_sentence(str(skill.description)),
            hint=commands_mod.SKILL_HINT,
        )
        for skill in self.skills
        if _by_name(self, str(skill.name))
    ]


def _lines(self: Session) -> list[str]:
    """One line for each skill of the session, by name."""
    lines = []
    for skill in sorted(self.skills, key=lambda item: str(item.name)):
        name = str(skill.name)
        said = commands_mod.first_sentence(str(skill.description))
        line = f"{name} ({extras.skill_origin(skill, self.cwd)}): {said}"
        if not _by_name(self, name):
            line += f" The agent loads it by itself: /{name} is a command."
        lines.append(line)
    return lines


async def _skills_turn(self: Session) -> TurnResult:
    """``/skills``: the skills of the session, where each comes from, and what did not load."""
    lines = _lines(self)
    broken = extras.unloaded_skills(self.cwd)
    lines.extend(
        f"Did not load: {extras.shown(path, self.cwd)}: {reason}." for path, reason in broken
    )
    lines.append(f"{HOW_TO_RUN} {HOW_TO_ADD}" if self.skills else HOW_TO_ADD)
    title = f"Skills: {len(self.skills)}" if self.skills else "No skills"
    if broken:
        title += f", {_many(len(broken), 'folder')} did not load"
    await self.host.notice("info", title, "\n".join(lines))
    return TurnResult(stop_reason="end_turn")
