# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Work the session stages for the agent: a program that calls its tools, a saved workflow,
a saved team.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from locus.harness import (
    KIND_EXEC,
    KIND_READ,
)
from locus.tools.decorator import Tool

from locus_code.engine import (
    codemode,
    confine,
)
from locus_code.engine import teams as teams_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import workflows as workflows_mod
from locus_code.engine.permissions import (
    UNCONFINED_PROGRAM,
)
from locus_code.engine.permissions.base import CURRENT_CALL

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _program_tool(self: Session, reach: list[Any]) -> Tool | None:
    """``run_code``, when programs are on and this machine can run one safely."""
    programs = self.settings.programs
    if programs.get("enabled") is False:
        self.sandbox = None
        return None
    self.sandbox = confine.confined()
    if self.sandbox is None and programs.get("unconfined") is not True:
        return None
    confined = self.sandbox is not None
    made = codemode.make_tool(
        tools=lambda: reach,
        hooks=self._program_hooks,
        shows=self,
        python=str(self.sandbox.python) if self.sandbox is not None else None,
        timeout=codemode.timeout_of(programs),
    )
    made = tools_mod.extend(made, (tools_mod.EXPLAINED,))
    return self.gate.guard(
        made,
        # Confined, a program can only compute and ask for tools, and each
        # of those calls is weighed by itself. Not confined, it is a command.
        kind=KIND_READ if confined else KIND_EXEC,
        asset=lambda arguments: "a program that calls tools",
        tags=frozenset() if confined else frozenset({UNCONFINED_PROGRAM}),
    )


def _workflows(self: Session) -> tuple[dict[str, workflows_mod.Workflow], int]:
    """The saved workflows, and how many of this folder's are held back."""
    return workflows_mod.saved(self.cwd, trusted=self.settings.trusted)


def _note_held_workflows(self: Session) -> None:
    """Count this folder's held-back workflows among what ``/trust`` puts in force.

    Without the note, a folder whose settings hold nothing back is told there
    is nothing to trust, and the workflows it has never run.
    """
    _, held = self._workflows()
    note = f".locus/workflows: {held} saved workflow(s)"
    if held and note not in self.settings.withheld:
        self.settings.withheld.append(note)


def _workflow_tool(self: Session, reach: list[Any]) -> Tool:
    """``run_workflow``: a saved program, run the way ``run_code`` runs one."""
    confined = self.sandbox is not None
    runner = codemode.make_tool(
        tools=lambda: reach,
        hooks=self._program_hooks,
        shows=self,
        python=str(self.sandbox.python) if self.sandbox is not None else None,
        timeout=workflows_mod.timeout_of(self.settings.programs),
    )

    def shows(arguments: dict[str, Any]) -> str | None:
        """The workflow a call names, as the person is shown it; ``None`` for a list."""
        found, _ = self._workflows()
        workflow = found.get(str(arguments.get("name") or "").strip())
        if workflow is None:
            return None
        try:
            return workflow.shown(str(arguments.get("args") or ""))
        except (OSError, ValueError):
            return None  # the tool says what is wrong with the file

    def approved() -> str | None:
        """What the person was shown for the call that is running, if they were asked."""
        call_id = CURRENT_CALL.get()
        return self.gate.record(call_id).shown if call_id else None

    made = tools_mod.extend(
        workflows_mod.make_tool(find=self._workflows, runner=runner, approved=approved),
        (tools_mod.EXPLAINED,),
    )
    return self.gate.guard(
        made,
        kind=KIND_READ if confined else KIND_EXEC,
        asset=lambda arguments: f"the saved workflow {arguments.get('name') or ''}".strip(),
        tags=frozenset() if confined else frozenset({UNCONFINED_PROGRAM}),
        shows=shows,
    )


async def _team_prompt(self: Session, arguments: str) -> str | None:
    """``/team``: what to send the agent, or ``None`` when it was answered here."""
    problems: list[str] = []
    found = teams_mod.load(self.cwd, problems)
    first, _, rest = arguments.strip().partition(" ")
    rest = rest.strip()
    wrong = ("\n" + "\n".join(problems)) if problems else ""
    if not first:
        count = f"{len(found)} saved team{'' if len(found) == 1 else 's'}"
        await self.host.notice(
            "info",
            count,
            teams_mod.listing(found)
            + wrong
            + "\n/team <name> <goal> puts one to work; /swarm <goal> makes one up for a goal.",
        )
        return None
    if first == "save":
        name, _, what = rest.partition(" ")
        if not teams_mod.valid(name):
            await self.host.notice(
                "warning",
                "Give the team a name",
                "/team save <name> <what it is for>: the name is lower-case words joined "
                "by hyphens, like review-squad.",
            )
            return None
        return teams_mod.SAVE.format(
            name=name,
            what=what.strip() or "what the subagents of this conversation were used for",
            format=teams_mod.FORMAT,
            agents=", ".join(self._agent_names),
        )
    team = found.get(first)
    if team is None:
        await self.host.notice(
            "warning", f"No saved team {first}", teams_mod.listing(found) + wrong
        )
        return None
    if not rest:
        await self.host.notice(
            "warning",
            "Say what the team is to work on",
            f"/team {first} <goal>. Its members: "
            + ", ".join(member.name for member in team.members)
            + ".",
        )
        return None
    return teams_mod.lead_prompt(team, rest, self._agent_names)


async def _workflow_prompt(self: Session, arguments: str) -> str | None:
    """``/workflow``: what to send the agent, or ``None`` when it was answered here."""
    problems: list[str] = []
    found, held = workflows_mod.saved(self.cwd, trusted=self.settings.trusted, problems=problems)
    first, _, rest = arguments.strip().partition(" ")
    rest = rest.strip()
    wrong = ("\n" + "\n".join(problems)) if problems else ""
    if not first:
        count = f"{len(found)} saved workflow{'' if len(found) == 1 else 's'}"
        await self.host.notice(
            "info",
            count,
            workflows_mod.listing(found, held) + wrong + "\n/workflow <name> runs one.",
        )
        return None
    if first == "save":
        name, _, what = rest.partition(" ")
        if not workflows_mod.valid(name):
            await self.host.notice(
                "warning",
                "Give the workflow a name",
                "/workflow save <name> <what it does>: the name is lower-case words "
                "joined by hyphens, like review-changes.",
            )
            return None
        return workflows_mod.SAVE.format(
            name=name,
            what=what.strip() or "the work done in this conversation",
            format=workflows_mod.FORMAT,
        )
    if first not in found:
        await self.host.notice(
            "warning",
            f"No saved workflow {first}",
            workflows_mod.listing(found, held) + wrong,
        )
        return None
    if workflows_mod.NAME not in self._tool_names:
        await self.host.notice(
            "warning",
            "Workflows cannot be run here",
            "A workflow runs as a program that calls tools, and those are off: "
            + (
                'the settings say "programs": false.'
                if self.settings.programs.get("enabled") is False
                else "this machine has no sandbox to run one in. "
                '"programs": {"unconfined": true} runs them without, asking you each time.'
            ),
        )
        return None
    return workflows_mod.RUN.format(name=first, args=json.dumps(rest))
