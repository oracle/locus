# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The launcher on a Windows console, with a console that stands in for the system's.

What the system itself does is proven where there is one: ``test_windows_console.py``
runs the launcher in a real console.
"""

from __future__ import annotations

import io
import os
import re
from collections.abc import Iterator

import pytest

from conftest import SRC
from locus_code import mark, winconsole
from locus_code.cli import dialog
from locus_code.cli.dialog import Ask, Choice, Paint
from locus_code.winconsole import INPUT, OUTPUT, Keyboard

# What a console starts with: lines, echo and the Ctrl+C signal; processed output, wrapping.
LINES, PLAIN_OUTPUT = 0x01F7, 0x0003
LINE, ECHO, SIGNAL, AS_A_TERMINAL = 0x0002, 0x0004, 0x0001, 0x0200
SEQUENCES = 0x0004
#: In what was typed: nothing more arrives for a moment.
PAUSE = object()
NO_PAINT = Paint(False)
API = Ask("API", "Which API does it speak?", (Choice("OpenAI", "Most"), Choice("Anthropic", "")))


class Stand:
    """A console that keeps its modes and types what it was given."""

    def __init__(
        self,
        *typed: object,
        modes: tuple[int | None, int | None] = (LINES, PLAIN_OUTPUT),
        too_old_for: int = 0,
    ) -> None:
        self.modes = {INPUT: modes[0], OUTPUT: modes[1]}
        self.typed = list(typed)
        self.too_old_for = too_old_for
        self.forgotten = 0
        self.read_in: list[int | None] = []

    def mode(self, which: int) -> int | None:
        return self.modes[which]

    def set_mode(self, which: int, mode: int) -> bool:
        if self.modes[which] is None or mode & self.too_old_for:
            return False
        self.modes[which] = mode
        return True

    def read(self) -> str:
        self.read_in.append(self.modes[INPUT])
        while self.typed and self.typed[0] is PAUSE:
            self.typed.pop(0)
        return str(self.typed.pop(0)) if self.typed else ""

    def waiting(self, seconds: float) -> bool:
        if self.typed and self.typed[0] is PAUSE:
            self.typed.pop(0)
            return False
        return bool(self.typed)

    def forget(self) -> None:
        self.forgotten += 1


@pytest.fixture
def put_back() -> Iterator[None]:
    """Nothing of a console that stood in is left for the end of the test run to put back."""
    yield
    winconsole._found.clear()


def on(monkeypatch: pytest.MonkeyPatch, console: Stand, columns: int = 80) -> Stand:
    """Have the launcher find ``console`` where it looks for the system's."""
    monkeypatch.setattr(winconsole, "system", lambda: console)
    monkeypatch.setattr(dialog.shutil, "get_terminal_size", lambda: os.terminal_size((columns, 24)))
    monkeypatch.delenv("TERM", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    return console


# ------------------------------------------------------------------- modes --


def test_a_person_is_at_a_console_that_is_typed_at_and_written_to() -> None:
    assert winconsole.attended(Stand())
    assert not winconsole.attended(Stand(modes=(None, PLAIN_OUTPUT))), "the input is a pipe"
    assert not winconsole.attended(Stand(modes=(LINES, None))), "the output is a file"


def test_a_console_is_told_to_obey_escape_sequences_and_told_back_at_the_end(
    put_back: None,
) -> None:
    console = Stand()
    assert winconsole.sequences(console)
    assert console.modes[OUTPUT] == PLAIN_OUTPUT | SEQUENCES
    assert winconsole.sequences(console), "asked again, it already does"
    winconsole._put_back()
    assert console.modes[OUTPUT] == PLAIN_OUTPUT, "as the process ends it is what it was"

    already = Stand(modes=(LINES, PLAIN_OUTPUT | SEQUENCES))
    assert winconsole.sequences(already)
    winconsole._put_back()
    assert already.modes[OUTPUT] == PLAIN_OUTPUT | SEQUENCES, "what was found on is left on"


def test_a_console_that_cannot_obey_them_is_written_to_plainly(put_back: None) -> None:
    old = Stand(too_old_for=SEQUENCES)
    assert not winconsole.sequences(old) and old.modes[OUTPUT] == PLAIN_OUTPUT
    assert not winconsole.sequences(Stand(modes=(LINES, None))), "not a console: a file, a pipe"
    assert not winconsole._found, "nothing was changed, so nothing is put back"


def test_whether_keys_arrive_one_by_one_is_tried_and_the_console_put_back() -> None:
    console = Stand()
    assert winconsole.keys(console) and console.modes[INPUT] == LINES
    old = Stand(too_old_for=AS_A_TERMINAL)
    assert not winconsole.keys(old) and old.modes[INPUT] == LINES
    assert not winconsole.keys(Stand(modes=(None, PLAIN_OUTPUT)))


# ---------------------------------------------------------------- keyboard --


def test_the_keyboard_reads_key_by_key_and_hands_the_console_back() -> None:
    console = Stand("a", "\r")
    with Keyboard(console) as board:
        during = console.modes[INPUT]
        assert during is not None
        assert not during & (LINE | ECHO | SIGNAL), "no line to end, no echo, Ctrl+C is a key"
        assert during & AS_A_TERMINAL, "the arrows arrive as a terminal sends them"
        assert console.forgotten == 1, "what was typed before the question is dropped"
        assert (board.read(), board.read()) == (b"a", b"\r")
        assert board.read() == b"", "the console is gone"
    assert console.modes[INPUT] == LINES

    with pytest.raises(KeyboardInterrupt), Keyboard(console):
        raise KeyboardInterrupt
    assert console.modes[INPUT] == LINES, "it is handed back however the dialog is left"


def test_a_lone_esc_is_told_from_the_start_of_a_longer_key() -> None:
    console = Stand("\x1b", PAUSE, "x", "\x1b", "[B", "\x1b[A")
    with Keyboard(console) as board:
        assert board.read() == b"\x1b", "nothing follows: the Esc key"
        assert board.read() == b"x"
        assert board.read() == b"\x1b[B", "an arrow that arrived in two parts"
        assert board.read() == b"\x1b[A"
    assert dialog.keys(b"\x1b") == [dialog.Key("escape")]
    assert dialog.keys(b"\x1b[B") == [dialog.Key("down")]


def test_a_character_that_arrives_in_two_halves_is_read_whole() -> None:
    # Outside the first 65,536 characters a console gives a character as two units.
    face = "\U0001f600"
    units = face.encode("utf-16-le")
    high = units[:2].decode("utf-16-le", "surrogatepass")
    low = units[2:].decode("utf-16-le", "surrogatepass")
    console = Stand("é", high, low, "€")
    with Keyboard(console) as board:
        assert board.read() == "é".encode()
        assert board.read() == face.encode(), "the first half waited for the second"
        assert board.read() == "€".encode()


# ------------------------------------------------------------------ dialog --


def test_the_dialog_is_drawn_on_a_console_that_can(
    monkeypatch: pytest.MonkeyPatch, put_back: None
) -> None:
    console = on(monkeypatch, Stand())
    assert dialog.capable(), "no locale is named, and none is needed"
    assert console.modes == {INPUT: LINES, OUTPUT: PLAIN_OUTPUT | SEQUENCES}

    monkeypatch.setenv("TERM", "dumb")
    assert not dialog.capable()
    on(monkeypatch, Stand(), columns=38)
    assert not dialog.capable(), "too narrow for the box"
    on(monkeypatch, Stand(modes=(None, PLAIN_OUTPUT)))
    assert not dialog.capable(), "what is typed comes from a pipe"
    on(monkeypatch, Stand(too_old_for=SEQUENCES))
    assert not dialog.capable(), "a console too old to obey escape sequences"
    on(monkeypatch, Stand(too_old_for=AS_A_TERMINAL))
    assert not dialog.capable(), "a console too old to give its keys as a terminal does"


def test_a_question_is_answered_with_the_keys_of_a_console(
    monkeypatch: pytest.MonkeyPatch, put_back: None
) -> None:
    console = on(monkeypatch, Stand("\x1b[B", "\r"))
    out = io.StringIO()

    assert dialog.ask(API, out=out, paint=NO_PAINT) == "Anthropic"

    drawn = out.getvalue()
    assert drawn.startswith("\x1b[?2004h") and drawn.endswith("\x1b[?2004l")
    assert "❯ 1. OpenAI" in drawn and "❯ 2. Anthropic" in drawn
    assert console.modes[INPUT] == LINES, "the console is handed back as it was"
    assert set(console.read_in) == {(LINES & ~(LINE | ECHO | SIGNAL)) | AS_A_TERMINAL}

    typed = on(monkeypatch, Stand("\x1b[200~sk-pasted\r\n\x1b[201~", "\r"))
    key = Ask("API key", "Paste the key.", secret=True)
    assert dialog.ask(key, out=io.StringIO(), paint=NO_PAINT) == "sk-pasted"
    assert typed.modes[INPUT] == LINES


def test_a_question_is_left_with_esc_or_ctrl_c_and_the_console_is_handed_back(
    monkeypatch: pytest.MonkeyPatch, put_back: None
) -> None:
    left = on(monkeypatch, Stand("\x1b", PAUSE))
    assert dialog.ask(API, out=io.StringIO(), paint=NO_PAINT) is None
    assert left.modes[INPUT] == LINES

    stopped = on(monkeypatch, Stand("\x03"))
    out = io.StringIO()
    with pytest.raises(KeyboardInterrupt):
        dialog.ask(API, out=out, paint=NO_PAINT)
    assert stopped.modes[INPUT] == LINES and out.getvalue().endswith("\x1b[?2004l")

    closed = on(monkeypatch, Stand())
    assert dialog.ask(API, out=io.StringIO(), paint=NO_PAINT) is None, "the window was closed"
    assert closed.modes[INPUT] == LINES


# --------------------------------------------------------- mark and colour --


def test_colour_is_written_only_to_a_console_that_obeys_it(
    monkeypatch: pytest.MonkeyPatch, put_back: None
) -> None:
    console = on(monkeypatch, Stand())
    assert mark.coloured({}) and console.modes[OUTPUT] & SEQUENCES
    assert not mark.coloured({"NO_COLOR": "1"}) and not mark.coloured({"TERM": "dumb"})

    on(monkeypatch, Stand(too_old_for=SEQUENCES))
    assert not mark.coloured({}), "it would be written out as letters"
    on(monkeypatch, Stand(modes=(LINES, None)))
    assert not mark.coloured({}), "the output is not a console"

    # Where the terminal is a file there is no console to ask: colour is written.
    monkeypatch.setattr(winconsole, "system", lambda: None)
    assert mark.coloured({})


def test_the_mark_is_drawn_on_windows_by_a_terminal_that_names_itself() -> None:
    assert mark.supported({"WT_SESSION": "a-session"}, "win32")
    assert mark.supported({"TERM_PROGRAM": "vscode", "LANG": "C"}, "win32")
    assert mark.supported({"TERM": "xterm-256color"}, "win32")
    assert not mark.supported({"WT_SESSION": "a-session", "TERM": "dumb"}, "win32")
    # The console window of old names nothing, and its font has no braille.
    assert not mark.supported({}, "win32")
    assert not mark.supported({"LANG": "en_US.UTF-8"}, "win32")
    # Elsewhere the locale decides, as before.
    assert mark.supported({"LANG": "en_US.UTF-8"}, "linux")
    assert not mark.supported({"WT_SESSION": "a-session"}, "linux")

    # The rule is the client's: the two name a terminal with the same variables.
    source = (SRC.parent / "client" / "src" / "render" / "mark.ts").read_text(encoding="utf-8")
    named = re.search(r"NAMED_ON_WINDOWS = \[([^\]]*)\]", source)
    assert named is not None
    assert tuple(re.findall(r'"(\w+)"', named.group(1))) == mark.NAMED_ON_WINDOWS


def test_the_console_is_put_back_as_it_was_once_the_interface_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from locus_code.cli import entry

    console = Stand()

    def the_interface(command: list[str]) -> int:
        # What Node.js leaves behind: keys one by one, and escape sequences obeyed.
        console.modes[INPUT] = AS_A_TERMINAL
        console.modes[OUTPUT] = PLAIN_OUTPUT | SEQUENCES
        return 7

    monkeypatch.setattr(entry.winconsole, "system", lambda: console)
    monkeypatch.setattr(entry.subprocess, "call", the_interface)
    assert entry._wait_for_client(["node", "cli.js"]) == 7
    assert console.modes == {INPUT: LINES, OUTPUT: PLAIN_OUTPUT}

    # Where there is no console, or the output is a file, nothing is set.
    monkeypatch.setattr(entry.winconsole, "system", lambda: None)
    assert entry._wait_for_client(["node", "cli.js"]) == 7
    piped = Stand(modes=(LINES, None))
    monkeypatch.setattr(entry.winconsole, "system", lambda: piped)
    monkeypatch.setattr(entry.subprocess, "call", lambda command: 0)
    assert entry._wait_for_client(["node", "cli.js"]) == 0
    assert piped.modes == {INPUT: LINES, OUTPUT: None}
