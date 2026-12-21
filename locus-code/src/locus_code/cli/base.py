# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the command line accepts: the Node version it needs, the modes, the effort levels and
the commands.
"""

from __future__ import annotations

import os

MIN_NODE = 22


MODES = ("default", "accept-edits", "plan", "auto", "bypass")


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


COMMANDS = ("acp", "sessions", "doctor", "login", "logout", "worktree", "eval")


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
