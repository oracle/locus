# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session says about itself: its status, its usage, its commands, and what it tells
the host when it opens.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from locus_code import __version__
from locus_code.engine import commands as commands_mod
from locus_code.engine import (
    connections,
)
from locus_code.engine import goal as goal_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine.instructions import git_branch
from locus_code.engine.views import (
    CommandInfo,
    UsageView,
)
from locus_code.engine.workspace import (
    describe,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def usage(self: Session) -> UsageView:
    return UsageView(
        used=self.context_used,
        size=self.context_size,
        cost_usd=self.spent,
        tokens=self.tokens,
    )


def status(self: Session) -> dict[str, Any]:
    """The status object of the wire contract."""
    return {
        "model": self.meta.model,
        "mode": self.meta.mode,
        "cwd": str(self.cwd),
        "branch": git_branch(self.cwd) if self.remote is None else None,
        "worktree": (
            f"{self.worktree.name}, a worktree of {self.worktree.repo}"
            if self.worktree is not None
            else None
        ),
        "goal": f"{self.goal.text} ({self.goal.status()})" if self.goal is not None else None,
        "workspace": describe(self.backend),
        "sandbox": self._sandbox_line(),
        "administrator": settings_mod.managed_summary(self.settings),
        "effort": self.effort_shown(),
        "autoCheck": self.reviewer.status() if self.reviewer is not None else None,
        "answerCheck": self.checker.status() if self.checker is not None else None,
        "promptSuggestions": self.suggester.status() if self.suggester is not None else None,
        "examples": self.examples(),
        # Whether a turn is at work: a client that takes the session up shows it so.
        "turnRunning": self._turn is not None or self._busy,
        "contextUsed": self.context_used,
        "contextSize": self.context_size,
        "vision": self.sees_pictures,
        "costUsd": self.spent,
        # A line, or "" without a limit: a client keeps a key it is not sent again.
        "budget": self.budget_status() or "",
        # The models asked when the session's own does not answer; "" without any.
        "fallback": self.fallback_status(),
        # The observation pack: on, and what it has archived; "" while it is off.
        "observationPack": self.observation_status(),
        # Where traces of the session go; "" when none are sent.
        "telemetry": self.telemetry_status(),
        "tokens": self.tokens.as_dict(),
        "tools": list(self._tool_names),
        "instructions": [item.shown for item in self.instructions],
        "skills": [str(skill.name) for skill in self.skills],
        "title": self.meta.title,
        "sessionId": self.id,
        "engine": __version__,
        "problems": list(self.problems),
        "signedIn": [
            {"name": row.name, "label": row.label, "source": row.source, "detail": row.detail}
            for row in connections.status(self.settings)
        ],
    }


def _sandbox_line(self: Session) -> str | None:
    """The sandbox for shell commands, as one line for a person. ``None`` when off."""
    box = self.shellbox
    if not box.wanted:
        return None
    found = box.status()
    if not found["on"]:
        return f"cannot be used: {found['reason']}"
    return f"on ({found['how']}), {box.policy.network.describe()}"


def command_infos(self: Session) -> list[CommandInfo]:
    infos = [c.info() for c in self.commands.values()]
    infos.extend(
        (
            commands_mod.ARTIFACTS,
            commands_mod.BUDGET,
            commands_mod.COMPACT,
            commands_mod.EFFORT,
            commands_mod.EXPORT,
            commands_mod.FORK,
            commands_mod.LOGIN,
            commands_mod.LOGOUT,
            commands_mod.MCP,
            commands_mod.MEMORY,
            commands_mod.RENAME,
            commands_mod.REWIND,
            commands_mod.SANDBOX,
            commands_mod.SKILLS,
            commands_mod.SUGGEST,
            commands_mod.TASKS,
            commands_mod.TEAM,
            commands_mod.WORKFLOW,
        )
    )
    if self._git_top() is not None:
        infos.append(commands_mod.WORKTREE)
    if self.can_wake:
        infos.append(commands_mod.LOOP)
    if goal_mod.enabled(self.settings):
        infos.append(commands_mod.GOAL)
    if self.settings.withheld:
        infos.append(commands_mod.TRUST)
    # A skill is run by its name where no command has it.
    infos.extend(self.skill_infos())
    return sorted(infos, key=lambda c: c.name)


async def announce(self: Session) -> None:
    """Tell a newly attached host what it needs to draw its first screen."""
    await self.host.commands(self.command_infos())
    for problem in self.problems:
        await self.host.notice("warning", "Settings", problem)
    await self.tell_opening()
    if self.settings.withheld:
        await self.host.notice(
            "warning",
            "This folder's settings are partly held back",
            "The folder is not trusted yet, so these are not in force: "
            + "; ".join(self.settings.withheld)
            + ". Its deny and ask rules apply. Review the files, then run /trust.",
        )


async def tell_opening(self: Session) -> None:
    """Say, once, what is wrong with the state this session opened in."""
    opening, self._opening = self._opening, []
    # Not written to the record: each is true of this opening, not of the
    # conversation, and is found again the next time if it still holds.
    for title, detail in opening:
        await self.host.notice("warning", title, detail)
    back, self._schedules_back = self._schedules_back, []
    if back:
        now = self.waker.now()
        count = f"{len(back)} schedule{'s' if len(back) != 1 else ''}"
        await self.host.notice(
            "info",
            f"{count} of this session {'are' if len(back) != 1 else 'is'} back",
            "; ".join(entry.line(now) for entry in back) + ". /loop stop ends them.",
        )
