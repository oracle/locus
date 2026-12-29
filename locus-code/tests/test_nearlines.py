# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The lines of a text nearest to some words."""

from __future__ import annotations

from locus_code.engine import nearlines


def log(error_at: int, lines: int = 200) -> str:
    rows = [f"{n:4d}\t10:00:{n % 60:02d} INFO worker flushed batch {n}" for n in range(lines)]
    rows[error_at] = f"{error_at:4d}\t10:00:00 ERROR worker stopped: code=E-4411"
    return "\n".join(rows)


def test_the_words_of_a_text_leave_out_the_ones_that_say_nothing() -> None:
    assert nearlines.words("List the code of the ERROR line of each") == {
        "list",
        "code",
        "error",
        "line",
    }


def test_the_one_line_that_holds_a_word_of_its_own_is_picked() -> None:
    said = nearlines.words("list the code of the ERROR line of each file")
    found = nearlines.pick(log(120), said, 600)
    assert found == [" 120\t10:00:00 ERROR worker stopped: code=E-4411"]


def test_a_plural_finds_the_line_that_holds_the_singular() -> None:
    said = nearlines.words("No errors reported; all batches were processed successfully")
    assert "error" in said and "errors" not in said
    assert nearlines.pick(log(120), said, 600) == [
        " 120\t10:00:00 ERROR worker stopped: code=E-4411"
    ]
    # A word that ends in a doubled s is no plural, and a short one is left as it is.
    assert nearlines.words("the class has a bus") == {"class", "bus"}


def test_words_that_are_all_over_the_text_pick_nothing() -> None:
    assert nearlines.pick(log(120), nearlines.words("which worker flushed a batch"), 600) == []


def test_a_word_two_lines_hold_counts_only_when_less_is_asked() -> None:
    text = "alpha one\nbeta two\nalpha three\ngamma four\n" + "delta\n" * 20
    said = nearlines.words("alpha")
    assert nearlines.pick(text, said, 600) == []
    assert nearlines.pick(text, said, 600, least=0.5) == ["alpha one", "alpha three"]


def test_the_lines_come_in_the_order_of_the_text_and_within_the_room() -> None:
    text = "\n".join(f"row {n} holds token{n}" for n in range(10))
    said = nearlines.words("token7 token2 token5")
    assert nearlines.pick(text, said, 600) == [
        "row 2 holds token2",
        "row 5 holds token5",
        "row 7 holds token7",
    ]
    # Room for two: the first two found, still in the order of the text.
    assert nearlines.pick(text, said, 40) == ["row 2 holds token2", "row 5 holds token5"]


def test_a_long_line_is_cut_around_the_word() -> None:
    line = "x" * 600 + " needle " + "y" * 600
    (found,) = nearlines.pick(f"first\n{line}\nlast", nearlines.words("needle"), 600)
    assert "needle" in found
    assert found.startswith("…")
    assert found.endswith("…")
    assert len(found) <= nearlines.LINE_CHARS + 2
