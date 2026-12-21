# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Going back: ``/rewind`` returns a session to the point before a turn.

Two things are put back. The conversation the model remembers comes from a
copy of it saved as each turn starts (an SDK checkpoint under its own name).
The files come from a journal: the SDK harness reports every file it is about
to change, with the content before and after, and the journal keeps those per
turn so they can be undone newest first.

Only what the file tools changed is journaled. What a command did (``bash``)
is not known to the harness and is not undone. A file that changed again
after the agent's change, by a person or a program, is left as it is and
named: undoing it would destroy work that is not the agent's.

Layout, under the session's directory::

    rewind/
        turns.json      the turns that can be gone back to, oldest first
        turn-<n>.jsonl  the file changes of turn n, in order
        states/         the conversation as it was before each turn
"""

from __future__ import annotations

import contextlib
import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

#: How many turns back a session can go.
KEPT_TURNS = 30
#: A file larger than this is not journaled: it is named, and left alone.
MAX_FILE_CHARS = 2_000_000


@dataclass
class TurnMark:
    """A turn that can be gone back to."""

    turn: int
    label: str
    at: str
    #: The tokens in context when the turn started.
    context_used: int = 0
    #: Whether a conversation existed before this turn.
    had_state: bool = False
    changes: int = 0


@dataclass
class Undone:
    """What an undo did to the files."""

    restored: list[str]
    #: Changed again since, or too large to have been kept: left as they are.
    left: list[str]


class Journal:
    """The undo journal of one session. Recording is thread-safe."""

    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self._lock = threading.Lock()
        self._turn: int | None = None
        self._marks: list[TurnMark] | None = None

    # ------------------------------------------------------------- marks --

    @property
    def states_dir(self) -> Path:
        return self.dir / "states"

    def _index(self) -> Path:
        return self.dir / "turns.json"

    def _file(self, turn: int) -> Path:
        return self.dir / f"turn-{turn}.jsonl"

    def marks(self) -> list[TurnMark]:
        """The turns that can be gone back to, oldest first."""
        if self._marks is None:
            loaded: list[TurnMark] = []
            with contextlib.suppress(OSError, ValueError, TypeError):
                for entry in json.loads(self._index().read_text(encoding="utf-8")):
                    loaded.append(TurnMark(**entry))
            self._marks = loaded
        return list(self._marks)

    def _save(self, marks: list[TurnMark]) -> None:
        self._marks = marks
        with contextlib.suppress(OSError):
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self._index().with_suffix(".tmp")
            tmp.write_text(json.dumps([asdict(m) for m in marks]) + "\n", encoding="utf-8")
            tmp.replace(self._index())

    def begin(self, mark: TurnMark) -> list[int]:
        """A turn starts: changes are recorded under it. Returns the turns dropped as too old."""
        with self._lock:
            marks = [m for m in self.marks() if m.turn != mark.turn]
            marks.append(mark)
            dropped = [m.turn for m in marks[:-KEPT_TURNS]]
            self._save(marks[-KEPT_TURNS:])
            self._turn = mark.turn
        for turn in dropped:
            with contextlib.suppress(OSError):
                self._file(turn).unlink()
        return dropped

    # ------------------------------------------------------------ record --

    def record(self, change: Any) -> None:
        """The harness's ``on_change``: a file is about to be written."""
        with self._lock:
            turn = self._turn
            if turn is None:
                return
            before, after = change.before, change.after
            kept = all(text is None or len(text) <= MAX_FILE_CHARS for text in (before, after))
            entry = {
                "path": str(change.path),
                "before": before if kept else None,
                "after": after if kept else None,
                "kept": kept,
            }
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                with self._file(turn).open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(entry) + "\n")
            except OSError:
                return
            marks = self.marks()
            for mark in marks:
                if mark.turn == turn:
                    mark.changes += 1
            self._save(marks)

    def _changes(self, turn: int) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        with contextlib.suppress(OSError):
            for line in self._file(turn).read_text(encoding="utf-8").splitlines():
                with contextlib.suppress(ValueError):
                    entry = json.loads(line)
                    if isinstance(entry, dict) and isinstance(entry.get("path"), str):
                        entries.append(entry)
        return entries

    # -------------------------------------------------------------- undo --

    def undo(self, from_turn: int) -> Undone:
        """Put the files back as they were before turn ``from_turn``, and forget what followed."""
        with self._lock:
            marks = self.marks()
            turns = [m.turn for m in marks if m.turn >= from_turn]
            restored: list[str] = []
            left: list[str] = []
            for turn in sorted(turns, reverse=True):
                for entry in reversed(self._changes(turn)):
                    path = Path(entry["path"])
                    name = str(path)
                    if name in left:
                        continue  # an earlier state of a file that is being left alone
                    if not entry.get("kept") or not _is(path, entry.get("after")):
                        left.append(name)
                        if name in restored:
                            restored.remove(name)
                        continue
                    if _put(path, entry.get("before")):
                        if name not in restored:
                            restored.append(name)
                    else:
                        left.append(name)
            for turn in turns:
                with contextlib.suppress(OSError):
                    self._file(turn).unlink()
            self._save([m for m in marks if m.turn < from_turn])
            self._turn = None
        return Undone(restored=restored, left=left)


def _is(path: Path, content: str | None) -> bool:
    """Whether the file is still as the agent left it."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            now: str | None = handle.read()
    except FileNotFoundError:
        now = None
    except (OSError, UnicodeDecodeError):
        return False
    if now is None or content is None:
        return now is content
    # Line endings are not a change somebody made.
    return now.replace("\r\n", "\n") == content.replace("\r\n", "\n")


def _put(path: Path, content: str | None) -> bool:
    try:
        if content is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Written as it was read: no newline translation on the way back.
            with path.open("w", encoding="utf-8", newline="") as handle:
                handle.write(content)
    except OSError:
        return False
    return True
