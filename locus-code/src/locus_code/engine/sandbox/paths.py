# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Paths as the sandbox sees them: resolved, compared, and the folders git keeps its own
files in.
"""

from __future__ import annotations

import contextlib
import os
import re
import stat
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import (
    GIT_OPEN_FILES,
    GIT_OPEN_FOLDERS,
    GIT_OPEN_INFO,
    MAX_GIT_FOLDERS,
)


def _real(path: Path | str) -> Path:
    """``path`` the way the system names it: symlinks followed as far as it exists."""
    return Path(os.path.realpath(os.path.expanduser(str(path))))


def _there(path: Path | str) -> bool:
    """Whether ``path`` exists. What lies in a folder this user cannot look into is not there."""
    return os.path.exists(path)


def _folder(path: Path | str) -> bool:
    """Whether ``path`` is a folder, on the same terms."""
    return os.path.isdir(path)


def _within(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _unique(paths: Iterable[Path]) -> tuple[Path, ...]:
    return tuple(dict.fromkeys(paths))


def _listed(items: Iterable[object]) -> str:
    texts = [str(item) for item in items]
    if len(texts) <= 1:
        return "".join(texts)
    return ", ".join(texts[:-1]) + " and " + texts[-1]


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def _short(path: Path, user_home: Path) -> str:
    with contextlib.suppress(ValueError):
        return "~/" + path.relative_to(user_home).as_posix()
    return str(path)


def _temp_folders() -> list[Path]:
    """The temp folders of this machine, each once, by its real name."""
    found = [Path("/tmp"), Path("/var/tmp"), Path(tempfile.gettempdir())]
    named = os.environ.get("TMPDIR")
    if named:
        found.append(Path(named))
    real = [_real(path) for path in found]
    if sys.platform == "darwin":
        # Next to a person's temp folder macOS keeps their cache folder, where
        # the compiler and the developer tools write.
        for path in list(real):
            if path.name == "T" and path.parent.parent.parent.name == "folders":
                real.append(path.parent / "C")
    return [path for path in dict.fromkeys(real) if _folder(path)]


def _first_line(path: Path) -> str | None:
    """The first line of a small file, or ``None`` when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.readline(4096).strip()
    except OSError:
        return None


def _same(one: Path, other: Path) -> bool:
    """Whether two paths name one place, however each is spelled."""
    if _real(one) == _real(other):
        return True
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


_SECTION = re.compile(r"^\s*\[\s*([A-Za-z0-9.-]+)")


_WORKTREE = re.compile(r"^\s*worktree\s*=\s*(.+?)\s*$", re.IGNORECASE)


def _works_in(git_folder: Path, folder: Path) -> bool:
    """Whether ``git_folder`` says in its configuration that it works in ``folder``.

    The git folder of a submodule, or one kept apart from its work folder,
    names that folder as ``core.worktree``.
    """
    try:
        with open(git_folder / "config", encoding="utf-8", errors="replace") as handle:
            lines = handle.read(262144).splitlines()
    except OSError:
        return False
    section = ""
    for line in lines:
        header = _SECTION.match(line)
        if header is not None:
            section = header.group(1).lower()
            continue
        found = _WORKTREE.match(line) if section == "core" else None
        if found is not None:
            named = found.group(1).strip().strip('"')
            if named and _same(git_folder / os.path.expanduser(named), folder):
                return True
    return False


def _pointed(folder: Path, marker: Path) -> list[Path]:
    """The git folders the ``.git`` file ``marker`` of ``folder`` leads to.

    The file names a folder. That folder is this checkout's only when it says
    so itself: the folder git keeps for a worktree names the ``.git`` file it
    belongs to, and lies in the git folder it shares; the git folder of a
    submodule names its work folder. A folder that a ``.git`` file merely
    points at is not taken, so it is not opened for writing.
    """
    first = _first_line(marker)
    if first is None or not first.startswith("gitdir:"):
        return []
    own = _real(folder / first[len("gitdir:") :].strip())
    if not _folder(own):
        return []
    back = _first_line(own / "gitdir")
    if back:
        if not _same(own / back, marker):
            return []
        shared = _first_line(own / "commondir")
        if not shared:
            return []
        common = _real(own / shared)
        if own.parent.name != "worktrees" or own.parent.parent != common:
            return []
        return [common, own]
    return [own] if _works_in(own, folder) else []


def _git_folders(root: Path) -> list[Path]:
    """The git folders ``root`` is kept in: its own, and the one a worktree shares.

    Read from the files, without running git: this is asked before every
    command. A ``.git`` that is a link is what the link leads to.
    """
    for folder in (root, *root.parents):
        marker = folder / ".git"
        try:
            mode = marker.lstat().st_mode
            if stat.S_ISLNK(mode):
                mode = marker.stat().st_mode
        except OSError:
            if os.path.lexists(marker):
                return []
            continue
        if stat.S_ISDIR(mode):
            found = _real(marker)
            # Through a link, a folder elsewhere counts only when it says it
            # works here.
            if _within(found, folder) or _works_in(found, folder):
                return [found]
            return []
        if stat.S_ISREG(mode):
            return _pointed(folder, marker)
        return []
    return []


def _inner_git_folders(folder: Path) -> tuple[list[Path], list[Path], bool]:
    """The git folders kept inside the git folder ``folder``.

    Returns the folders of its worktrees (``worktrees/<name>``), the git
    folders of its submodules (under ``modules``, and under the ``modules``
    of each of those), and whether every one was found: the search stops at
    :data:`MAX_GIT_FOLDERS`.
    """
    worktrees: list[Path] = []
    modules: list[Path] = []
    left = [MAX_GIT_FOLDERS * 8]

    def folders(where: Path) -> list[Path]:
        try:
            with os.scandir(where) as entries:
                found = [
                    Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)
                ]
        except OSError:
            return []
        return sorted(found)

    def submodules(where: Path, deeper: int) -> bool:
        for entry in folders(where):
            left[0] -= 1
            if left[0] < 0 or len(modules) >= MAX_GIT_FOLDERS:
                return False
            if os.path.lexists(entry / "HEAD"):
                modules.append(entry)
                if not submodules(entry / "modules", 4):
                    return False
            elif deeper > 0 and not submodules(entry, deeper - 1):
                # A submodule's name can hold a slash: its folder lies deeper.
                return False
        return True

    complete = submodules(folder / "modules", 4)
    for entry in folders(folder / "worktrees"):
        if len(worktrees) >= MAX_GIT_FOLDERS:
            return worktrees, modules, False
        worktrees.append(entry)
        complete = submodules(entry / "modules", 4) and complete
    return worktrees, modules, complete


_FOLDERS = "|".join(GIT_OPEN_FOLDERS)


#: Inside a git folder, what a command writes. One text for the profile of
#: macOS and for :func:`_git_open`: no escapes, nothing either reads apart.
GIT_OPEN = (
    f"(worktrees/[^/]+/)?(({_FOLDERS})(/.*)?|{GIT_OPEN_FILES}"
    f"|info/({'|'.join(GIT_OPEN_INFO)})[^/]*)"
)


#: What is made once and then left: the folder git keeps for a new worktree,
#: and in it the two files that name where it belongs.
GIT_ONCE = "worktrees(/[^/]+(/(commondir|gitdir))?)?"


#: Without regard to case, as the system sandbox of macOS reads it.
_GIT_OPEN = re.compile(GIT_OPEN, re.IGNORECASE)


_GIT_ONCE = re.compile(GIT_ONCE)


_GIT_HELD = re.compile(
    r"((worktrees/[^/]+/)?(hooks|config|config\.worktree|info/attributes)|commondir|gitdir)(/|$)"
)


_WORKTREE_HELD = re.compile(
    r"\.locus/worktrees/[^/]+/\.locus/(settings\.json|settings\.local\.json)(/|$)"
)


_WORKTREE_PINNED = re.compile(r"\.locus/worktrees(/[^/]+(/\.locus)?)?")


def _git_rest(parts: Sequence[str]) -> list[str]:
    """For each ``.git`` among ``parts``, the path that follows it.

    Of any git folder inside the project: a repository in a subfolder is one
    git may be run in later, outside the sandbox.
    """
    return ["/".join(parts[at + 1 :]) for at, part in enumerate(parts) if part.lower() == ".git"]


def _git_held(rest: str) -> bool:
    """Whether ``rest``, a path inside a git folder, is one git follows or runs."""
    return _GIT_HELD.match(rest.lower()) is not None


def _git_once(rest: str) -> bool:
    """Whether ``rest`` is made once and then left as it is."""
    return _GIT_ONCE.fullmatch(rest.lower()) is not None


def _git_open(rest: str) -> bool:
    """Whether ``rest`` is part of git's own store and state."""
    return _GIT_OPEN.fullmatch(rest) is not None


def _worktree_held(parts: Sequence[str]) -> bool:
    """Whether ``parts``, from the project folder, name the settings of one of its worktrees."""
    return _WORKTREE_HELD.match("/".join(parts).lower()) is not None


def _worktree_pinned(parts: Sequence[str]) -> bool:
    """Whether ``parts`` name a worktree of the project, or the folder its settings are in."""
    return _WORKTREE_PINNED.fullmatch("/".join(parts).lower()) is not None


_SUBMODULE_PATH = re.compile(r"^\s*path\s*=\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def _pointers(root: Path) -> list[Path]:
    """The ``.git`` files the project is known to hold: of its submodules and its worktrees.

    Each names a git folder, so rewriting one would name another.
    """
    found: list[Path] = []
    try:
        with open(root / ".gitmodules", encoding="utf-8", errors="replace") as handle:
            named = _SUBMODULE_PATH.findall(handle.read(262144))
    except OSError:
        named = []
    for text in named[:MAX_GIT_FOLDERS]:
        marker = root / text.strip().strip('"') / ".git"
        if _within(_real(marker.parent), root):
            found.append(marker)
    return [marker for marker in found if _is_file(marker)]


def _is_file(path: Path) -> bool:
    """Whether ``path`` is a file of its own, not a link to one."""
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _spelled(path: Path) -> Path:
    """``path`` with the folder it is in resolved, and its own name kept.

    A name that is a link is one thing, and what the link leads to another:
    removing the link does not touch the file.
    """
    return _real(path.parent) / path.name


_HOOKS_PATH = re.compile(r"^\s*hookspath\s*=\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def _hooks_path(git_folder: Path, root: Path) -> Path | None:
    """Where the repository says its hooks are, when it names another folder."""
    try:
        text = (git_folder / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = _HOOKS_PATH.search(text)
    if found is None:
        return None
    named = found.group(1).strip().strip('"')
    if not named:
        return None
    path = Path(os.path.expanduser(named))
    return _real(path if path.is_absolute() else root / path)


def _program(name: str, usable: Callable[[Path], bool] = lambda path: True) -> str | None:
    """The program ``name`` by its full path, from the ``PATH`` of this process.

    Only an entry of the ``PATH`` that is itself a full path is looked into:
    one that is not is read from wherever the process happens to be, which is
    the project. Of the programs found, the first that ``usable`` accepts.
    """
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if not os.path.isabs(entry):
            continue
        found = Path(entry) / name
        if found.is_file() and os.access(found, os.X_OK) and usable(found):
            return str(found)
    return None


def _shell(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"
