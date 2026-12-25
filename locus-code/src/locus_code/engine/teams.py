# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Saved teams: a set of subagents and how their lead runs them, kept by name.

``/swarm`` has the agent make up a team for one goal. A saved team is one
that proved useful, written down so it is the same next time: who is on it,
what each member is for, and the playbook the lead follows. It is a Markdown
file with a front matter block::

    .locus/teams/<name>.md     this project's
    ~/.locus/teams/<name>.md   the person's, for every project

    ---
    description: Review a change from three sides
    members:
      - name: security
        agent: explore
        role: Look for ways the change can be misused. Report file:line and why.
      - name: tests
        agent: general
        role: Check that the tests cover the change, and add the missing ones.
    ---
    Start every member at once. When they report, drop what two of them
    found twice, and order the rest by how much it matters.

``agent`` is a subagent type (``explore``, ``general``, or one defined in
``.locus/agents/``). ``/team <name> <goal>`` puts the session's agent to work
as the team's lead; the ``team`` tool gives it the same instructions when the
person asks for a team in words.

A team is a prompt, like a command: it narrows nothing and widens nothing,
so a folder's teams load whether or not the folder is trusted.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml
from locus.tools import tool

from locus_code.engine.settings import home

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

NAME = "team"
DIR = "teams"
DEFAULT_AGENT = "general"
MAX_MEMBERS = 12

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)

FORMAT = """\
---
description: One line saying what the team is for
members:
  - name: a-short-name
    agent: explore
    role: What this member does and what it reports. It sees only what the lead tells it.
  - name: another
    agent: general
    role: The same for the next member. `explore` only reads; `general` changes files.
---
The playbook, in plain words: the order the members work in (all at once unless one needs \
another's result), which files each one owns, what the lead checks when they report, and \
what the final report holds."""

SAVE = """\
Write a saved team named "{name}": a set of subagents and the way their lead runs them, \
to be used again with /team {name} <goal>.

What it is for: {what}

1. Decide the members. When subagents were used in this conversation and it went well, \
use that split: one member for each part, with the subagent type that part needs. Two to \
six members; no two may change the same files. When the work does not split, say so and \
write nothing.
2. Write `.locus/teams/{name}.md` in the workspace (`~/.locus/teams/{name}.md` instead, \
when the user asks for a team for all their projects). It has this form:

```markdown
{format}
```

The subagent types defined here: {agents}.
3. Say in a line or two who is on the team and how to run it."""

LEAD = """\
Work on the goal below as the lead of the saved team "{name}"{about}.

The members. Start each one as a subagent with the task tool, all in one step (several \
task calls together) so they run at the same time, unless the playbook orders them:
{members}

{playbook}

Give each member everything it needs in its prompt: the goal, its role, the files it owns, \
the checks to run and what to report. It sees nothing else. No two members may change the \
same file. When they report, read what they changed, fix what does not fit together, run \
the project's checks yourself, and report what each member did, what you verified and \
what is left.

Goal: {goal}"""

DESCRIPTION = (
    "The saved teams: a set of subagents and the playbook their lead follows, kept in "
    "`.locus/teams/<name>.md` (or `~/.locus/teams/`). When the user asks for a team by name, "
    "call this with the name: it returns who is on the team and how to run them, and you "
    "are the lead. Leave `name` empty to list the teams. To save a team, write such a file: "
    "a front matter block with `description` and `members` (each with `name`, `agent` and "
    "`role`), then the playbook.{saved}"
)


@dataclass(frozen=True)
class Member:
    """One member of a team."""

    name: str
    #: The subagent type it runs as.
    agent: str
    role: str


@dataclass(frozen=True)
class Team:
    """A team file."""

    name: str
    description: str
    members: tuple[Member, ...]
    playbook: str
    #: ``user`` or ``project``.
    source: str
    path: Path


def valid(name: str) -> bool:
    """Whether ``name`` can name a team: lower-case words joined by hyphens."""
    return bool(_NAME.match(name))


def team_dirs(cwd: Path) -> list[Path]:
    return [home() / DIR, cwd / ".locus" / DIR]


def _member(raw: Any, position: int) -> Member | None:
    if isinstance(raw, str) and raw.strip():
        return Member(name=f"member-{position}", agent=DEFAULT_AGENT, role=raw.strip())
    if not isinstance(raw, dict):
        return None
    role = str(raw.get("role") or raw.get("description") or "").strip()
    if not role:
        return None
    name = str(raw.get("name") or f"member-{position}").strip()
    agent = str(raw.get("agent") or raw.get("type") or DEFAULT_AGENT).strip()
    return Member(name=name, agent=agent or DEFAULT_AGENT, role=" ".join(role.split()))


def parse(path: Path, source: str, problems: list[str]) -> Team | None:
    """The team in ``path``, or ``None`` with the reason added to ``problems``."""
    if not valid(path.stem):
        problems.append(f"{path}: a team is named in lower-case words joined by hyphens")
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{path}: {exc}")
        return None
    match = _FRONT_MATTER.match(text)
    if match is None:
        problems.append(f"{path}: a team file starts with a front matter block naming its members")
        return None
    try:
        front = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        problems.append(f"{path}: the front matter cannot be read ({str(exc).splitlines()[0]})")
        return None
    if not isinstance(front, dict):
        problems.append(f"{path}: the front matter is not a set of keys")
        return None
    listed = front.get("members")
    members = [
        member
        for position, raw in enumerate(listed if isinstance(listed, list) else [], start=1)
        if (member := _member(raw, position)) is not None
    ]
    if not members:
        problems.append(f"{path}: a team needs at least one member with a role")
        return None
    if len(members) > MAX_MEMBERS:
        problems.append(f"{path}: only the first {MAX_MEMBERS} members are used")
        members = members[:MAX_MEMBERS]
    return Team(
        name=path.stem,
        description=" ".join(str(front.get("description") or "").split()),
        members=tuple(members),
        playbook=text[match.end() :].strip(),
        source=source,
        path=path,
    )


def load(cwd: Path, problems: list[str] | None = None) -> dict[str, Team]:
    """Every saved team by name. A project's wins over a person's."""
    said = problems if problems is not None else []
    found: dict[str, Team] = {}
    for directory, source in zip(team_dirs(cwd), ("user", "project"), strict=True):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            team = parse(path, source, said)
            if team is not None:
                found[team.name] = team
    return found


def listing(found: dict[str, Team]) -> str:
    """The saved teams, for a person or for the model."""
    lines = []
    for team in sorted(found.values(), key=lambda t: t.name):
        who = ", ".join(member.name for member in team.members)
        about = f"{team.description}. " if team.description else ""
        lines.append(f"- {team.name}: {about}Members: {who} ({team.source})")
    if not lines:
        return "No team is saved yet. /team save <name> <what it is for> writes one."
    return "\n".join(lines)


def lead_prompt(team: Team, goal: str, agents: Sequence[str]) -> str:
    """What the session's agent is told to do as the lead of ``team``."""
    known = set(agents)
    members = []
    for member in team.members:
        kind = f"subagent type `{member.agent}`"
        if known and member.agent not in known:
            kind = (
                f"subagent type `{DEFAULT_AGENT}` (the team names `{member.agent}`, "
                "which is not defined here)"
            )
        members.append(f"- {member.name}: {kind}. {member.role}")
    playbook = (
        f"The playbook, as the team's file gives it:\n\n{team.playbook}"
        if team.playbook
        else "The team's file gives no playbook: start every member at once."
    )
    return LEAD.format(
        name=team.name,
        about=f": {team.description}" if team.description else "",
        members="\n".join(members),
        playbook=playbook,
        goal=goal.strip() or "(none was given: ask the user what the team is to work on)",
    )


def make_tool(*, find: Callable[[], dict[str, Team]], agents: Callable[[], Sequence[str]]) -> Tool:
    """The ``team`` tool: a saved team's instructions for its lead, or the list."""

    def team(name: str = "", goal: str = "") -> str:
        """A saved team, ready to run, or the list of saved teams.

        Args:
            name: The team to run. Leave empty to list the saved ones.
            goal: What the team is to work on.
        """
        found = find()
        wanted = name.strip()
        if not wanted:
            return listing(found)
        chosen = found.get(wanted)
        if chosen is None:
            return f"Error: no saved team {wanted!r}.\n{listing(found)}"
        return lead_prompt(chosen, goal, agents())

    made = tool(name=NAME, read_only=True)(team)
    names = ", ".join(sorted(find()))
    made.description = DESCRIPTION.format(saved=f" Saved here: {names}." if names else "")
    return made
