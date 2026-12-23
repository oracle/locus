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
from collections.abc import Iterable, Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import GIT_PROTECTED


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


def _git_folders(root: Path) -> list[Path]:
    """The git folders ``root`` is kept in: its own, and the one a worktree shares.

    Read from the files, without running git: this is asked before every
    command.
    """
    for folder in (root, *root.parents):
        marker = folder / ".git"
        try:
            mode = marker.lstat().st_mode
        except OSError:
            continue
        if stat.S_ISDIR(mode):
            return [_real(marker)]
        if not stat.S_ISREG(mode):
            return []
        try:
            first = marker.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        except (OSError, IndexError):
            return []
        if not first.startswith("gitdir:"):
            return []
        own = _real(folder / first[len("gitdir:") :].strip())
        found = [own]
        with contextlib.suppress(OSError, IndexError):
            shared = (own / "commondir").read_text(encoding="utf-8").splitlines()[0].strip()
            common = _real(own / shared)
            if common != own:
                found.insert(0, common)
        return found
    return []


def _git_internal(parts: Sequence[str]) -> bool:
    """Whether ``parts`` name the hooks or the configuration of a git folder.

    Of any git folder inside the project: a repository in a subfolder is one
    git may be run in later, outside the sandbox.
    """
    lowered = [part.lower() for part in parts]
    return any(
        part == ".git" and lowered[at + 1] in GIT_PROTECTED for at, part in enumerate(lowered[:-1])
    )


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


def _shell(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"
