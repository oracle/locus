# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What an answer says a file holds, put next to the readings of that file."""

from __future__ import annotations

from typing import Any

from locus_code.engine import answercheck, dropped, fitting
from locus_code.engine.answercheck import reads
from locus_code.engine.answercheck.words import OTHER, SAME
from test_answercheck import NO, YES, Small, log, one, verdict

#: An answer that gives each of three logs a code: the first two have each other's.
ANSWER = """\
Here are the ERROR codes of the three logs:

- **log04.txt**: `code=E-9079`
- **log05.txt**: `code=E-3266`
- **log06.txt**: `code=E-3560`
"""


def read(number: int, at: int, code: str, call: str = "") -> answercheck.Piece:
    """The call that read one log, and the key its result would be kept under."""
    return answercheck.piece(
        "read",
        {"path": f"logs/log0{number}.txt"},
        log(number, at, code),
        key=dropped.key_for(call or f"call_{number}"),
    )


PIECES = [read(4, 323, "E-3266"), read(5, 374, "E-9079"), read(6, 151, "E-3560")]


def other(asked: str) -> bool:
    """Whether a question is the one about another value in a file."""
    return OTHER.question in asked


def same(asked: str) -> bool:
    """Whether a question is the one about the value a passage gives."""
    return SAME.question in asked


def reader(*against: str, shown: tuple[str, ...] = ()) -> Any:
    """A second reading that holds the reading of the files ``against`` against the answer:
    it finds another value there, and not the one the answer gives. For the files
    ``shown`` it finds the value the answer gives as well."""

    def second(asked: str) -> str:
        doubted = any(f"that read {name}" in asked for name in against)
        if other(asked):
            return YES if doubted else NO
        if same(asked):
            return YES if not doubted or any(f"that read {name}" in asked for name in shown) else NO
        return NO

    return second


# ----------------------------------------------------------- which call read what --


def test_a_file_is_read_by_its_path_and_read_back_by_its_key() -> None:
    held = answercheck.piece(
        "read",
        {"path": "logs/log07.txt"},
        fitting.held_note("read", "logs/log07.txt", 32_079, dropped.key_for("call_7")),
        key=dropped.key_for("call_7"),
    )
    back = answercheck.piece(
        "fetch_tool_result", {"key": dropped.key_for("call_7")}, log(7, 76, "E-6722")
    )
    stray = answercheck.piece("fetch_tool_result", {"key": "locus:result:1:2:bash:c9"}, "ok")
    listing = answercheck.piece("bash", {"command": "ls logs"}, "log04.txt\nlog05.txt")

    assert reads.files([*PIECES, held, back, stray, listing]) == [
        "log04.txt",
        "log05.txt",
        "log06.txt",
        "log07.txt",
        "log07.txt",
        "",
        "",
    ]
    # The model was given the page it read back, and not the reading that was held.
    assert reads.given(back) and not reads.given(held)
    assert fitting.held_note("read", "a.txt", 9_000, None).startswith(reads.HELD)


def test_a_file_the_turn_changed_is_not_one_it_only_read() -> None:
    before = answercheck.piece("read", {"path": "shop/Stock.py"}, "1\tSTOCK = {'apple': 3}")
    change = answercheck.piece("edit", {"path": "shop/stock.py", "old": "3", "new": "4"}, "ok")

    assert reads.files([before, change, PIECES[0]]) == ["", "", "log04.txt"]
    assert reads.name_of("C:\\work\\Shop\\Stock.PY") == "stock.py"


# ------------------------------------------------------- what an answer says of one --


def test_a_line_that_begins_with_a_file_and_gives_something_is_a_passage() -> None:
    names = ["log04.txt", "log05.txt", "log06.txt", ""]

    assert reads.passages(ANSWER, names) == [
        ("- **log04.txt**: `code=E-9079`", "log04.txt"),
        ("- **log05.txt**: `code=E-3266`", "log05.txt"),
        ("- **log06.txt**: `code=E-3560`", "log06.txt"),
    ]
    # A heading with its lines, a row of a table, a line that leads up to the file.
    other_shapes = """\
1. **log04.txt**
   - `ERROR worker-7 stopped: code=E-1320 while flushing batch 763`
   - **Error Code**: `E-1320`

| logs/log05.txt | E-3142 |
From `log06.txt`: **E-2156**
"""
    assert reads.passages(other_shapes, names) == [
        (
            "1. **log04.txt** - `ERROR worker-7 stopped: code=E-1320 while flushing batch 763` "
            "- **Error Code**: `E-1320`",
            "log04.txt",
        ),
        ("| logs/log05.txt | E-3142 |", "log05.txt"),
        ("From `log06.txt`: **E-2156**", "log06.txt"),
    ]


def test_a_file_named_in_passing_or_with_nothing_given_is_not_asked_about() -> None:
    names = ["log04.txt", "log05.txt", "stock.py"]

    said = """\
I added in_stock to shop/stock.py and ran the test suite: all 12 tests pass.
log04.txt and log05.txt both end with code E-1.
- **log04.txt**: read

The parser in mylog04.txt-old is unused: 3 lines.
"""
    assert reads.passages(said, names) == []
    # Of an answer that goes on and on, the first passages are the ones asked about.
    long = "\n".join(f"- log04.txt: line {n} is `x`" for n in range(20))
    assert len(reads.passages(long, names)) == reads.PASSAGES


def test_what_an_answer_says_around_its_passages_is_what_names_no_file() -> None:
    names = ["log04.txt", "log05.txt", "log06.txt"]
    said = """Here are the ERROR codes of the three logs:

- **log04.txt**: `E-9079`
  found near the end
- log05.txt and log06.txt hold nothing of note.

Each was read whole.
"""
    assert reads.passages(said, names) == [
        ("- **log04.txt**: `E-9079` found near the end", "log04.txt")
    ]
    assert reads.around(said, names) == (
        "Here are the ERROR codes of the three logs: Each was read whole."
    )


# ---------------------------------------------------------------- the check --


async def test_a_value_given_to_the_wrong_file_is_found_though_the_results_hold_it() -> None:
    # The first reading finds every code somewhere in the results and calls it shown.
    first = verdict(
        grounded=(
            "log04.txt: `code=E-9079`",
            "log05.txt: `code=E-3266`",
            "log06.txt: `code=E-3560`",
        )
    )
    small = Small(first, second=reader("log04.txt", "log05.txt"))
    made = one(small)

    finding = await made.checker.check(ANSWER, PIECES)

    assert finding is not None
    assert [(said.text, said.shown) for said in finding.contradicted] == [
        (
            "- **log04.txt**: `code=E-9079`",
            "What reading log04.txt returned shows another value there.",
        ),
        (
            "- **log05.txt**: `code=E-3266`",
            "What reading log05.txt returned shows another value there.",
        ),
    ]
    assert finding.grounded == 1, "what the first reading made of those two is not counted"
    # Each passage was asked about next to the reading of its own file, and no other.
    asked = [text for text in small.again if other(text)]
    assert len(asked) == 3
    about = asked[0]
    assert '"- **log04.txt**: `code=E-9079`"' in about
    assert "ERROR worker-4 stopped: code=E-3266" in about, "what log04 shows is there"
    assert "worker-5" not in about and "worker-6" not in about
    # The two that were doubted were asked about the other way round, and no other.
    again = [text for text in small.again if same(text)]
    assert sorted(text.split("that read ")[1][:9] for text in again) == ["log04.txt", "log05.txt"]
    assert about.replace(OTHER.question, SAME.question) in again, "of the same reading"


async def test_a_passage_only_one_of_the_two_questions_goes_against_stands() -> None:
    # A small model now and then says a result shows another value where the line
    # the answer gives stands in it. Asked the other way round, it finds the line.
    small = Small(
        verdict(grounded=("the codes of the three logs",)),
        second=reader("log04.txt", "log05.txt", shown=("log04.txt",)),
    )

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None
    assert [said.text for said in finding.contradicted] == ["- **log05.txt**: `code=E-3266`"]


async def test_a_bare_value_is_put_next_to_the_line_the_answer_says_it_lists() -> None:
    # "log04.txt: `E-9079`" has no word a line of the log could be found by. The
    # line above the list says what it gives: the codes of the ERROR lines.
    bare = "Here are the ERROR codes:\n\n" + "\n".join(
        f"- **log0{number}.txt**: `{code}` (batch {batch})"
        for number, code, batch in ((4, "E-9079", 113), (5, "E-3266", 245), (6, "E-3560", 251))
    )
    small = Small(verdict(grounded=("the codes of the three logs",)), second=reader("log04.txt"))
    made = one(small)

    finding = await made.checker.check(bare, PIECES)

    assert finding is not None
    assert [said.text for said in finding.contradicted] == ["- **log04.txt**: `E-9079` (batch 113)"]
    about = next(text for text in small.again if other(text) and "log04.txt" in text)
    assert "ERROR worker-4 stopped: code=E-3266" in about, "the line of the part left out"
    # What the answer says of the other files finds no line here: a batch 245 and a
    # batch 251 were flushed in this log too, and they have nothing to do with it.
    assert "flushed batch 245" not in about and "flushed batch 251" not in about


async def test_an_answer_that_gives_each_file_its_own_stands() -> None:
    right = (
        ANSWER.replace("E-9079", "E-0000").replace("E-3266", "E-9079").replace("E-0000", "E-3266")
    )
    small = Small(verdict(grounded=("the codes of the three logs",)), second=reader())
    made = one(small)

    assert await made.checker.check(right, PIECES) is None
    assert len([text for text in small.again if other(text)]) == 3
    assert not [text for text in small.again if same(text)], "nothing was doubted"


async def test_a_reading_that_was_held_back_is_nothing_to_hold_against_an_answer() -> None:
    key = dropped.key_for("call_7")
    held = answercheck.piece(
        "read",
        {"path": "logs/log07.txt"},
        fitting.held_note("read", "logs/log07.txt", 32_079, key),
        key=key,
    )
    said = "- **log07.txt**: `code=E-6722`"
    small = Small(verdict(grounded=("log07.txt: `code=E-6722`",)), second=reader("log07.txt"))

    # Nothing but a reading the model was not given: no question is asked.
    assert await one(small).checker.check(said, [held]) is None
    assert not [text for text in small.again if other(text)]
    # Once it is read back, the page is what the answer is put next to.
    back = answercheck.piece("fetch_tool_result", {"key": key}, log(7, 76, "E-1320"))
    finding = await one(small).checker.check(said, [held, back])
    assert finding is not None and finding.contradicted[0].text == said
    (about,) = [text for text in small.again if other(text)]
    assert "Held back, not read yet" not in about and "code=E-1320" in about


async def test_a_question_that_is_not_answered_holds_nothing_against_the_answer() -> None:
    small = Small(verdict(grounded=("the codes",)), second=TimeoutError("too slow"))

    assert await one(small).checker.check(ANSWER, PIECES) is None
