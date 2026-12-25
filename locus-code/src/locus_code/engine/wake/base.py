# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The limits a schedule keeps to, and what a schedule that breaks one is told."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


log = logging.getLogger("locus_code.wake")


#: The tools that schedule. The agent the person talks to has them; a
#: subagent does not.
NAMES = ("continue_later", "schedule_create", "schedule_list", "schedule_delete")


#: How many schedules one session holds.
MAX_ENTRIES = 20


#: The shortest interval of a loop the person starts, and of one the agent sets.
MIN_EVERY_SECONDS = 10.0


MIN_AGENT_EVERY_SECONDS = 60.0


#: The shortest and the longest delay of a prompt scheduled once.
MIN_DELAY_SECONDS = 5.0


MAX_DELAY_SECONDS = 7 * 86_400.0


#: A repeating schedule ends by itself after this long.
EXPIRES_SECONDS = 7 * 86_400.0


#: Rounds in a row that may fail before a repeating schedule is ended.
MAX_FAILURES = 3


PROMPT_CHARS = 4_000


#: The longest the timer sleeps in one go: a machine that slept through a due
#: time notices soon after it wakes.
TICK_SECONDS = 30.0


BY_YOU = "you"


BY_AGENT = "agent"


class ScheduleError(ValueError):
    """A schedule that cannot be set, with the reason as its message."""
