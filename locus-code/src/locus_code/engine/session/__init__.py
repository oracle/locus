# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session: one conversation with the agent, in one project directory.

The session owns the SDK :class:`~locus.agent.Agent`, the coding harness, the
permission gate and the files on disk. It turns the agent's event stream into
what a person sees, reported to a :class:`~locus_code.engine.views.Host`, and
it knows nothing about the wire the host speaks.
"""

from locus_code.engine.session.assembly import _edit_tools
from locus_code.engine.session.common import (
    _PERSON_ONLY,
    BYPASS_WARNING,
    REPEATS_BEFORE_STOP,
    _tokens,
)
from locus_code.engine.session.core import Session
from locus_code.engine.session.turns import QUESTIONS_WAITING

__all__ = [
    "BYPASS_WARNING",
    "QUESTIONS_WAITING",
    "REPEATS_BEFORE_STOP",
    "_PERSON_ONLY",
    "Session",
    "_edit_tools",
    "_tokens",
]
