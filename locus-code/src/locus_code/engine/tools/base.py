# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the session's own tools share: which tools only the main agent has, the limits on what a
tool returns, and the services a tool reaches the session through.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Protocol

from locus.tools.context import ToolContext, current_tool_context

from locus_code.engine.permissions import PermissionGate
from locus_code.engine.views import (
    Host,
    Question,
)

if TYPE_CHECKING:
    pass


#: Tool names that only make sense for the agent the person is talking to.
MAIN_ONLY = (
    "ask_user",
    "enter_plan_mode",
    "exit_plan_mode",
    "task",
    "list_agents",
    "drop_tool_result",
    "team",
    "run_workflow",
)


FETCH_CHARS = 40_000


#: The most ``skill_file`` returns in one call: lines, then characters.
SKILL_FILE_LINES = 1_000


SKILL_FILE_CHARS = 60_000


SKILL_FILES_LISTED = 40


SKILL_SEARCH_HITS = 60


SKILL_SEARCH_WIDTH = 200


#: The files a search reads: text, not compiled or packed files.
SKILL_TEXT_SUFFIXES = frozenset(
    {
        "", ".py", ".pyi", ".md", ".txt", ".rst", ".json", ".yaml", ".yml", ".toml", ".cfg",
        ".ini", ".j2", ".jinja", ".html", ".css", ".js", ".ts", ".sh", ".sql", ".csv",
    }
)  # fmt: skip


class Services(Protocol):
    """What these tools need from the session they belong to."""

    host: Host
    gate: PermissionGate

    @property
    def mode(self) -> str: ...

    async def set_mode(self, mode: str) -> None: ...

    def stop_turn(self) -> None: ...

    def ask_later(self, call_id: str, questions: list[Question]) -> str:
        """Put ``questions`` to the person without waiting. What the agent is told."""
        ...


def _call_id(ctx: ToolContext | None, fallback: str) -> str:
    context = ctx or current_tool_context()
    return getattr(context, "tool_call_id", None) or fallback


StopTurn = Callable[[], None]


SetMode = Callable[[str], Awaitable[None]]
