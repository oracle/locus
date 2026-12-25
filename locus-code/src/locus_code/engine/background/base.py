# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What background work is told and limited by: the tool names, the limits, the notes a result
carries, and where an isolated subagent works.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass


#: The tools that manage background subagents. The agent the person talks to
#: has them; a subagent does not.
NAMES = ("task_output", "task_send", "task_stop")


#: How many background subagents may run at once.
MAX_RUNNING = 6


#: How a start beyond that many is refused. A saved workflow reads it
#: (:mod:`locus_code.engine.workflows`): its ``parallel`` waits for one of its
#: own subagents and starts the next, so it is said in one place.
FULL = f"refused: {MAX_RUNNING} subagents are already working in the background."


#: The longest one ``task_output`` or ``wait_shell`` call waits.
MAX_WAIT_SECONDS = 600


#: How ``task`` answers when it started a subagent without waiting, and how
#: ``task_output`` ends when one is still working. A saved workflow reads
#: both (:mod:`locus_code.engine.workflows`), so they are said in one place.
STARTED_AS = "Started in the background as "


NOT_FINISHED = "It has not finished. Do other work, or wait longer."


#: How long a stopped subagent gets to end by itself before it is cut.
STOP_GRACE_SECONDS = 3.0


#: The most of a command's new output one ``wait_shell`` call returns.
WAIT_OUTPUT_CHARS = 12_000


WAIT_POLL_SECONDS = 0.25


#: A pattern longer than this is not a line to wait for.
PATTERN_CHARS = 300


#: The longest message a working subagent is sent.
MESSAGE_CHARS = 4_000


#: How many times a subagent goes on because a message arrived as it finished.
FOLLOW_UPS = 5


BACKGROUND_NOTE = (
    "\n\nSet `background` to true for work you do not need before you can go on: a long "
    "check, a build, research for a later step. The call returns at once with an id; read "
    "the result with task_output when you need it, and do other work meanwhile. Do not "
    "start in the background something whose answer your next step depends on. Something "
    "to add while it works goes to it with task_send."
)


#: Added to the result of the step a subagent was on when a message arrived.
MESSAGE_NOTE = (
    "[A message from the agent that started you, sent while you were working. Take it into "
    "account from here on:\n{messages}]"
)


#: Sent as a new turn when the message arrived after the subagent's last step.
FOLLOW_UP = (
    "A message from the agent that started you arrived as you were finishing:\n{messages}\n\n"
    "Take it into account, do what it asks, and give your final answer again."
)


ISOLATION_NOTE = (
    '\n\nSet `isolation` to "worktree" for a subagent that changes files while you or '
    "another subagent work on the same project: it gets a git worktree of its own, on a "
    "branch of its own, made from the commit you are on. Nothing it changes is in your "
    "checkout until you merge its branch; its answer says where the worktree is and what "
    "it holds. Uncommitted changes of your checkout are not in it."
)


#: Added to the instructions of a subagent that was given a worktree.
ISOLATED_PROMPT = (
    "\n\nYou work in a git worktree of your own: {path}, on branch {branch}. Every path "
    "and every command of yours is there. Do not read or change files of the main checkout "
    "({repo}) or of another worktree. When the work is done, commit it on this branch with "
    "git add and git commit, so that it can be merged, and say in your answer what you "
    "committed."
)


@dataclass
class Isolated:
    """A worktree made for one subagent, and the tools that work in it."""

    name: str
    path: Path
    branch: str
    repo: Path
    tools: list[Any]
    backend: Any = None
    #: Whether the subagent runs behind the turn: stopping the turn leaves it.
    background: bool = False


@dataclass
class Isolation:
    """How a session gives a subagent a worktree, and what becomes of it."""

    #: Make a worktree and the tools for it. Raises when it cannot be made.
    make: Callable[[], Isolated]
    #: The subagent ended: remove a worktree nothing was changed in, and
    #: return what the agent is told about it.
    end: Callable[[Isolated], str]
    #: The subagent is continued: make its worktree again when it is gone.
    again: Callable[[Isolated], None]
