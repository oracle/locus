# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One writer per file at a time, and a file's line endings kept.

The file tools read a file, change the text and write it back. Two of them
on one file at the same moment (two sessions, two subagents, two terminals)
would each write over what the other had just written, and both would report
success. Taken one at a time, the second meets the first one's change: it is
applied to the new text, or refused because the file is no longer as its
session last read it. Either way nothing is lost without a word.

Inside one engine the turn-taking is a lock per file. Between two Locus Code
processes it is an advisory lock on one of a fixed set of small files under
the home folder, chosen by the path, so nothing is left beside the user's
files and the set never grows. A process that does not get its turn within
:data:`WAIT` seconds goes ahead: a change is never held up for good.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import time
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locus_code.engine.settings import home

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows: one engine's sessions still take turns
    fcntl = None  # type: ignore[assignment]

__all__ = ["WAIT", "crlf_text", "keep_line_endings", "writing"]

#: How long a change waits for another process's change to the same file.
WAIT = 10.0
#: How many lock files there are. Two paths may share one; they then take turns too.
SLOTS = 64
#: A file larger than this is not read to learn its line endings.
PEEK_MAX_BYTES = 5_000_000


@dataclass
class _Turn:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    waiting: int = 0


_TURNS: dict[str, _Turn] = {}


def _key(path: Path | str) -> str:
    return os.path.realpath(os.path.expanduser(str(path)))


@contextlib.asynccontextmanager
async def writing(paths: Iterable[Path | str]) -> AsyncIterator[None]:
    """Hold the turn to write ``paths``.

    The locks are always taken in one order, here and in every other Locus
    Code, so two holders cannot wait on each other.
    """
    keys = sorted({_key(path) for path in paths})
    async with contextlib.AsyncExitStack() as stack:
        for key in keys:
            await stack.enter_async_context(_in_this_engine(key))
        handles: list[Any] = []
        try:
            for slot in sorted({_slot(key) for key in keys}):
                handles.append(await _between_processes(slot))
            yield
        finally:
            for handle in reversed(handles):
                _release(handle)


@contextlib.asynccontextmanager
async def _in_this_engine(key: str) -> AsyncIterator[None]:
    turn = _TURNS.setdefault(key, _Turn())
    turn.waiting += 1
    try:
        async with turn.lock:
            yield
    finally:
        turn.waiting -= 1
        if not turn.waiting:
            _TURNS.pop(key, None)


def _slot(key: str) -> int:
    return int(hashlib.sha256(key.encode("utf-8", "surrogateescape")).hexdigest(), 16) % SLOTS


async def _between_processes(slot: int) -> Any:
    """The advisory lock of ``slot``, or ``None`` where there is none to be had."""
    if fcntl is None:
        return None
    try:
        folder = home() / "locks"
        folder.mkdir(parents=True, exist_ok=True)
        handle = (folder / f"{slot:02d}.lock").open("a+", encoding="utf-8")
    except OSError:
        return None
    deadline = time.monotonic() + WAIT
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() >= deadline:
                handle.close()
                return None
            await asyncio.sleep(0.01)
        except OSError:
            handle.close()
            return None
        else:
            return handle


def _release(handle: Any) -> None:
    if handle is None:
        return
    with contextlib.suppress(OSError):
        fcntl.flock(handle, fcntl.LOCK_UN)
    with contextlib.suppress(OSError):
        handle.close()


# ------------------------------------------------------------ line endings --


def _uses_crlf(path: Path) -> bool:
    """Whether most lines of the file at ``path`` end with CRLF."""
    try:
        if not path.is_file() or path.stat().st_size > PEEK_MAX_BYTES:
            return False
        data = path.read_bytes()
    except OSError:
        return False
    crlf = data.count(b"\r\n")
    return crlf > 0 and crlf * 2 >= data.count(b"\n")


def crlf_text(text: str) -> str:
    """``text`` with every line ending as CRLF."""
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def keep_line_endings(tool: str, arguments: dict[str, Any], cwd: Path) -> None:
    """Give an edit's new text the line endings of the file it goes into.

    A model writes ``\\n``. Put into a file whose lines end with CRLF, that
    leaves a file with both. The edit tool converts the new text only when the
    text it replaces spans lines; this covers the edit that turns one line
    into several. ``arguments`` is changed in place.
    """
    if tool not in ("edit", "multi_edit"):
        return
    named = arguments.get("path")
    if not isinstance(named, str) or not named:
        return
    target = Path(named).expanduser()
    if not _uses_crlf(target if target.is_absolute() else cwd / target):
        return
    if tool == "edit":
        if isinstance(arguments.get("new"), str):
            arguments["new"] = crlf_text(arguments["new"])
        return
    edits = arguments.get("edits")
    if isinstance(edits, list):
        arguments["edits"] = [
            {**edit, "new": crlf_text(edit["new"])}
            if isinstance(edit, dict) and isinstance(edit.get("new"), str)
            else edit
            for edit in edits
        ]
