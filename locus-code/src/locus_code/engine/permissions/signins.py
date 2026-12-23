# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The two places the sign-ins are stored in, and the command lines that name them.

The sign-ins to model providers are in one file of the Locus Code home folder
and the sign-ins to MCP servers in one folder of it. The file tools refuse
both. A command reaches a file by its name, and a line that only reads runs
without a question, so the gate reads each line for these two places and asks
the person first.

A line names them when one of its words, read the way the shell reads it, is
one of them:

- written out, from ``~``, from a variable, with a pattern or with braces;
- relative to a folder the line moved into with ``cd``;
- through a link that leads there, or with other capitals on a volume that
  sets capitals aside;
- as the value of an option, or as the file a ``<`` reads from.

A line also names them when it hands a folder that holds them (the home
folder, or one above it) to a command that shows what is in the files of a
folder: ``grep``, ``rg``, ``diff``, ``zcat``, ``git --no-index``,
``find -exec``, and in PowerShell ``Get-Content``, ``Select-String`` and
``Format-Hex``.

This is a reading of the line, not a sandbox. A line that puts the name
together while it runs is not a plain read: it is asked for as any command
is, and what it prints is scrubbed of the sign-ins themselves.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
import shlex
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from locus_code.engine import connections, mcpfiles, shellguard, shells
from locus_code.engine.permissions.rulesets import _fold, _ignores_case
from locus_code.engine.shellguard import powershell as powershell_guard
from locus_code.engine.shellguard.reading import _FIND_RUNS
from locus_code.engine.winpaths import bash_path, on_windows, slashed

#: How many names a pattern is followed to, and how many spellings braces are opened into.
MAX_MATCHES = 1_000
MAX_SPELLINGS = 64

#: Commands that show what is in the files under a folder they are handed.
_THROUGH_FOLDERS = frozenset({"grep", "rg", "diff", "zcat", "gzcat"})
#: The same, as PowerShell names them: each reads the files it is piped as well.
_POWERSHELL_READERS = frozenset({"get-content", "select-string", "format-hex"})
_POWERSHELL_MOVES = frozenset({"set-location", "push-location"})
#: A drive letter typed alone moves to that drive, wherever the session last was on it.
_DRIVE = re.compile(r"[a-z]:")

_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_POWERSHELL_VARIABLE = re.compile(
    r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)\}|\$(?:env:)?([A-Za-z_][A-Za-z0-9_]*)", re.I
)
_PATTERN = re.compile(r"[*?\[]")
_SEQUENCE = re.compile(r"\{[^{},]*\.\.[^{},]*\}")
#: The innermost ``{a,b}`` of a word. ``${HOME}`` has no comma and is not one.
_CHOICES = re.compile(r"\{([^{}]*,[^{}]*)\}")
_SEPARATORS = re.compile(r"[/\\]")
#: A drive as Git Bash writes it: ``/c/Users`` is ``C:\Users``.
_GIT_BASH_DRIVE = re.compile(r"^/(?:cygdrive/)?([A-Za-z])(?:/|$)")


def _real(path: str | Path) -> str | None:
    """``path`` with its links followed, or ``None`` when it cannot be a path."""
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return None


def _existing(path: str) -> str:
    """The nearest folder at or above ``path`` that exists."""
    at = Path(path)
    while not at.is_dir() and at != at.parent:
        at = at.parent
    return str(at)


def _under(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def written() -> tuple[str, str]:
    """The file and the folder, as the home folder's own name spells them."""
    return str(connections.path()), str(mcpfiles.tokens_dir())


@dataclass(frozen=True)
class Places:
    """The file and the folder, as they are now, under each name they go by."""

    #: The file of provider sign-ins and the folder of MCP sign-ins, links followed.
    file: str
    folder: str
    #: Both as the settings name them, before links are followed.
    written: tuple[str, str]
    #: Whether the volume they are on sets capitals aside.
    folds: bool

    @classmethod
    def now(cls) -> Places | None:
        names = written()
        file, folder = _real(names[0]), _real(names[1])
        if file is None or folder is None:
            return None
        return cls(file, folder, names, _ignores_case(_existing(folder)))

    def _as_compared(self, path: str) -> str:
        return _fold(path) if self.folds else path

    def which(self, path: str | Path) -> str | None:
        """``"provider"`` or ``"mcp"`` when ``path`` is one of the places, else ``None``."""
        real = _real(path)
        if real is None:
            return None
        real = self._as_compared(real)
        if real == self._as_compared(self.file):
            return "provider"
        folder = self._as_compared(self.folder)
        if real == folder or _under(real, folder):
            return "mcp"
        return None

    def held_by(self, path: str | Path) -> bool:
        """Whether ``path`` is a folder that one of the places is in."""
        real = _real(path)
        if real is None:
            return False
        real = self._as_compared(real)
        return any(_under(self._as_compared(place), real) for place in (self.file, self.folder))

    def names(self) -> list[str]:
        """Every file that holds a sign-in, and the folder, by each of their names."""
        found = [self.file, self.folder, *self.written]
        for folder in (self.folder, self.written[1]):
            try:
                entries = islice(os.scandir(folder), MAX_MATCHES)
                found += [entry.path for entry in entries]
            except OSError:
                continue
        return list(dict.fromkeys(found))

    def spelled_in(self, source: str) -> bool:
        """Whether ``source`` spells one of the places out, wherever on the line."""
        names: tuple[str, ...] = (self.file, self.folder, *self.written)
        if on_windows():
            # One separator, and the drive as Windows and as Git Bash write it.
            source = source.replace("\\", "/")
            names = tuple(s for name in names for s in (slashed(name), bash_path(name)))
        source = self._as_compared(source)
        return any(self._as_compared(name) in source for name in names)

    def matched_by(self, pattern: str) -> bool:
        """Whether ``pattern`` covers one of the places, read loosely: ``*`` crosses folders."""
        pattern = self._as_compared(pattern)
        return any(fnmatch.fnmatchcase(self._as_compared(name), pattern) for name in self.names())

    def looks_like(self, word: str) -> bool:
        """Whether a word that cannot be followed ends in the name of one of the places."""
        parts = [self._as_compared(part) for part in _SEPARATORS.split(word) if part]
        if not parts:
            return False
        file = self._as_compared(os.path.basename(self.file))
        folder = self._as_compared(os.path.basename(self.folder))
        return fnmatch.fnmatchcase(file, parts[-1]) or any(
            fnmatch.fnmatchcase(folder, part) for part in parts
        )


def which(path: Path) -> str | None:
    """Which sign-ins ``path`` holds: ``"provider"``, ``"mcp"``, or ``None`` for neither."""
    places = Places.now()
    return places.which(path) if places is not None else None


def held_by(folder: Path) -> bool:
    """Whether the stored sign-ins are somewhere under ``folder``."""
    places = Places.now()
    return places is not None and places.held_by(folder)


# ------------------------------------------------------------- words --


def _braced(word: str) -> list[str]:
    """``word`` with its ``{a,b}`` groups opened. A ``{1..3}`` becomes a pattern.

    Past :data:`MAX_SPELLINGS` the groups left are read as patterns too: that
    covers every word they could have been opened into.
    """
    done: list[str] = []
    waiting = [_SEQUENCE.sub("*", word)]
    while waiting and len(done) + len(waiting) <= MAX_SPELLINGS:
        text = waiting.pop()
        found = _CHOICES.search(text)
        if found is None:
            done.append(text)
            continue
        for choice in found.group(1).split(","):
            waiting.append(text[: found.start()] + choice + text[found.end() :])
    for text in waiting:
        while _CHOICES.search(text):
            text = _CHOICES.sub("*", text)
        done.append(text)
    return done


def _values(word: str, *, powershell: bool) -> list[str]:
    """The word, and the value it carries when it is an option."""
    found = [word]
    if powershell:
        if word.startswith("-") and ":" in word:
            found.append(word.split(":", 1)[1])
        # A path may name its provider first: ``FileSystem::C:\...``.
        found += [value.rsplit("::", 1)[-1] for value in list(found) if "::" in value]
        return found
    if "=" in word:
        found.append(word.split("=", 1)[1])
    if word.startswith("-") and not word.startswith("--") and len(word) > 2:
        found.append(word[2:])
    return found


def _environment(name: str, *, powershell: bool) -> str | None:
    value = os.environ.get(name)
    if value is None and powershell:
        wanted = name.lower()
        value = next((v for k, v in os.environ.items() if k.lower() == wanted), None)
    return value


def _filled(word: str, at: Path | None, *, powershell: bool) -> str | None:
    """``word`` with its variables and its ``~`` filled in; ``None`` when one is not known."""
    unknown = False

    def value(found: re.Match[str]) -> str:
        nonlocal unknown
        name = found.group(1) or found.group(2)
        if (name.lower() == "pwd") if powershell else (name == "PWD"):
            if at is None:
                unknown = True
                return ""
            return str(at)
        if powershell and name.lower() == "home":
            return str(Path.home())
        known = _environment(name, powershell=powershell)
        if known is None and name == "HOME":
            return str(Path.home())  # Git Bash sets it for the shell it starts
        if known is None:
            unknown = True
            return ""
        return known

    filled = (_POWERSHELL_VARIABLE if powershell else _VARIABLE).sub(value, word)
    if unknown or "$" in filled:
        return None
    if powershell and not on_windows():
        filled = filled.replace("\\", "/")
    if not powershell and on_windows():
        drive = _GIT_BASH_DRIVE.match(filled)
        if drive is not None:
            filled = f"{drive.group(1)}:/{filled[drive.end() :]}"
    if filled.startswith("~"):
        try:
            filled = os.path.expanduser(filled)
        except (OSError, ValueError, RuntimeError):
            return None
        if filled.startswith("~"):
            return None
    return filled


def _spellings(word: str, at: Path | None, *, powershell: bool) -> Iterator[str | None]:
    """Each path ``word`` may stand for, made absolute. ``None`` for one that cannot be told."""
    for value in _values(word, powershell=powershell):
        for opened in [value] if powershell else _braced(value):
            if not opened:
                continue
            filled = _filled(opened, at, powershell=powershell)
            if filled is None:
                yield None
            elif os.path.isabs(filled):
                yield filled
            elif at is None:
                yield None
            else:
                yield os.path.join(str(at), filled)


def _names_them(
    word: str, at: Path | None, places: Places, *, folders: bool, powershell: bool
) -> bool:
    """Whether ``word`` names one of the places, or with ``folders`` a folder that holds one."""
    untold = False
    for path in _spellings(word, at, powershell=powershell):
        if path is None:
            untold = True
            continue
        if not _PATTERN.search(path):
            if places.which(path) or (folders and places.held_by(path)):
                return True
            continue
        if "**" in path and places.matched_by(path):
            return True
        try:
            # A ``*`` of PowerShell covers a name that starts with a dot; a shell's does not.
            matches = islice(glob.iglob(path, include_hidden=powershell), MAX_MATCHES)
            for found in matches:
                if places.which(found) or (folders and places.held_by(found)):
                    return True
        except (OSError, ValueError, re.error):
            if places.matched_by(path):
                return True
    return untold and places.looks_like(word)


def _moved(at: Path | None, operands: Sequence[str], *, powershell: bool) -> Path | None:
    """The folder a ``cd`` with these operands leads to; ``None`` when it cannot be told."""
    named = [word for word in operands if not word.startswith("-")]
    if not named:
        # ``cd`` alone goes home; ``Set-Location`` alone stays, and ``cd -`` goes back.
        if operands:
            return None
        return at if powershell else Path.home()
    filled = _filled(named[0], at, powershell=powershell)
    if filled is None or _PATTERN.search(filled):
        return None
    if os.path.isabs(filled):
        return Path(os.path.normpath(filled))
    if at is None:
        return None
    real = _real(os.path.join(str(at), filled))
    return Path(real) if real is not None else None


# ------------------------------------------------------------- lines --


def _has_paths(arguments: Sequence[str]) -> bool:
    """Whether a ``grep`` or ``rg`` was told where to search. Unsure means no.

    A word straight after an option may be that option's value, so it is not
    counted, and the first word counted is the pattern unless an option gave
    one. With nothing left, the search is of the folder the line is in.
    """
    counted = 0
    given = ended = after_option = False
    for argument in arguments:
        if not ended and argument == "--":
            ended, after_option = True, False
            continue
        if not ended and argument.startswith("-") and len(argument) > 1:
            long = argument.startswith("--")
            if argument.split("=", 1)[0] in ("--regexp", "--file") or (
                not long and argument[-1] in "ef"
            ):
                given = True
            after_option = True
            continue
        if ended or not after_option:
            counted += 1
        after_option = False
    return counted > (0 if given else 1)


def _through_folders(name: str, arguments: Sequence[str]) -> tuple[bool, bool]:
    """Whether the command shows what is in a folder's files, and searches where it stands."""
    if name == "rg" and "--files" in arguments:
        return False, False  # the names of the files, not what is in them
    if name in _THROUGH_FOLDERS:
        return True, name in ("grep", "rg") and not _has_paths(arguments)
    if name == "git":
        through = any(a in ("--no-index", "--untracked") for a in arguments)
        return through, through
    if name == "find":
        through = any(a in _FIND_RUNS for a in arguments)
        return through, through
    return False, False


def _posix(line: shellguard.Line, cwd: Path, places: Places) -> bool:
    at: Path | None = cwd
    for program, arguments in line.programs:
        name = program.rsplit("/", 1)[-1]
        through, where_it_stands = _through_folders(name, arguments)
        for word in arguments:
            if _names_them(word, at, places, folders=through, powershell=False):
                return True
        if where_it_stands and at is not None and places.held_by(at):
            return True
        if name == "cd":
            at = _moved(at, arguments, powershell=False)
    if any(_names_them(word, at, places, folders=False, powershell=False) for word in line.inputs):
        return True
    return _nested(line, cwd, places, powershell=False)


def _nested(line: shellguard.Line, cwd: Path, places: Places, *, powershell: bool) -> bool:
    """The same for the commands found inside a substitution or handed to a shell or a wrapper.

    A line that is nothing but its own commands has none: each was read above.
    """
    if line.plain and len(line.candidates) <= len(line.programs):
        return False
    for candidate in line.candidates:
        try:
            words = shlex.split(candidate)
        except ValueError:
            continue
        for word in words[1:]:
            if _names_them(word, cwd, places, folders=False, powershell=powershell):
                return True
    return False


def _powershell(line: shellguard.Line, cwd: Path, places: Places) -> bool:
    names = [powershell_guard.canonical(words[0]) for words in line.commands if words]
    # A reader takes the files of a folder from the command piped into it.
    through = any(name in _POWERSHELL_READERS for name in names)
    at: Path | None = cwd
    moved = False
    for words in line.commands:
        if not words:
            continue
        first, arguments = words[0], words[1:]
        name = powershell_guard.canonical(first)
        # A program of the system reads through folders as it does in any shell.
        native, where_it_stands = _through_folders(name, arguments)
        for word in arguments:
            if _names_them(word, at, places, folders=through or native, powershell=True):
                return True
        if where_it_stands and at is not None and places.held_by(at):
            return True
        if name in _POWERSHELL_READERS and moved and (at is None or places.held_by(at)):
            return True
        lowered = first.lower()
        if name in _POWERSHELL_MOVES:
            at, moved = _moved(at, arguments, powershell=True), True
        elif lowered == "cd.." and at is not None:
            at, moved = at.parent, True
        elif lowered in ("cd..", "cd\\") or name == "pop-location" or _DRIVE.fullmatch(lowered):
            at, moved = None, True
    return _nested(line, cwd, places, powershell=True)


def reaches(line: shellguard.Line, language: str, cwd: Path) -> bool:
    """Whether the command line ``line``, run in ``cwd``, names where the sign-ins are stored."""
    if line.too_long:
        return False
    places = Places.now()
    if places is None:
        return False
    if places.spelled_in(line.source):
        return True
    if language == shells.POWERSHELL:
        return _powershell(line, cwd, places)
    return _posix(line, cwd, places)
