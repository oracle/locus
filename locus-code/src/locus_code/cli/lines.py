# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a command of the launcher writes around its questions.

A question is drawn by :mod:`locus_code.cli.dialog` and taken away once it is
answered. What stays on the terminal is written here: the answer that was
given, a note, a line that turns while something is waited for, and how the
command ended. The marks and the colours are the interface's.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import shutil
import sys
import textwrap
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TextIO

from locus_code import mark
from locus_code.cli import dialog

#: The names of the questions are padded to this, so the answers line up.
NAME_WIDTH = 14
#: A wait shorter than this is not drawn: a line that flashes says nothing.
WAIT_DELAY = 0.3
WAIT_EVERY = 0.08


def _room() -> int:
    return max(dialog.MIN_WIDTH, min(shutil.get_terminal_size().columns - 1, dialog.MAX_WIDTH))


def _wrapped(text: str, room: int) -> list[str]:
    """``text`` in rows of ``room`` columns. A path or an address is not broken in two."""
    rows: list[str] = []
    for line in text.splitlines() or [""]:
        line = dialog.clean(line)
        rows += textwrap.wrap(line, room, break_long_words=False, break_on_hyphens=False) or [""]
    return rows


def short(path: Path) -> str:
    """``path`` the way a person writes it: with ``~`` for their own folder."""
    with contextlib.suppress(ValueError, RuntimeError):
        return f"~/{path.relative_to(Path.home())}"
    return str(path)


class Lines:
    """The lines a command leaves on the terminal."""

    def __init__(self, out: TextIO | None = None, paint: dialog.Paint | None = None) -> None:
        self.out = out or sys.stdout
        self.paint = paint or dialog.Paint(mark.coloured())
        #: Whether anything was written yet. The first line stands apart from the command.
        self._begun = False

    def _write(self, text: str, out: TextIO | None = None) -> None:
        out = out or self.out
        out.write(text + "\n")
        out.flush()

    def _begin(self) -> None:
        if not self._begun:
            self._begun = True
            self._write("")

    def answered(self, name: str, answer: str) -> None:
        """A question that was answered: its name, and the answer."""
        self._begin()
        room = _room() - NAME_WIDTH - 4
        answer = dialog.cut(dialog.clean(answer), room)
        self._write(f"  {self.paint.dim(name.ljust(NAME_WIDTH))}  {answer}")

    def note(self, text: str, *, problem: bool = False) -> None:
        """Something the person is told between two questions."""
        self._begin()
        out = sys.stderr if problem else None
        sign = self.paint.careful(dialog.WARNING) if problem else self.paint.note(dialog.INFO)
        rows = _wrapped(text, _room() - 4)
        self._write(f"  {sign} {rows[0]}", out)
        for row in rows[1:]:
            self._write(f"    {row}", out)

    def ended(self, message: str, details: Sequence[str] = (), *, ok: bool = True) -> None:
        """How the command ended, and what there is to know about it."""
        self._begun = True
        out = None if ok else sys.stderr
        sign = self.paint.good(dialog.TICK) if ok else self.paint.bad(dialog.CROSS)
        rows = _wrapped(message, _room() - 4)
        self._write("", out)
        self._write(f"  {sign} {self.paint.bold(rows[0])}", out)
        for row in rows[1:]:
            self._write(f"    {self.paint.bold(row)}", out)
        for detail in details:
            for row in _wrapped(detail, _room() - 4):
                self._write(f"    {self.paint.dim(row)}", out)

    def left(self, message: str) -> None:
        """The person left: said quietly, it is not a failure."""
        self._begun = True
        self._write("")
        self._write(f"  {self.paint.dim(dialog.clean(message))}")


def _unechoed() -> Callable[[], None]:
    """Stop the terminal echoing what is typed. Returns what puts it back."""
    try:
        import termios

        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        quiet = termios.tcgetattr(fd)
        quiet[3] &= ~termios.ECHO
        termios.tcsetattr(fd, termios.TCSADRAIN, quiet)
    except Exception:  # not a terminal: there is nothing to echo
        return lambda: None

    def back() -> None:
        with contextlib.suppress(Exception):
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)

    return back


class Wait:
    """A line that turns while something is waited for, and is gone when it is over."""

    def __init__(self, lines: Lines) -> None:
        self.lines = lines
        self._task: asyncio.Task[None] | None = None

    def start(self, label: str) -> None:
        self._task = asyncio.get_running_loop().create_task(self._turn(label))

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _turn(self, label: str) -> None:
        await asyncio.sleep(WAIT_DELAY)
        out, paint = self.lines.out, self.lines.paint
        back = _unechoed()
        out.write("\x1b[?25l")
        try:
            for turning in itertools.cycle(dialog.SPINNER):
                out.write(f"\r  {paint.accent(turning)} {paint.dim(label + dialog.ELLIPSIS)}\x1b[K")
                out.flush()
                await asyncio.sleep(WAIT_EVERY)
        finally:
            out.write("\r\x1b[K\x1b[?25h")
            out.flush()
            back()


__all__ = ["Lines", "Wait", "short"]
