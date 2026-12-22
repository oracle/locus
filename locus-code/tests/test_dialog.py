# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The question dialog of the launcher: its keys, its moves, how it is drawn, what stays."""

from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path

import pytest

from conftest import SRC
from locus_code.cli import dialog, lines
from locus_code.cli.dialog import Ask, Choice, Done, Key, Keys, Paint, State

PLAIN = Paint(False)
API = Ask(
    "API",
    "Which API does it speak?",
    (
        Choice("OpenAI-compatible", "Most gateways and local servers", "openai"),
        Choice("Anthropic", "The Anthropic Messages API", "anthropic"),
    ),
)
SECRET = Ask("API key", "Paste the API key for Anthropic.", secret=True)


def play(ask: Ask, *names: str | Key) -> State | Done:
    """Where a dialog stands after these keys, or how it ended."""
    state: State | Done = dialog.start(ask)
    for name in names:
        assert isinstance(state, State), f"the dialog ended before {name}"
        state = dialog.step(ask, state, name if isinstance(name, Key) else Key(name))
    return state


def typed(text: str) -> Key:
    return Key("text", text)


class Shown:
    """What the launcher wrote, without colour."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, columns: int = 80) -> None:
        self.out = io.StringIO()
        monkeypatch.setattr(
            lines.shutil, "get_terminal_size", lambda: __import__("os").terminal_size((columns, 24))
        )
        self.lines = lines.Lines(self.out, PLAIN)

    @property
    def text(self) -> str:
        return self.out.getvalue()


# -------------------------------------------------------------------- keys --


def test_the_keys_of_a_terminal_are_read() -> None:
    found = dialog.keys(b"\x1b[A\x1bOB\x1b[Bab\r\n\x7f\x08\x15\x17\x03\x04")

    assert [key.name for key in found] == [
        "up", "down", "down", "text", "enter", "enter", "backspace", "backspace",
        "clear", "clear", "interrupt", "eof",
    ]  # fmt: skip
    assert found[3].text == "ab", "what is typed in one go is one key"


def test_escape_alone_is_escape_and_other_sequences_are_passed_over() -> None:
    assert dialog.keys(b"\x1b") == [Key("escape")]
    # Ctrl+Right, Delete, Alt+x, a function key: none of them is a key here.
    assert dialog.keys(b"\x1b[1;5C\x1b[3~\x1bx\x1bOP") == []
    assert dialog.keys(b"\x00\x01\t") == [], "control characters are not text"


def test_a_paste_is_text_whatever_is_in_it() -> None:
    found = dialog.keys(b"\x1b[200~sk-abc\r\n\x1b[Adef\x1b[201~\r")

    # The line break and the arrow inside the paste do nothing; the Enter after it does.
    assert found == [typed("sk-abc[Adef"), Key("enter")]


def test_a_paste_and_a_letter_can_arrive_in_pieces() -> None:
    reader = Keys()

    assert reader.feed(b"\x1b[200~sk-") == []
    assert reader.feed(b"abc") == []
    assert reader.feed(b"\x1b[201~") == [typed("sk-abc")]
    # A letter of two bytes, cut between two reads.
    assert reader.feed("é".encode()[:1]) == []
    assert reader.feed("é".encode()[1:]) == [typed("é")]


# -------------------------------------------------------------------- moves --


def test_the_arrows_move_and_go_round() -> None:
    assert play(API, "down") == State(selected=1)
    assert play(API, "down", "down", "down") == State(selected=0), "past the last row"
    assert play(API, "up") == State(selected=2), "above the first row: the row for another answer"


def test_a_number_moves_the_pointer_and_enter_chooses() -> None:
    assert play(API, typed("2")) == State(selected=1), "a number alone chooses nothing"
    assert play(API, typed("2"), "enter") == Done("anthropic")
    assert play(API, typed("9")) == State(selected=0), "there is no ninth row"
    assert play(API, "enter") == Done("openai"), "the first row is where it opens"


def test_a_choice_without_a_value_answers_with_its_label() -> None:
    models = Ask("Model", "Which model?", (Choice("gpt-test"), Choice("claude-test")))

    assert play(models, "down", "enter") == Done("claude-test")


def test_another_answer_is_typed_in_a_field() -> None:
    assert play(API, "up", "enter") == State(selected=2, field=""), "Enter on the last row"
    assert play(API, "up", "enter", typed("gemini"), "enter") == Done("gemini")
    # Typing among the choices starts the answer at once: a name, a pasted key.
    assert play(API, typed("gro")) == State(selected=2, field="gro")
    assert play(API, typed("gro"), typed("q"), "backspace", "enter") == Done("gro")
    assert play(API, typed("x"), "clear") == State(selected=2, field="")
    assert play(API, typed("x"), "clear", "enter") == State(selected=2, field=""), (
        "an empty answer is not an answer"
    )


def test_escape_goes_back_from_the_field_and_then_leaves() -> None:
    assert play(API, typed("x"), "escape") == State(selected=2, field=None)
    assert play(API, typed("x"), "escape", "escape") == Done(None)
    assert play(API, "eof") == Done(None)


def test_a_question_with_no_choices_is_its_field() -> None:
    assert dialog.start(SECRET) == State(field="")
    assert play(SECRET, typed("sk-"), typed("abc"), "enter") == Done("sk-abc")
    assert play(SECRET, typed(" padded "), "enter") == Done("padded")
    assert play(SECRET, "escape") == Done(None), "there is nothing to go back to"
    assert play(SECRET, "eof") == Done(None)
    assert play(SECRET, typed("x"), "eof") == State(field="x"), "not while something is typed"


def test_a_question_can_take_its_choices_only() -> None:
    only = Ask("Sign out", "Which one?", (Choice("one"), Choice("two")), own=False)

    assert only.rows == 2
    assert play(only, "up") == State(selected=1)
    assert play(only, typed("x")) == State(selected=0), "nothing can be typed"
    assert play(only, "down", "enter") == Done("two")


# ------------------------------------------------------------------- drawing --


def test_the_dialog_is_drawn_as_the_interface_draws_it() -> None:
    drawn = dialog.frame(API, dialog.start(API), 60, PLAIN)

    assert drawn.lines == [
        "",
        "╭─ API ────────────────────────────────────────────────────╮",
        "│ Which API does it speak?                                 │",
        "│                                                          │",
        "│ ❯ 1. OpenAI-compatible  Most gateways and local servers  │",
        "│   2. Anthropic          The Anthropic Messages API       │",
        "│   3. Other…                                              │",
        "╰──────────────────────────────────────────────────────────╯",
        "  ↑↓ to move · enter to choose · esc to cancel",
    ]
    assert drawn.cursor is None, "among the choices there is no cursor"


def test_the_dialog_is_the_one_of_the_terminal_client() -> None:
    client = SRC.parent / "client" / "src"
    view = (client / "ui" / "questionView.ts").read_text(encoding="utf-8")
    widgets = (client / "ui" / "widgets.ts").read_text(encoding="utf-8")
    theme = (client / "render" / "theme.ts").read_text(encoding="utf-8")
    drawn = "\n".join(dialog.frame(SECRET, State(field="abc"), 60, PLAIN).lines)

    # The same words, the same marks and the same red as the interface.
    assert '"Paste or type it. It is not shown."' in view
    assert dialog._other_label(SECRET) == "Paste or type it. It is not shown."
    assert 'character${count === 1 ? "" : "s"}, not shown' in widgets
    assert "3 characters, not shown" in drawn
    for mark in (dialog.POINTER, dialog.WARNING, dialog.INFO, dialog.CROSS):
        assert f'"{mark}"' in theme
    assert all(f'"{turn}"' in theme for turn in dialog.SPINNER)
    assert 'accent: "#C74634"' in theme and "199;70;52" in Paint(True).accent("x")
    assert dialog.hints(API, State()).endswith("enter to choose · esc to cancel")
    assert dialog.hints(API, State(field="")) == "enter to confirm · esc to go back"
    assert dialog.hints(SECRET, State(field="")) == "enter to confirm · esc to cancel"


def test_an_answer_is_typed_under_the_last_row_with_the_cursor_after_it() -> None:
    drawn = dialog.frame(API, State(selected=2, field="my own"), 60, PLAIN)

    assert drawn.lines[6:8] == [
        "│ ❯ 3. Other…                                              │",
        f"│      {dialog.FIELD}my own".ljust(59) + "│",
    ]
    assert drawn.lines[-1] == "  enter to confirm · esc to go back"
    row, column = drawn.cursor or (0, 0)
    assert drawn.lines[row][:column].endswith(f"{dialog.FIELD}my own")


def test_a_secret_is_drawn_as_dots_and_counted() -> None:
    drawn = dialog.frame(SECRET, State(field="sk-secret-value"), 60, PLAIN)
    text = "\n".join(drawn.lines)

    assert f"│ {dialog.FIELD}•••••••••••••••  15 characters, not shown" in text
    assert "sk-secret-value" not in text and "secret" not in text
    row, column = drawn.cursor or (0, 0)
    assert drawn.lines[row][:column].endswith("•"), "the cursor stands after the dots"
    one = "\n".join(dialog.frame(SECRET, State(field="x"), 60, PLAIN).lines)
    assert "1 character, not shown" in one
    assert "not shown" not in "\n".join(dialog.frame(SECRET, State(field=""), 60, PLAIN).lines)
    # However long the key, the row stays inside the box.
    long = dialog.frame(SECRET, State(field="k" * 400), 60, PLAIN)
    assert {dialog.width_of(line) for line in long.lines[1:-1]} == {60}


@pytest.mark.parametrize("width", [41, 60, 79, 100, 300])
def test_every_row_of_the_box_is_as_wide_as_the_box(width: int) -> None:
    menu = Ask(
        "Sign in",
        "Which provider do you want to connect? Others can be typed by name.",
        (
            Choice("OCI Generative AI", "GPT, Codex, Gemini, Grok and Llama models with your "
                   "Oracle Cloud sign-in", "oci"),
            Choice("Another endpoint", "A URL and a key: a gateway, a proxy or a local server"),
            Choice("A label that is much longer than the column it is given", "And what it is"),
        ),
    )  # fmt: skip
    for state in (State(), State(selected=3, field="typed " * 40)):
        for paint in (PLAIN, Paint(True)):
            drawn = dialog.frame(menu, state, width, paint)
            box = drawn.lines[1:-1]
            assert {dialog._shown(line) for line in box} == {min(width, dialog.MAX_WIDTH)}
            assert dialog._shown(drawn.lines[-1]) <= min(width, dialog.MAX_WIDTH)


def test_what_a_choice_is_wraps_beside_its_label() -> None:
    menu = Ask(
        "Sign in",
        "Which provider?",
        (Choice("OCI Generative AI", "GPT, Codex, Gemini, Grok and Llama models with your "
                "Oracle Cloud sign-in", "oci"), Choice("Anthropic", "Claude models")),
    )  # fmt: skip
    rows = dialog.frame(menu, State(), 79, PLAIN).lines

    first = next(index for index, row in enumerate(rows) if "1. OCI Generative AI" in row)
    assert rows[first].rstrip(" │").endswith("models with your")
    assert rows[first + 1].strip(" │") == "Oracle Cloud sign-in"
    # The second line starts under the first.
    assert rows[first + 1].index("Oracle") == rows[first].index("GPT")
    # Too narrow for a column beside the label: it goes under it.
    narrow = dialog.frame(menu, State(), 41, PLAIN).lines
    under = next(index for index, row in enumerate(narrow) if "1. OCI Generative AI" in row)
    assert narrow[under + 1].startswith("│      GPT, Codex")


def test_colour_is_added_and_takes_no_room() -> None:
    plain = dialog.frame(API, State(selected=1), 60, PLAIN).lines
    coloured = dialog.frame(API, State(selected=1), 60, Paint(True)).lines

    assert not any("\x1b" in line for line in plain)
    assert [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in coloured] == plain
    active = next(line for line in coloured if "2. Anthropic" in line)
    assert "\x1b[38;2;199;70;52m\x1b[1m❯ 2. Anthropic" in active, "the chosen row, red and bold"


def test_a_long_list_is_a_window_around_the_chosen_row() -> None:
    many = Ask("Sign in", "Which provider?", tuple(Choice(f"provider-{n}") for n in range(1, 22)))

    def box(selected: int, height: int) -> str:
        drawn = dialog.frame(many, State(selected=selected), 80, PLAIN, height=height).lines
        assert len(drawn) < height, "one row is left for the cursor"
        return "\n".join(drawn[:-1])  # without the line of keys, which has arrows of its own

    top = box(0, 20)
    assert "❯  1. provider-1 " in top and "↑" not in top
    assert re.search(r"↓ \d+ more", top.splitlines()[-2])
    middle = box(11, 20)
    assert "❯ 12. provider-12" in middle and "↑" in middle and "↓" in middle
    end = box(21, 20)
    assert "❯ 22. Other…" in end and "↓" not in end and re.search(r"↑ \d+ more", end)
    # A terminal that is tall enough shows them all.
    whole = box(0, 40)
    assert "↓" not in whole and "22. Other…" in whole


@pytest.mark.parametrize("room", [1, 3, 7, 12])
def test_the_window_holds_the_chosen_row_and_fits(room: int) -> None:
    heights = [1, 2, 1, 1, 3, 1, 1, 2, 1, 1]
    for selected in range(len(heights)):
        first, last = dialog.window(heights, selected, room)
        assert first <= selected < last
        assert sum(heights[first:last]) <= max(room, heights[selected])
    assert dialog.window(heights, 0, 99) == (0, len(heights))


def test_a_wide_letter_counts_for_two_columns() -> None:
    assert dialog.width_of("日本") == 4 and dialog.width_of("e\u0301") == 1
    assert dialog.cut("abcdef", 4) == "abc…" and dialog.cut("abc", 4) == "abc"
    wide = Ask("名前", "名前は?", (Choice("日本語", "説明"),))
    box = dialog.frame(wide, State(), 50, PLAIN).lines[1:-1]
    assert {dialog.width_of(line) for line in box} == {50}


def test_what_an_endpoint_sent_cannot_move_the_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    # A model's name is the endpoint's to choose, and an error is the server's.
    hostile = "gpt\x1b[2J\x1b[31m-test\r\nnext"
    models = Ask(
        "Model\x1b[H", f"Could not be tried: {hostile}. Store it?", (Choice(hostile, hostile),)
    )

    drawn = "\n".join(dialog.frame(models, State(), 100, PLAIN).lines)
    assert "\x1b" not in drawn and "\r" not in drawn and "gpt [2J [31m-test" in drawn
    # A description that is nothing but such characters is no description.
    empty = Ask("Model", "Which?", (Choice("gpt-test", "\x1b\x07 "),))
    assert "❯ 1. gpt-test " in "\n".join(dialog.frame(empty, State(), 60, PLAIN).lines)

    shown = Shown(monkeypatch)
    shown.lines.answered("Model", hostile)
    shown.lines.note(f"{hostile} did not accept that key.")
    shown.lines.ended(f"Connected {hostile}.", [f"Sessions start on {hostile}."])
    shown.lines.left(hostile)
    assert "\x1b" not in shown.text and "\r" not in shown.text


def test_a_captured_stream_cannot_draw_the_dialog() -> None:
    # Under the test runner the input is not a terminal: the numbered lines are used.
    assert dialog.capable() is False


# --------------------------------------------------------------- what stays --


def test_an_answer_stays_on_the_terminal_under_its_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shown = Shown(monkeypatch)

    shown.lines.answered("Sign in", "Anthropic")
    shown.lines.answered("API key", "51 characters, not shown")

    assert shown.text == (
        "\n  Sign in         Anthropic\n  API key         51 characters, not shown\n"
    ), "a free row first, then the answers in one column"


def test_a_note_and_an_ending_are_marked_and_wrapped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shown = Shown(monkeypatch, columns=62)

    shown.lines.note("Opening the browser for the Oracle Cloud sign-in. Finish it there.")
    shown.lines.ended(
        "Connected Anthropic.",
        ["Stored in /a/very/long/path/that-is-not/broken-in-two/credentials.json, for you.",
         "Sessions start on anthropic:claude.\nUse this one with:  locus --model x"],
    )  # fmt: skip

    assert shown.text.splitlines() == [
        "",
        f"  {dialog.INFO} Opening the browser for the Oracle Cloud sign-in. Finish",
        "    it there.",
        "",
        "  ✓ Connected Anthropic.",
        "    Stored in",
        "    /a/very/long/path/that-is-not/broken-in-two/credentials.json,",
        "    for you.",
        "    Sessions start on anthropic:claude.",
        "    Use this one with:  locus --model x",
    ]
    # What went wrong is written where errors go.
    shown.lines.note("That key was refused.", problem=True)
    shown.lines.ended("Nothing was stored.", ok=False)
    assert capsys.readouterr().err == "  ⚠ That key was refused.\n\n  ✖ Nothing was stored.\n"
    shown.lines.left("Sign-in cancelled. Nothing was stored.")
    assert shown.text.endswith("\n\n  Sign-in cancelled. Nothing was stored.\n")


def test_a_path_is_written_the_way_a_person_writes_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("/home/someone")))

    assert lines.short(Path("/home/someone/.locus/credentials.json")) == "~/.locus/credentials.json"
    assert lines.short(Path("/srv/locus/credentials.json")) == "/srv/locus/credentials.json"


async def test_a_wait_turns_only_when_it_is_not_short(monkeypatch: pytest.MonkeyPatch) -> None:
    shown = Shown(monkeypatch)
    monkeypatch.setattr(lines, "WAIT_DELAY", 0.05)
    monkeypatch.setattr(lines, "WAIT_EVERY", 0.01)
    wait = lines.Wait(shown.lines)

    wait.start("Checking the key")
    await wait.stop()
    assert shown.text == "", "over before it was worth saying"

    wait.start("Checking the key")
    await asyncio.sleep(0.15)
    await wait.stop()
    assert "Checking the key…" in shown.text and dialog.SPINNER[0] in shown.text
    assert shown.text.endswith("\r\x1b[K\x1b[?25h"), "the line is taken away, the cursor is back"
    await wait.stop()
