# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Files that decide what is run later.

git runs the hooks in its folder and the programs its configuration names.
Locus Code reads rules, hooks, servers and environment variables from a
project's settings files. A shell runs its startup files. A change to one of
these is not over when the tool returns: it takes effect later, when nobody
is looking at it.

The sandbox keeps a command from writing these places
(:mod:`locus_code.engine.sandbox`). This is the same list for the file tools,
read from the sandbox's own, so that the two do not drift apart: the files it
protects in a project, and the places it never lets a command write. Two
kinds of place are taken wider here than the sandbox names them, since a
file tool has no reason to write either: everything inside a git folder, and
the settings files of every project folder, the worktrees under
``.locus/worktrees`` included.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from locus_code.engine.sandbox import Layout, Policy
from locus_code.engine.sandbox.base import PROJECT_PROTECTED

#: What such a place is, for the person who is asked.
GIT = "git's hooks and configuration"
SETTINGS = "a project's settings"
HELD = "a place the sandbox keeps commands from writing"

#: A project's settings files, as the last parts of a path.
_SETTINGS_FILES = tuple(tuple(name.lower().split("/")) for name in PROJECT_PROTECTED)

#: How long the sandbox's list for one folder is kept. One call is weighed
#: several times within a moment, and making the list reads the git folder.
_KEPT_FOR_SECONDS = 2.0
_layouts: dict[str, tuple[float, Layout | None]] = {}


def _layout(cwd: Path) -> Layout | None:
    """The sandbox's paths for ``cwd``, with no settings applied; ``None`` when unreadable."""
    key = str(cwd)
    now = time.monotonic()
    kept = _layouts.get(key)
    if kept is not None and now - kept[0] < _KEPT_FOR_SECONDS:
        return kept[1]
    try:
        layout: Layout | None = Policy.from_settings(None).layout(cwd)
    except (OSError, ValueError, RuntimeError):
        layout = None
    if len(_layouts) > 64:
        _layouts.clear()
    _layouts[key] = (now, layout)
    return layout


def _by_name(path: Path) -> str | None:
    """What ``path`` is by its name alone: inside a git folder, or a settings file."""
    parts = [part.lower() for part in path.parts]
    if ".git" in parts:
        return GIT
    if any(tuple(parts[-len(name) :]) == name for name in _SETTINGS_FILES):
        return SETTINGS
    return None


def _within(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def decides_what_runs(path: Path, cwd: Path) -> str | None:
    """What ``path`` is, in a few words, when a change to it decides what is run later.

    ``None`` for every other file. The path is weighed as it is spelled and
    with links followed: a link into a git folder is the git folder.
    """
    full = path if path.is_absolute() else cwd / path
    spelled = Path(os.path.normpath(full))
    real = Path(os.path.realpath(full))
    for name in (spelled, real):
        found = _by_name(name)
        if found is not None:
            return found
    layout = _layout(cwd)
    if layout is None:
        return None
    if any(_within(real, shut) for shut in layout.protected):
        # What is left of the sandbox's list once the names above are taken:
        # the folder the repository's configuration takes its hooks from.
        return GIT
    if any(_within(real, shut) for shut in layout.never) and not any(
        _within(real, open_) for open_ in layout.kept
    ):
        return HELD
    return None
