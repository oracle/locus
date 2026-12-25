# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""File targets: the paths a call names, how a rule matches them, and the targets that are
never safe.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import (
    PermissionMatch,
)

from locus_code.engine import render
from locus_code.engine import settings as settings_mod
from locus_code.engine.permissions import later, signins
from locus_code.engine.permissions.base import (
    FILE_TOOLS,
    PATH_READERS,
    READ_TOOLS,
    RUNS_LATER,
    Decision,
    Pending,
)
from locus_code.engine.permissions.rulesets import (
    _decides,
    _fold,
    _ignores_case,
    _Paths,
    _strictest,
    _Views,
)
from locus_code.engine.winpaths import odd_name, on_windows

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


_PATCH_FILE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+?)\s*$", re.MULTILINE)


_PATCH_MOVE = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.MULTILINE)


#: A line of ``grep`` output: ``name:number: text``.
_GREP_LINE = re.compile(r"^(.+?):(\d+): ")


#: Added to a search that found nothing, when a rule keeps some files from being read.
GREP_NOTE = " (files that a permission rule keeps from being read were not searched)"


def _odd_file(mode: int) -> str:
    """What a file that is neither a regular file nor a directory is, in words."""
    if stat.S_ISFIFO(mode):
        return "a named pipe (FIFO)"
    if stat.S_ISSOCK(mode):
        return "a socket"
    if stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
        return "a device"
    return "not a regular file"


def _target(path: str, cwd: Path) -> Path:
    """The file a tool acts on when it is given ``path``, before links are followed.

    A file tool takes a path from the project folder and gives ``~`` no
    meaning: ``~/notes`` is a folder named ``~`` there. The gate reads a path
    the same way, so that the file it weighs is the file the tool opens.
    """
    target = Path(path)
    return target if target.is_absolute() else cwd / target


def _written(tool: str, arguments: Mapping[str, Any], cwd: Path) -> list[Path]:
    """The files a call to ``tool`` writes: what it must hold its turn for."""
    if tool not in FILE_TOOLS:
        return []
    if tool == "apply_patch":
        text = str(arguments.get("input", ""))
        named = [path for _, path in _PATCH_FILE.findall(text)] + _PATCH_MOVE.findall(text)
    else:
        named = [str(arguments.get("path") or "")]
    return [_target(name, cwd) for name in named if name]


def _runs_later(self: PermissionGate, call: Pending) -> str | None:
    """What a file tool's call would change that decides what is run later, if anything."""
    for target in _written(call.tool, call.arguments, self.cwd):
        found = later.decides_what_runs(target, self.cwd)
        if found is not None:
            return found
    return None


def _weighed_change(self: PermissionGate, call: Pending) -> Pending:
    """A file tool's call, tagged when it changes a file that decides what is run later."""
    if RUNS_LATER in call.tags or self._runs_later(call) is None:
        return call
    return replace(call, tags=call.tags | {RUNS_LATER})


def _is_utf8(path: str) -> bool:
    """Whether a regular file decodes as UTF-8 from its first byte to its last."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(path, "rb") as handle:
            while chunk := handle.read(1 << 20):
                decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    except OSError:
        return True  # unreadable: the tool reports that itself
    return True


#: What a model is told after a patch it wrote was rejected. Two things go
#: wrong without it: the same malformed patch is sent again, and the other
#: changes the patch carried (a file to delete, a file to add) are taken as done.
PATCH_HELP = (
    "\nNothing was changed: a patch applies completely or not at all, so no file named in it "
    "was updated, created or deleted. Inside a hunk every line begins with one of three "
    "characters: a space (unchanged), '-' (removed) or '+' (added). That includes blank lines "
    "and every line of a multi-line addition. Correct the patch, or make the same changes "
    "with edit, write or bash."
)


def _explained(tool: str, result: Any) -> Any:
    """``result``, with what to do next when it is a rejected patch."""
    if tool == "apply_patch" and isinstance(result, str) and result.startswith("patch not applied"):
        return result + PATCH_HELP
    return result


def _is_administrators(path: Path) -> bool:
    """Whether ``path`` is the administrator's settings file, or in the folder it is kept in."""
    folder = settings_mod.managed_file().parent
    with contextlib.suppress(OSError, ValueError):
        return path.resolve().is_relative_to(folder.resolve())
    return False


def _names(self: PermissionGate, path: str) -> tuple[list[str], list[str]]:
    """The names one path goes by: as given and with links followed, then case-folded.

    The folded names are empty on a volume that tells ``A`` from ``a``.
    """
    target = _target(path, self.cwd)
    names = [str(target)]
    # The file system follows a link before it applies the ``..`` after it.
    real = os.path.realpath(str(target))
    if real != os.path.normpath(str(target)):
        names.append(real)
    at = Path(real)
    while not at.is_dir() and at != at.parent:
        at = at.parent
    folded = list(dict.fromkeys(_fold(name) for name in names))
    return names, folded if _ignores_case(str(at)) else []


def _path_match(self: PermissionGate, paths: _Paths, tool: str, path: str) -> Any:
    """The rule that decides ``path``, weighed under every name the path has.

    A deny under any name refuses and an ask under any name asks. An
    allow holds only if the rules allow the path under each of its names.
    """
    if not len(paths.spelled[0]):
        return None
    names, folded_names = self._names(path)
    answers = [[_decides(rules, tool, name) for rules in paths.spelled] for name in names]
    answers += [[_decides(rules, tool, name) for rules in paths.folded] for name in folded_names]
    found = _strictest(match for answer in answers for match in answer)
    if found is None:
        allowed = [next((m for m in answer if m is not None), None) for answer in answers]
        if not allowed or any(m is None for m in allowed):
            return None
        found = allowed[0]
    # Report the rule as it is written in the settings, not as it was matched.
    return PermissionMatch(outcome=found.outcome, rule=paths.written.get(found.rule, found.rule))


def _file_match(self: PermissionGate, views: _Views, tool: str, path: str) -> Any:
    """The rule for changing ``path``: its own, or a ``Read`` rule that limits it.

    A change is shown as a diff of the file's text, so a file the rules
    keep from being read is kept from being changed through these tools.
    """
    own = self._path_match(views.paths, tool, path)
    limit = self._path_match(views.limit_paths, "read", path)
    return _strictest((own, limit)) or own


def _match(self: PermissionGate, views: _Views, call: Pending) -> Any:
    """The rule in ``views`` that decides ``call``, or ``None``. Not for ``bash``."""
    tool, args = call.tool, call.arguments
    if tool in READ_TOOLS:
        return self._path_match(views.paths, "read", str(args.get("path") or "."))
    if tool in PATH_READERS:
        # A rule for the tool itself, and the rules for reading the file it
        # is pointed at. A deny or an ask from either holds.
        own = views.rules.match(tool)
        named = str(args.get("path") or "")
        read = self._path_match(views.paths, "read", os.path.expanduser(named)) if named else None
        return _strictest((own, read)) or own or read
    if tool == "apply_patch":
        # A patch names several files; the strictest answer among them holds.
        paths = render.patch_paths(str(args.get("input", "")))
        matches = [self._file_match(views, "edit", p) for p in paths]
        strict = _strictest(matches)
        if strict is not None:
            return strict
        if matches and all(m is not None and m.outcome == "allow" for m in matches):
            return matches[0]
        return None
    if tool in FILE_TOOLS:
        return self._file_match(views, tool, str(args.get("path", "")))
    if tool == "web_fetch":
        return views.rules.match("web_fetch", url=str(args.get("url", "")))
    return views.rules.match(tool)


def _unsafe_target(self: PermissionGate, call: Pending) -> Decision | None:
    """Why a file tool must not run on what it was pointed at, if it must not.

    Opening a named pipe, a socket or a device can block for ever, and
    nothing downstream has a timeout for it. The tools that change a file
    read it as UTF-8 with replacement characters and write the result
    back, which damages every byte that was not UTF-8.
    """
    tool, args = call.tool, call.arguments
    targets: list[tuple[str, bool]]
    if tool == "apply_patch":
        text = str(args.get("input", ""))
        targets = [(path, how != "Delete") for how, path in _PATCH_FILE.findall(text)]
        # The place a file is moved to is written like a file the patch adds.
        targets += [(path, True) for path in _PATCH_MOVE.findall(text)]
    elif tool in FILE_TOOLS:
        targets = [(str(args.get("path") or ""), True)]
    elif tool in ("read", "grep"):
        targets = [(str(args.get("path") or ""), False)]
    else:
        return None
    for path, changes in targets:
        if not path:
            continue
        full = str(_target(path, self.cwd))
        # What the tool opens: it resolves the path without asking that every
        # folder on the way exists, so a step back out of a missing folder
        # still leads somewhere.
        opened = os.path.realpath(full)
        odd = odd_name(full) if on_windows() else None
        if odd:
            return Decision(
                "deny",
                f"{path} is {odd}",
                by="guard",
                say=(
                    f"Refused: {path} is {odd}. Windows would open something else than the "
                    f"file this name reads as, so {tool} does not take it. Nothing was read "
                    "or changed. Name the file itself."
                ),
            )
        if changes and _is_administrators(Path(full)):
            return Decision(
                "deny",
                "it is the administrator's settings for this machine",
                by="guard",
                say=(
                    f"Refused: {path} holds the settings the administrator of this machine "
                    "enforces, and is not for the agent to change. Nothing was changed. Do "
                    "not try another way: tell the person what you wanted to change and why."
                ),
            )
        held = signins.which(Path(full))
        if held == "provider":
            return Decision(
                "deny",
                "it is where the sign-ins are stored",
                by="guard",
                say=(
                    f"Refused: {path} holds the person's sign-ins to model providers and is "
                    "not for the agent to read or change. Nothing was read or changed. Do "
                    "not try another way: a sign-in is managed by the person, with /login "
                    "and /logout."
                ),
            )
        if held == "mcp":
            return Decision(
                "deny",
                "it is where the sign-ins to MCP servers are stored",
                by="guard",
                say=(
                    f"Refused: {path} holds the person's sign-in to an MCP server and is "
                    "not for the agent to read or change. Nothing was read or changed. Do "
                    "not try another way: a sign-in is managed by the person, with /mcp "
                    "login and /mcp logout."
                ),
            )
        try:
            mode = os.stat(opened).st_mode
        except (OSError, ValueError):
            continue  # missing or out of reach: the tool says so itself
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            what = _odd_file(mode)
            return Decision(
                "deny",
                f"{path} is {what}, not a regular file",
                by="guard",
                say=(
                    f"Refused: {path} is {what}, not a regular file, and {tool} works on "
                    "regular files only: opening it could block for ever. Nothing was read "
                    "or changed. Do not retry it with this tool."
                ),
            )
        if changes and not _is_utf8(opened):
            return Decision(
                "deny",
                f"{path} is not UTF-8 text",
                by="guard",
                say=(
                    f"Refused: {path} is not valid UTF-8 text (it is in another encoding, or "
                    f"it is binary), and {tool} would rewrite every byte it cannot decode, "
                    "damaging the file. Nothing was changed. To change this file use bash "
                    "with a program that works on bytes or is told the encoding, for "
                    "example perl -pi -e, or python3 opening the file with its encoding. "
                    "Tell the user the file is not UTF-8."
                ),
            )
    return None
