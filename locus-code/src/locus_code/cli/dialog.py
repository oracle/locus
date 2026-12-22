# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A question asked in the terminal the way the interface asks one.

``locus login`` runs before there is an interface. Its questions are drawn
here with the look and the keys of the interface's own question dialog
(``client/src/ui/questionView.ts``, ``questionKeys.ts``): a box with the
question, the choices under a pointer, a row for an answer of the person's
own, and a line of keys under it.

Three parts, so that all but the last can be tested without a terminal:

* :func:`keys` turns what the terminal sent into :class:`Key` events,
* :func:`step` moves a :class:`State` on one key, or ends with :class:`Done`,
* :func:`frame` draws a state as lines of text,

and :func:`ask` is the loop that reads the terminal and redraws.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import select
import shutil
import sys
import textwrap
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol, TextIO

from locus_code import mark, winconsole

#: The dialog is at most this wide, however wide the terminal is.
MAX_WIDTH = 100
MIN_WIDTH = 40
#: A label column is at most this wide; a longer label pushes its description on.
LABEL_WIDTH = 24

POINTER = "\u276f"
FIELD = "\u203a "
DOT = "\u2022"
ELLIPSIS = "\u2026"
TICK = "\u2713"
CROSS = "\u2716"
WARNING = "\u26a0"
INFO = "\u2139"
SPINNER = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")

#: The interface's colours (``client/src/render/theme.ts``).
_GREEN = "\x1b[38;2;46;158;75m"
_RED = "\x1b[38;2;217;67;59m"
_AMBER = "\x1b[38;2;184;134;11m"
_BLUE = "\x1b[38;2;79;143;217m"

_PASTE_START, _PASTE_END = "\x1b[200~", "\x1b[201~"
_ARROWS = {"A": "up", "B": "down"}
_CONTROL = {
    "\r": "enter",
    "\n": "enter",
    "\x7f": "backspace",
    "\x08": "backspace",
    "\x15": "clear",
    "\x17": "clear",
    "\x03": "interrupt",
    "\x04": "eof",
}


@dataclass(frozen=True)
class Paint:
    """The text attributes in use: none of them where colour is not wanted."""

    on: bool

    def _wrap(self, code: str, text: str) -> str:
        return f"{code}{text}{mark.RESET}" if self.on and text else text

    def accent(self, text: str) -> str:
        return self._wrap(mark.RED, text)

    def strong(self, text: str) -> str:
        return self._wrap(mark.RED + mark.BOLD, text)

    def bold(self, text: str) -> str:
        return self._wrap(mark.BOLD, text)

    def dim(self, text: str) -> str:
        return self._wrap(mark.DIM, text)

    def good(self, text: str) -> str:
        return self._wrap(_GREEN + mark.BOLD, text)

    def bad(self, text: str) -> str:
        return self._wrap(_RED, text)

    def careful(self, text: str) -> str:
        return self._wrap(_AMBER, text)

    def note(self, text: str) -> str:
        return self._wrap(_BLUE, text)


@dataclass(frozen=True)
class Choice:
    label: str
    description: str = ""
    #: What choosing it answers with; the label when empty.
    value: str = ""


@dataclass(frozen=True)
class Ask:
    """One question: a title for the box, the question, and what can be chosen."""

    title: str
    question: str
    choices: tuple[Choice, ...] = ()
    #: Typed, the answer is not shown.
    secret: bool = False
    #: Whether an answer of the person's own can be typed beside the choices.
    own: bool = True
    #: What Esc does to the question, in the line of keys: ``cancel``, or ``go back``
    #: where leaving it returns to the question before.
    leave: str = "cancel"

    @property
    def rows(self) -> int:
        """The choices, and the row for an answer of the person's own."""
        return len(self.choices) + (1 if self.own else 0)


@dataclass(frozen=True)
class State:
    selected: int = 0
    #: ``None`` among the choices; a string while an answer is typed.
    field: str | None = None


@dataclass(frozen=True)
class Done:
    """The dialog ended: with an answer, or with ``None`` when the person left."""

    answer: str | None


@dataclass(frozen=True)
class Key:
    name: str
    text: str = ""


def start(ask: Ask) -> State:
    """Where a dialog opens: on the first choice, or in the field when there is none."""
    return State(field=None if ask.choices else "")


# ------------------------------------------------------------------- keys --


class Keys:
    """Turns the bytes a terminal sends into keys. Kept between reads: a paste spans several."""

    def __init__(self) -> None:
        self._decode = codecs.getincrementaldecoder("utf-8")(errors="ignore")
        self._pasted: str | None = None

    def feed(self, data: bytes) -> list[Key]:
        text = self._decode.decode(data)
        found: list[Key] = []
        while text:
            if self._pasted is not None:
                text = self._paste(text, found)
                continue
            if text.startswith(_PASTE_START):
                self._pasted, text = "", text[len(_PASTE_START) :]
                continue
            key, text = _one(text)
            if key.name == "text" and found and found[-1].name == "text":
                found[-1] = Key("text", found[-1].text + key.text)
            elif key.name != "ignored":
                found.append(key)
        return found

    def _paste(self, text: str, found: list[Key]) -> str:
        """Take a pasted run as text, whatever is in it. Returns what follows the paste."""
        assert self._pasted is not None
        body, ended, rest = text.partition(_PASTE_END)
        self._pasted += body
        if not ended:
            return ""
        pasted = "".join(ch for ch in self._pasted if ch.isprintable())
        self._pasted = None
        if pasted:
            found.append(Key("text", pasted))
        return rest


def _one(text: str) -> tuple[Key, str]:
    """The key ``text`` starts with, and the rest."""
    first = text[0]
    if first == "\x1b":
        return _escape(text)
    if first in _CONTROL:
        return Key(_CONTROL[first]), text[1:]
    if first.isprintable():
        return Key("text", first), text[1:]
    return Key("ignored"), text[1:]


def _escape(text: str) -> tuple[Key, str]:
    """A key that starts with Esc: an arrow, a sequence to pass over, or Esc itself."""
    if len(text) == 1:
        return Key("escape"), ""
    if text[1] == "O" and len(text) >= 3:
        return Key(_ARROWS.get(text[2], "ignored")), text[3:]
    if text[1] != "[":
        return Key("ignored"), text[2:]  # Alt with a key
    end = 2
    while end < len(text) and not "@" <= text[end] <= "~":
        end += 1
    body, final = text[2:end], text[end : end + 1]
    return Key(_ARROWS.get(final, "ignored") if not body else "ignored"), text[end + 1 :]


def keys(data: bytes) -> list[Key]:
    """The keys in one run of bytes."""
    return Keys().feed(data)


# ------------------------------------------------------------------- step --


def step(ask: Ask, state: State, key: Key) -> State | Done:
    """The state after ``key``, or how the dialog ended."""
    if state.field is not None:
        return _in_field(ask, state, state.field, key)
    other = len(ask.choices)
    if key.name in ("escape", "eof"):
        return Done(None)
    if key.name in ("up", "down"):
        move = -1 if key.name == "up" else 1
        return replace(state, selected=(state.selected + move) % ask.rows)
    if key.name == "enter":
        if state.selected == other:
            return replace(state, field="")
        chosen = ask.choices[state.selected]
        return Done(chosen.value or chosen.label)
    if key.name == "text" and key.text.strip().isdigit():
        # A number moves the pointer to that row; Enter is what chooses.
        number = int(key.text)
        return replace(state, selected=number - 1) if 1 <= number <= ask.rows else state
    if key.name == "text" and ask.own and key.text.strip():
        # Typing starts an answer of the person's own: a name, a pasted key.
        return State(selected=other, field=key.text.lstrip())
    return state


def _in_field(ask: Ask, state: State, typed: str, key: Key) -> State | Done:
    if key.name == "text":
        return replace(state, field=typed + key.text)
    if key.name == "backspace":
        return replace(state, field=typed[:-1])
    if key.name == "clear":
        return replace(state, field="")
    if key.name == "enter":
        return Done(typed.strip()) if typed.strip() else state
    if key.name == "escape":
        # Without choices the field is the whole question: leaving it leaves the question.
        return replace(state, field=None) if ask.choices else Done(None)
    if key.name == "eof" and not typed:
        return Done(None)
    return state


# ------------------------------------------------------------------ frame --


def clean(text: str) -> str:
    """``text`` as it can be written to a terminal: nothing in it moves the cursor or colours.

    What is drawn is not all the launcher's own: a model's name comes from the endpoint
    that lists it, and an error from the server that sent it.
    """
    return "".join(ch if ch.isprintable() else " " for ch in text)


def width_of(text: str) -> int:
    """The columns ``text`` takes in a terminal."""
    total = 0
    for ch in text:
        if unicodedata.combining(ch):
            continue
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


def cut(text: str, room: int) -> str:
    """``text`` in at most ``room`` columns, ending in an ellipsis when it was longer."""
    if width_of(text) <= room:
        return text
    kept = ""
    for ch in text:
        if width_of(kept + ch) > max(0, room - 1):
            break
        kept += ch
    return kept.rstrip() + ELLIPSIS


def _other_label(ask: Ask) -> str:
    return "Paste or type it. It is not shown." if ask.secret else f"Other{ELLIPSIS}"


def _field_row(ask: Ask, typed: str, room: int, paint: Paint) -> tuple[str, int]:
    """The row an answer is typed in, and the column the cursor is at."""
    if not ask.secret:
        # The end of a long answer stays in view.
        shown = typed if width_of(typed) < room - 2 else ELLIPSIS + typed[-(room - 4) :]
        return paint.dim(FIELD) + shown, width_of(FIELD + shown)
    count = len(typed)
    note = f"  {count} character{'' if count == 1 else 's'}, not shown" if count else ""
    dots = DOT * min(count, max(1, room - 2 - len(note)))
    return paint.dim(FIELD) + dots + paint.dim(note), width_of(FIELD + dots)


def window(heights: Sequence[int], selected: int, room: int) -> tuple[int, int]:
    """The run of rows shown when only ``room`` lines fit: one around the selected row.

    ``heights`` is the lines each row takes. The run is ``rows[first:last]``.
    """
    if sum(heights) <= room:
        return 0, len(heights)
    first = last = selected
    used = heights[selected]
    grew = True
    while grew:
        grew = False
        if last + 1 < len(heights) and used + heights[last + 1] <= room:
            last += 1
            used += heights[last]
            grew = True
        if first > 0 and used + heights[first - 1] <= room:
            first -= 1
            used += heights[first]
            grew = True
    return first, last + 1


def _windowed(blocks: list[list[str]], selected: int, fit: int, paint: Paint) -> list[str]:
    """The rows as lines, cut to ``fit`` of them with what is above and below counted."""
    heights = [len(block) for block in blocks]
    if fit <= 0 or sum(heights) <= fit:
        return [line for block in blocks for line in block]
    first, last = window(heights, selected, max(1, fit - 2))
    shown = [line for block in blocks[first:last] for line in block]
    if first:
        shown.insert(0, paint.dim(f"     \u2191 {first} more"))
    if last < len(blocks):
        shown.append(paint.dim(f"     \u2193 {len(blocks) - last} more"))
    return shown


def _choice_rows(ask: Ask, state: State, room: int, paint: Paint) -> list[list[str]]:
    """Each row as the lines it takes: the label, and what it is beside it, wrapped."""
    labels = [clean(choice.label) for choice in ask.choices]
    column = min(LABEL_WIDTH, max([6, *(width_of(label) for label in labels)]))
    labels += [_other_label(ask)] if ask.own else []
    digits = len(str(len(labels)))
    blocks: list[list[str]] = []
    for index, label in enumerate(labels):
        active = index == state.selected
        head = f"{POINTER if active else ' '} {index + 1:>{digits}}. "
        about = clean(ask.choices[index].description).strip() if index < len(ask.choices) else ""
        name = cut(label, room - len(head))
        first = paint.strong(head + name) if active else "  " + paint.dim(head[2:]) + name
        if not about:
            blocks.append([first])
            continue
        indent = len(head) + max(column, width_of(name)) + 2
        if room - indent < 20:
            # No room beside the label: what it is goes under it.
            told = textwrap.wrap(about, room - len(head))
            blocks.append([first, *(" " * len(head) + paint.dim(row) for row in told)])
            continue
        told = textwrap.wrap(about, room - indent)
        gap = " " * (indent - len(head) - width_of(name))
        rest = [" " * indent + paint.dim(row) for row in told[1:]]
        blocks.append([first + gap + paint.dim(told[0]), *rest])
    return blocks


def hints(ask: Ask, state: State) -> str:
    """The keys that act now, for the line under the box."""
    if state.field is None:
        return f"\u2191\u2193 to move \u00b7 enter to choose \u00b7 esc to {ask.leave}"
    return f"enter to confirm \u00b7 esc to {'go back' if ask.choices else ask.leave}"


@dataclass(frozen=True)
class Frame:
    lines: list[str]
    #: The row and the column of the cursor while an answer is typed.
    cursor: tuple[int, int] | None = None


def frame(ask: Ask, state: State, width: int, paint: Paint, height: int = 0) -> Frame:
    """The dialog as lines of text, ``width`` columns wide and at most ``height`` rows tall."""
    width = max(MIN_WIDTH, min(width, MAX_WIDTH))
    room = width - 4
    asked = textwrap.wrap(clean(ask.question), room) or [""]
    content: list[tuple[str, int]] = [(paint.bold(line), width_of(line)) for line in asked]
    cursor: tuple[int, int] | None = None
    if ask.choices:
        content.append(("", 0))
        # Beside the question and the choices: the row above the box, its two edges, the
        # blank row, the field, the line of keys, and the row the cursor rests on.
        fit = max(3, height - len(asked) - 7) if height else 0
        blocks = _choice_rows(ask, state, room, paint)
        for row in _windowed(blocks, state.selected, fit, paint):
            content.append((row, _shown(row)))
    if state.field is not None:
        if not ask.choices:
            content.append(("", 0))
        indent = 5 if ask.choices else 0
        row, column = _field_row(ask, state.field, room - indent, paint)
        content.append((" " * indent + row, indent + _shown(row)))
        cursor = (len(content) + 1, 2 + indent + column)
    title = f" {cut(clean(ask.title), room - 2)} "
    top = paint.accent("\u256d\u2500") + paint.strong(title)
    top += paint.accent("\u2500" * max(0, width - 3 - width_of(title)) + "\u256e")
    # A row is left free above the box: it stands apart from what was written before it.
    lines = ["", top]
    side = paint.accent("\u2502")
    for text, used in content:
        lines.append(f"{side} {text}{' ' * max(0, room - used)} {side}")
    lines.append(paint.accent("\u2570" + "\u2500" * (width - 2) + "\u256f"))
    lines.append(paint.dim("  " + cut(hints(ask, state), width - 2)))
    return Frame(lines, cursor)


def _shown(text: str) -> int:
    """The columns of ``text`` without its colour codes."""
    plain, inside = "", False
    for ch in text:
        if ch == "\x1b":
            inside = True
        elif inside:
            inside = ch != "m"
        else:
            plain += ch
    return width_of(plain)


# ---------------------------------------------------------------- terminal --


def capable(env: Mapping[str, str] | None = None) -> bool:
    """Whether the dialog can be drawn: a real terminal both ways, that draws UTF-8.

    On Windows that is a console both ways which gives its keys one by one and
    obeys escape sequences. It names no locale: it is written to in Unicode.
    """
    console = winconsole.system()
    if console is not None:
        env = os.environ if env is None else env
        return (
            env.get("TERM") != "dumb"
            and winconsole.attended(console)
            and shutil.get_terminal_size().columns > MIN_WIDTH
            and winconsole.keys(console)
            and winconsole.sequences(console)
        )
    if sys.platform == "win32":
        return False
    try:
        import termios

        termios.tcgetattr(sys.stdin.fileno())
        attended = os.isatty(sys.stdin.fileno()) and os.isatty(sys.stdout.fileno())
    except Exception:  # no terminal settings to read: a pipe, a captured stream
        return False
    wide = shutil.get_terminal_size().columns > MIN_WIDTH
    return attended and wide and mark.supported(env)


class Screen:
    """Draws a frame over the one before it."""

    def __init__(self, out: TextIO) -> None:
        self.out = out
        #: Rows between the top of the drawn frame and the cursor.
        self._above = 0

    def _home(self) -> str:
        return (f"\x1b[{self._above}A" if self._above else "") + "\r\x1b[J"

    def draw(self, drawn: Frame) -> None:
        parts = [self._home(), "\r\n".join(drawn.lines)]
        last = len(drawn.lines) - 1
        if drawn.cursor is None:
            parts.append("\x1b[?25l")
            self._above = last
        else:
            row, column = drawn.cursor
            if last > row:
                parts.append(f"\x1b[{last - row}A")
            parts.append("\r" + (f"\x1b[{column}C" if column else "") + "\x1b[?25h")
            self._above = row
        self.out.write("".join(parts))
        self.out.flush()

    def clear(self) -> None:
        self.out.write(self._home() + "\x1b[?25h")
        self.out.flush()
        self._above = 0


def _read(fd: int) -> bytes:
    """What the terminal sent; nothing when it is gone.

    A lone Esc is told from the start of a longer key by waiting a moment for the rest.
    """
    try:
        data = os.read(fd, 4096)
        if data == b"\x1b" and select.select([fd], [], [], 0.05)[0]:
            data += os.read(fd, 4096)
    except OSError:
        return b""
    return data


class _Board(Protocol):
    """What the keys are read from while a dialog is open."""

    def read(self) -> bytes:
        """What was typed; nothing when the terminal is gone."""


if sys.platform != "win32":

    class _Tty:
        """A terminal read key by key.

        Keys are read one by one, unechoed, and what was typed ahead is
        dropped. Ctrl+C arrives as a key, so that leaving is seen by the
        dialog and the terminal is put back.
        """

        def __init__(self) -> None:
            self._fd = sys.stdin.fileno()
            self._saved: list[Any] | None = None

        def __enter__(self) -> _Tty:
            import termios
            import tty

            self._saved = termios.tcgetattr(self._fd)
            try:
                tty.setcbreak(self._fd)
                quiet = termios.tcgetattr(self._fd)
                quiet[3] &= ~termios.ISIG
                termios.tcsetattr(self._fd, termios.TCSANOW, quiet)
            except BaseException:
                self.__exit__(None, None, None)
                raise
            return self

        def __exit__(self, *_: object) -> None:
            import termios

            # The terminal may be gone by now; there is then nothing to put back.
            with contextlib.suppress(OSError, termios.error):
                if self._saved is not None:
                    termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)

        def read(self) -> bytes:
            return _read(self._fd)


def _keyboard() -> contextlib.AbstractContextManager[_Board]:
    """What the keys are read from: the terminal, or on Windows its console."""
    console = winconsole.system()
    if console is not None:
        return winconsole.Keyboard(console)
    if sys.platform == "win32":
        raise OSError("no console to read the keys from")
    else:
        return _Tty()


def ask(asked: Ask, *, out: TextIO | None = None, paint: Paint | None = None) -> str | None:
    """Put ``asked`` to the person on this terminal. ``None`` when they left."""
    out = out or sys.stdout
    paint = paint or Paint(mark.coloured())
    screen, decoder, state = Screen(out), Keys(), start(asked)
    with _keyboard() as board:
        out.write("\x1b[?2004h")  # a paste arrives marked, so a line break in it is not Enter
        try:
            while True:
                size = shutil.get_terminal_size()
                screen.draw(frame(asked, state, size.columns - 1, paint, size.lines))
                sent = board.read()
                if not sent:
                    return None  # the terminal was closed: nobody is there to answer
                for key in decoder.feed(sent):
                    if key.name == "interrupt":
                        raise KeyboardInterrupt
                    moved = step(asked, state, key)
                    if isinstance(moved, Done):
                        return moved.answer
                    state = moved
        finally:
            # The terminal may be gone by now; there is then nothing to take away.
            with contextlib.suppress(OSError):
                screen.clear()
                out.write("\x1b[?2004l")
                out.flush()


__all__ = [
    "Ask",
    "Choice",
    "Done",
    "Frame",
    "Key",
    "Keys",
    "Paint",
    "Screen",
    "State",
    "ask",
    "capable",
    "clean",
    "frame",
    "hints",
    "keys",
    "start",
    "step",
    "window",
]
