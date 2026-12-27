# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The commands a session answers itself, without a turn of the agent."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus_code.engine import goal as goal_mod
from locus_code.engine.views import TurnResult

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def _own_command(self: Session, name: str, arguments: str, text: str) -> TurnResult | None:
    """Runs a command the session answers itself. None when ``name`` is not one of them."""
    if name == "loop":
        return await self._loop_turn(arguments, text)
    if name == "goal" and goal_mod.enabled(self.settings):
        return await self._goal_turn(arguments, text)
    if name == "compact":
        self.store.append("user", text=text)
        return await self._compact_turn(arguments)
    if name == "trust":
        return await self._trust_turn()
    if name == "rename":
        return await self._rename_turn(arguments)
    if name == "fork":
        return await self._fork_turn(arguments)
    # /memory tidy is work for the agent; the rest of /memory is not.
    tidy = name == "memory" and self.memory is not None and arguments.split()[:1] == ["tidy"]
    if name == "memory" and not tidy:
        return await self._memory_turn(arguments.partition(" ")[0])
    if name == "artifacts":
        return await self._artifacts_turn()
    if name == "skills":
        return await self._skills_turn()
    if name in ("effort", "suggest"):
        return await (self._effort_turn if name == "effort" else self._suggest_turn)(arguments)
    if name == "budget":
        return await self._budget_turn(arguments)
    if name == "sandbox":
        return await self._sandbox_turn(arguments)
    if name == "export":
        return await self._export_turn(arguments)
    if name == "tasks":
        return await self._tasks_turn(arguments)
    if name == "worktree":
        return await self._worktree_turn(arguments)
    if name == "rewind":
        return await self._rewind_turn(arguments)
    if name == "login":
        return await self._login_turn(arguments)
    if name == "logout":
        return await self._logout_turn(arguments)
    if name == "mcp":
        return await self._mcp_turn(arguments)
    return None
