# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Whether a tool that reads may read the file it was pointed at.

The file tools of the SDK read inside the workspace and nowhere else, and the
gate refuses them where the sign-ins are stored. The tools Locus Code adds
that read a file by themselves (``zoom_image``, ``lsp``) follow the same rule,
and this is where it is written once:

* the path is followed through its links, so a link in the project that
  leads out of it counts as out;
* what it leads to has to lie in the project;
* where the sign-ins are stored is never read, also by a project that holds
  that folder;
* on Windows, a name that opens something else than the file it reads as (a
  device, a second content of a file) is not taken.
"""

from __future__ import annotations

from pathlib import Path

from locus_code.engine.winpaths import odd_name, on_windows


class NotReadable(Exception):
    """The file may not be read. The message goes after the path as it was written."""


def holds_sign_ins(path: Path) -> bool:
    """Whether ``path`` is where the sign-ins are stored, or inside it."""
    # Asked here and not at import: the gate's modules load the tools.
    from locus_code.engine.permissions import signins

    return signins.which(path) is not None


def readable(path: str, project: Path) -> Path:
    """The file ``path`` leads to in ``project``, links followed.

    Raises:
        NotReadable: The path leads out of the project, to where the sign-ins
            are stored, or is no name of a file.
    """
    named = Path(path).expanduser()
    if on_windows():
        odd = odd_name(str(named if named.is_absolute() else project / named))
        if odd:
            raise NotReadable(f"is {odd}: name the file itself")
    try:
        root = project.resolve()
        target = (named if named.is_absolute() else root / named).resolve()
    except (OSError, RuntimeError, ValueError):
        raise NotReadable("is not a path a file can be read from") from None
    if target != root and root not in target.parents:
        raise NotReadable(f"is outside the project folder ({root})")
    if holds_sign_ins(target):
        raise NotReadable("is where the person's sign-ins are stored, and is not read")
    return target
