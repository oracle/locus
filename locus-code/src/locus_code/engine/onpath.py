# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Where a program the engine starts by name is found: on ``PATH``, never in the project.

The engine starts a few programs for itself: ``git``, ``node``, a language
server, a picture tool. It names them without a folder, and something has to
decide which file that is. Left to the system, the answer depends on the
folder the engine was started in: Windows looks there before it looks on
``PATH``, a ``PATH`` entry that is not a full path is read against it, and a
full entry may itself name a folder inside the project. The project is what
the agent's commands write, and what was cloned before anybody trusted it, so
a program found there is one the project chose.

:func:`find` decides instead, by one rule on every system:

* only the folders ``PATH`` names in full are searched, in its order;
* a folder inside the project is passed over, and so is a file that is a
  link into it;
* what comes back is a full path, and the caller starts exactly that file.

When nothing is found elsewhere the caller uses what it has built in, or
reports that the program is not installed. Nothing here imports the SDK: the
command line asks for ``node`` before anything else is loaded.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import sys
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from types import ModuleType

from locus_code.engine.winpaths import PROGRAM_SUFFIXES, on_windows

#: The folders a caller keeps programs out of: paths, or text.
Folders = Iterable["str | os.PathLike[str]"]


def _flavour() -> ModuleType:
    """How paths are written here. Asked at each call, so a test can say it is Windows."""
    return ntpath if on_windows() else posixpath


def _is_file(path: str) -> bool:
    """Whether a program can be started from the file at ``path``."""
    if not os.path.isfile(path):
        return False
    return on_windows() or os.access(path, os.X_OK)


def _here() -> str | None:
    """The folder this process was started in."""
    try:
        return os.getcwd()
    except OSError:
        return None


def _real(path: str) -> str:
    """``path`` with its links followed, where this system can follow them."""
    if not os.path.isabs(path):
        return path
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _key(path: str) -> str:
    """``path`` as two spellings of one folder compare equal."""
    flavour = _flavour()
    text: str = flavour.normcase(flavour.normpath(path))
    # A disk that ignores case, as the usual ones of macOS and Windows do. On
    # one that does not, two folders are taken for one: that refuses more,
    # never less.
    return text.casefold() if sys.platform == "darwin" else text


def _spots(path: str) -> tuple[str, ...]:
    """Where ``path`` is: as it is written, and where its links lead."""
    written, followed = _key(path), _key(_real(path))
    return (written,) if written == followed else (written, followed)


def _kept_out(outside: Folders | None) -> tuple[str, ...]:
    """The folders no program is taken from, as they are compared."""
    if outside is None:
        here = _here()
        named: list[str] = [here] if here else []
    else:
        named = [os.fspath(folder) for folder in outside]
    kept: list[str] = []
    for folder in named:
        if not folder:
            continue
        for spot in _spots(folder):
            if spot not in kept:
                kept.append(spot)
    return tuple(kept)


def _within(spot: str, folder: str) -> bool:
    flavour = _flavour()
    if flavour.dirname(folder) == folder:
        # The top of a disk holds everything. A session started there keeps
        # out what lies in that folder itself, or no program could be found.
        return spot == folder
    return spot == folder or spot.startswith(folder.rstrip(flavour.sep) + flavour.sep)


def _refused(path: str, kept: tuple[str, ...]) -> bool:
    return any(_within(spot, folder) for spot in _spots(path) for folder in kept)


def inside(path: str | os.PathLike[str], folders: Folders | None = None) -> bool:
    """Whether ``path`` is one of ``folders`` or lies in one, as written or by its links.

    Left out, ``folders`` is the folder this process was started in.
    """
    return _refused(os.fspath(path), _kept_out(folders))


def names_path(variable: str) -> bool:
    """Whether an environment variable of this name is the search path."""
    return variable.upper() == "PATH" if on_windows() else variable == "PATH"


def _path_value(environ: Mapping[str, str]) -> str:
    if "PATH" in environ:
        return environ["PATH"]
    return next((value for name, value in environ.items() if names_path(name)), "")


def _named_in_full(value: str) -> Iterator[str]:
    """The folders a search path names in full, in its order.

    An entry that is empty or relative stands for a folder under the current
    one, which is the project: it is not searched.
    """
    flavour = _flavour()
    windows = flavour is ntpath
    for entry in value.split(";" if windows else ":"):
        folder = entry.strip().strip('"') if windows else entry
        if not folder or not flavour.isabs(folder):
            continue
        if windows and not ntpath.splitdrive(folder)[0]:
            continue  # ``\tools``: on whichever drive the project is
        yield folder


def _nowhere() -> str:
    """A search path that finds nothing: a path below a file names no folder, and never can."""
    if on_windows():
        return ntpath.join(sys.executable or "C:\\", "no-programs")
    return "/dev/null"


def without(value: str, outside: Folders | None = None) -> str:
    """The search path ``value`` without the folders no program is taken from.

    For a shell the engine starts for a command of its own: the names in that
    command are then looked for in the same places :func:`find` looks.
    """
    kept = _kept_out(outside)
    folders = [folder for folder in _named_in_full(value) if not _refused(folder, kept)]
    if not folders:
        # Never empty: a shell reads an empty search path as the current folder.
        return _nowhere()
    return (";" if on_windows() else ":").join(folders)


def _spellings(name: str) -> tuple[str, ...]:
    """The file names a program name stands for."""
    if not on_windows():
        return (name,)
    if name.lower().endswith(PROGRAM_SUFFIXES):
        return (name,)
    return tuple(name + suffix for suffix in PROGRAM_SUFFIXES)


def names_folder(name: str) -> bool:
    """Whether ``name`` says where its program is, not only what it is called."""
    if "/" in name:
        return True
    return on_windows() and ("\\" in name or (name[1:2] == ":" and name[0].isalpha()))


def _search(
    name: str, outside: Folders | None, environ: Mapping[str, str] | None
) -> Iterator[tuple[str, bool]]:
    """Each file on ``PATH`` that ``name`` could start, and whether it is passed over."""
    if not name or names_folder(name):
        return
    kept = _kept_out(outside)
    flavour = _flavour()
    value = _path_value(os.environ if environ is None else environ)
    for folder in _named_in_full(value):
        folder_refused = _refused(folder, kept)
        for spelling in _spellings(name):
            candidate: str = flavour.join(folder, spelling)
            if _is_file(candidate):
                yield candidate, folder_refused or _refused(candidate, kept)


def find(
    name: str, *, outside: Folders | None = None, environ: Mapping[str, str] | None = None
) -> str | None:
    """The full path of the program ``name`` starts, or ``None``.

    Args:
        name: The program, without a folder: ``git``. A name with a folder in
            it is not looked up: whoever wrote it said which file they mean.
        outside: The folders a program is never taken from: the project, and
            what else the agent's commands write. Left out, that is the
            folder this process was started in.
        environ: The environment whose ``PATH`` is searched, this process's
            when left out.
    """
    return next((path for path, refused in _search(name, outside, environ) if not refused), None)


def passed_over(
    name: str, *, outside: Folders | None = None, environ: Mapping[str, str] | None = None
) -> str | None:
    """The ``name`` that is on ``PATH`` and was not taken, for a message that says why."""
    return next((path for path, refused in _search(name, outside, environ) if refused), None)


def project(cwd: str | os.PathLike[str]) -> list[str]:
    """The folders a session in ``cwd`` keeps programs out of.

    The session's folder, and the repository it is part of: a clone arrives
    whole, whichever of its folders the session is started in. A worktree or
    a submodule is a folder of the repository it was made in, so that one
    counts too.
    """
    folders = [os.fspath(cwd)]
    start = Path(cwd)
    if not start.is_absolute():
        return folders
    try:
        for folder in (start, *start.parents):
            marker = folder / ".git"
            if not marker.exists():
                continue
            if folder != start:
                folders.append(str(folder))
            if marker.is_dir():
                break  # a repository of its own; a file names one kept elsewhere
    except OSError:
        pass
    return folders


def missing(
    name: str, *, outside: Folders | None = None, environ: Mapping[str, str] | None = None
) -> str:
    """Why ``name`` was not found, in words for the person."""
    there = passed_over(name, outside=outside, environ=environ)
    if there is None:
        return f"{name} was not found on PATH"
    return (
        f"{name} was found only at {there}, inside the project folder, where a program is "
        "never started by its name. Install it outside the project"
    )
