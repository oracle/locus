# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Turns nobody typed: loops, scheduled prompts, and going on by itself.

A session works when the person sends a message. Three things here start a
turn without one:

- ``/loop [interval] <prompt>``: the prompt runs now and again every
  interval; without an interval the agent chooses, each round, when the next
  one runs.
- A prompt the agent schedules for itself: ``schedule_create`` (once after a
  delay, on an interval, or by a cron expression), ``continue_later`` (come
  back to this work after a delay), ``schedule_list``, ``schedule_delete``.
- Background work that ends while nobody is working: the agent is started
  with what it reported.

The protocol has no way for an engine to start a turn, so the engine asks for
one: it sends the client a *wake*, and the client, once the person's own
messages are out of the way, sends a prompt that names it. A client that does
not say it can do this gets none of the above.

A schedule fires only while its session is open. It is kept with the session:
a session that is resumed takes its schedules up again, a prompt that came due
once in the meantime is sent shortly after, and a repeating one waits for its
next time.
"""

from locus_code.engine.wake.base import (
    BY_AGENT,
    BY_YOU,
    EXPIRES_SECONDS,
    MAX_DELAY_SECONDS,
    MAX_ENTRIES,
    MAX_FAILURES,
    MIN_DELAY_SECONDS,
    NAMES,
    ScheduleError,
)
from locus_code.engine.wake.cron import Cron
from locus_code.engine.wake.intervals import parse_interval, spell, split_interval
from locus_code.engine.wake.schedules import Entry, Wake, Waker
from locus_code.engine.wake.toolset import make_tools

__all__ = [
    "BY_AGENT",
    "BY_YOU",
    "EXPIRES_SECONDS",
    "MAX_DELAY_SECONDS",
    "MAX_ENTRIES",
    "MAX_FAILURES",
    "MIN_DELAY_SECONDS",
    "NAMES",
    "Cron",
    "Entry",
    "ScheduleError",
    "Wake",
    "Waker",
    "make_tools",
    "parse_interval",
    "spell",
    "split_interval",
]
