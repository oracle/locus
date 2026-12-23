# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the command line accepts: the Node version it needs, the modes, the effort levels, the
commands and the names it goes by.
"""

from __future__ import annotations

import os

MIN_NODE = 22


MODES = ("default", "accept-edits", "plan", "auto", "bypass")


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


COMMANDS = ("acp", "sessions", "doctor", "login", "logout", "worktree", "eval", "upgrade")


#: What people type, and what it is called.
PROGRAM = "locus"
PRODUCT = "Locus Code"


#: The approved short name of the SDK that Locus Code is part of. The banner of
#: the interface shows the same line (``client/src/ui/banner.ts``).
OFFICIAL = "Oracle Generative AI \u2013 Multi-Agent Locus SDK"


#: Under the name ``locus`` this word is the SDK's own command.
SHARED = frozenset({"eval"})


#: Both programs have this word and under ``locus`` it stays Locus Code's:
#: ``locus upgrade`` upgrades Locus Code, which brings the SDK it needs.
SHADOWED = frozenset({"upgrade"})


#: Written first, a line is Locus Code's whatever follows.
OWN = "code"


#: Tries at the first sign-in before the person is left to start again.
FIRST_RUN_TRIES = 5


def home_problem() -> str | None:
    """Why sessions cannot be kept in the home folder, or ``None`` when they can."""
    from locus_code.engine.store import sessions_root

    root = sessions_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"cannot create {root}: {exc.strerror or exc}"
    if not os.access(root, os.W_OK | os.X_OK):
        return f"cannot write to {root}"
    return None
