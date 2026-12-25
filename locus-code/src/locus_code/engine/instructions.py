# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Project instructions: the ``AGENTS.md`` files that apply to a directory.

``AGENTS.md`` is the cross-tool convention, so a repository's existing file
works unchanged. ``LOCUS.md`` is read too, for instructions meant for Locus
Code alone. Files are collected from your own ``~/.locus`` first, then from
the repository root down to the working directory, so the closest file is
read last and has the last word.

What is read goes to the model on every call, so a project's instruction file
has to be a file of the project. One that is a link to a place outside the
project is not read. And nothing is read from where the sign-ins are stored,
through whichever name: the file tools refuse those places, and so does this.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine import onpath
from locus_code.engine.settings import home

NAMES = ("AGENTS.md", "LOCUS.md")

#: An instruction file longer than this is cut, with a note. The whole of it
#: is paid for on every model call.
MAX_CHARS = 40_000


@dataclass(frozen=True)
class Instruction:
    """One instruction file."""

    path: Path
    #: How it is named to the person: relative to the project when inside it.
    shown: str
    text: str


#: How the engine runs git for itself. A repository's own configuration can
#: name a program for git to run (``core.fsmonitor`` is consulted whenever the
#: index is refreshed), and the engine looks at folders before they are
#: trusted: what it runs there must not run anything the folder chose.
#:
#: What git prints is read as UTF-8 wherever the engine runs it, not as
#: ``text=True`` would: on Windows that is the code page of the system, and a
#: byte that is no character there ends the call with an error nobody catches.
#:
#: Its hooks are looked for where none can be. Elsewhere that is ``/dev/null``.
#: Windows reads ``/dev/null`` as the folder ``\dev\null`` of the current drive,
#: which anybody on the machine may make and fill, so there it is a path below
#: a file (the program this runs in): such a path names nothing, and never can.
NO_HOOKS = (
    (Path(sys.executable or os.devnull) / "no-hooks").as_posix()
    if sys.platform == "win32"
    else "/dev/null"
)
#: The options every git call of the engine is given. Beside the two above, a
#: signature is never checked: checking one starts the program the
#: configuration names for it. What else a repository can have git start (a
#: filter for the content of a file, a program that shows a difference) has
#: no switch that holds for every command. So before a folder is trusted the
#: engine makes only the calls that read no file content and no history,
#: ``rev-parse`` and ``ls-files``.
GIT_OPTIONS = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={NO_HOOKS}",
    "-c",
    "log.showSignature=false",
)
#: The same with the program left to ``PATH``. The engine's own calls take
#: :func:`git_command`, which says which file ``git`` is.
GIT = ("git", *GIT_OPTIONS)


def git_command(cwd: Path) -> tuple[str, ...]:
    """How the engine starts git for a session in ``cwd``: the program by its full path.

    The git that is started is one installed outside the project. A file
    named ``git`` in the project, or in a folder of it that ``PATH`` names,
    is never the one.

    Raises:
        FileNotFoundError: No git is installed outside the project.
    """
    outside = onpath.project(cwd)
    found = onpath.find("git", outside=outside)
    if found is None:
        raise FileNotFoundError(onpath.missing("git", outside=outside))
    return (found, *GIT_OPTIONS)


def git_root(cwd: Path) -> Path | None:
    """The top of the git work tree containing ``cwd``, or ``None``."""
    try:
        done = subprocess.run(
            [*git_command(cwd), "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    top = done.stdout.strip()
    return Path(top) if done.returncode == 0 and top else None


def git_branch(cwd: Path) -> str | None:
    """The current branch, a short commit id when detached, or ``None``."""
    try:
        done = subprocess.run(
            [*git_command(cwd), "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    branch = done.stdout.strip()
    if done.returncode != 0 or not branch:
        return None
    if branch != "HEAD":
        return branch
    try:
        short = subprocess.run(
            [*git_command(cwd), "rev-parse", "--short", "HEAD"],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return short or None


def _read(path: Path, name: str) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not text:
        return None
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n\n[{name} is cut here: it is over {MAX_CHARS:,} characters]"
    return text


def _file_behind(path: Path, root: Path | None) -> Path | None:
    """The file ``path`` leads to, when instructions may be read from it.

    Args:
        path: The instruction file as it is named.
        root: The top of the project, links followed. A project's file has to
            lie under it once its own links are followed. ``None`` for the
            person's own file in ``~/.locus``, which may be a link to
            wherever they keep it.
    """
    try:
        resolved = path.resolve()
        if not resolved.is_file():
            return None
    except (OSError, RuntimeError):  # a link to itself, a folder that cannot be read
        return None
    if root is not None and root != resolved and root not in resolved.parents:
        return None
    # Asked here and not at import: the gate's modules are not needed to start.
    from locus_code.engine.permissions import signins

    if signins.which(resolved) is not None:
        return None
    return resolved


def load_instructions(cwd: Path) -> list[Instruction]:
    """The instruction files for ``cwd``, most general first."""
    cwd = cwd.resolve()
    found: list[Instruction] = []
    seen: set[Path] = set()

    def add(path: Path, shown: str, root: Path | None) -> None:
        resolved = _file_behind(path, root)
        if resolved is None or resolved in seen:
            return
        # Read where the links led when they were weighed, not by the name again.
        text = _read(resolved, path.name)
        if text is None:
            return
        seen.add(resolved)
        found.append(Instruction(path=path, shown=shown, text=text))

    for name in NAMES:
        add(home() / name, f"~/.locus/{name}", None)

    top = git_root(cwd) or cwd
    try:
        below = cwd.relative_to(top).parts
    except ValueError:
        top, below = cwd, ()
    try:
        root = top.resolve()
    except (OSError, RuntimeError):
        root = top
    directory = top
    for part in ("", *below):
        directory = directory / part if part else directory
        for name in NAMES:
            path = directory / name
            try:
                shown = path.relative_to(cwd).as_posix()
            except ValueError:
                shown = str(path)
            add(path, shown, root)
    return found
