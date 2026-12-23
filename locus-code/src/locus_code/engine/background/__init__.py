# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Work that goes on while the agent does something else.

Two things can run in the background of a session: a subagent started with
``task(background=true)``, and a command started with ``bash(background=true)``.
This module keeps track of the first kind and adds what both were missing:

- ``task`` with a ``background`` argument: the call returns at once with an
  id, the subagent keeps working, and the agent goes on with something else.
- ``task`` with ``isolation="worktree"``: the subagent works in a git worktree
  of its own, so that what it changes does not touch the checkout the session
  is in until it is merged.
- ``task_output``: what a background subagent has to say, waiting for it up
  to a number of seconds; with no id, the list of them.
- ``task_send``: a message to one that is still working; it reads it after the
  step it is on.
- ``task_stop``: stop one.
- ``wait_shell``: wait for a background command to exit or to print a line
  that matches, instead of polling ``bash_output``.

A background subagent is the SDK's :class:`~locus.agent.subagent.Subagent`
run outside the turn that started it: the same tools behind the same
permission gate, its own stop signal, and a conversation that ``task`` can
continue afterwards by ``task_id``.
"""

from locus_code.engine.background.base import (
    FULL,
    MAX_RUNNING,
    MESSAGE_CHARS,
    NAMES,
    NOT_FINISHED,
    STARTED_AS,
    Isolated,
    Isolation,
)
from locus_code.engine.background.jobs import Inbox, Job, Jobs, listed
from locus_code.engine.background.starting import make_task
from locus_code.engine.background.toolset import make_tools, make_wait_shell
from locus_code.engine.background.watch import ShellWatch

__all__ = [
    "FULL",
    "MAX_RUNNING",
    "MESSAGE_CHARS",
    "NAMES",
    "NOT_FINISHED",
    "STARTED_AS",
    "Inbox",
    "Isolated",
    "Isolation",
    "Job",
    "Jobs",
    "ShellWatch",
    "listed",
    "make_task",
    "make_tools",
    "make_wait_shell",
]
