# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What an answer says a file holds, put next to the readings of that file."""

from __future__ import annotations

from typing import Any

from locus_code.engine import answercheck, dropped, fitting
from locus_code.engine.answercheck import reads
from locus_code.engine.answercheck.words import APART, OTHER, QUOTED, SAME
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

#: An answer that quotes nothing and gives no code: looking settles none of it.
PLAIN = """\
What went wrong in the three logs:

- **log04.txt**: 1 worker stopped
- **log05.txt**: 1 worker stopped
- **log06.txt**: 0 workers stopped, all 380 batches flushed
"""


def other(asked: str) -> bool:
    """Whether a question is the one about another value in a file."""
    return OTHER.question in asked


def same(asked: str) -> bool:
    """Whether a question is the one about the value a passage gives."""
    return SAME.question in asked


def quoted(asked: str) -> bool:
    """Whether a question is the one about what a sentence gives a text as."""
    return QUOTED.question in asked


def apart(asked: str) -> bool:
    """Whether a question is the one about a text and the line of the file nearest to it."""
    return APART.question in asked


def reader(*against: str, shown: tuple[str, ...] = (), gives: str = YES, differs: str = YES) -> Any:
    """A second reading that holds the reading of the files ``against`` against the answer:
    it finds another value there, and not the one the answer gives. For the files
    ``shown`` it finds the value the answer gives as well. Asked what a sentence gives
    a text as, it says ``gives``: yes, as something the file holds. Asked whether the
    text and the nearest line of the file differ in what the sentence reports, it says
    ``differs``."""

    def second(asked: str) -> str:
        if quoted(asked):
            return gives
        if apart(asked):
            return differs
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
    # A line that says the file lacks something gives it that.
    assert reads.passages("- log04.txt: no ERROR line found\n- log05.txt: fine", names) == [
        ("- log04.txt: no ERROR line found", "log04.txt")
    ]
    # An answer that goes on and on is taken whole: each passage is looked at.
    long = "\n".join(f"- log04.txt: line {n} is `x`" for n in range(20))
    assert len(reads.passages(long, names)) == 20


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


def test_advice_is_told_from_a_report_by_its_words_outside_what_it_quotes() -> None:
    for advice in (
        "### `settings.py` 1. Wrong: `RETRIES = 0` Suggested: `RETRIES = 3`",
        "### `settings.py` - Wrong: `RETRIES = 0` - Instead: `RETRIES = 3`",
        "### `settings.py` 1. `DEBUG = True` \u2192 `DEBUG = False`",
        "- **settings.py**: set `RETRIES = 3` so that a failed call is tried again",
        "- **Dockerfile**: pin the base image to `python:3.12-slim`",
        '- **settings.py**: `LOG_LEVEL = "info"` would be quieter',
        "- **settings.py**: `TIMEOUT_SECONDS = 3` is too short; use `TIMEOUT_SECONDS = 30`",
        "- **calc.py**: `add` subtracts; the fix is `return a + b`",
    ):
        assert reads.advises(advice), advice
    for report in (
        "- **settings.py**: sets `RETRIES = 3`",
        "- config.yaml: the timeout is set to 45 seconds",
        "- **app.py**: 2 uses of `eval`; the use of `exec` on line 3 is the other",
        "4. **logs/log04.txt**: - **Error**: `ERROR worker-4 stopped: code=E-1424` - **Line**: 278",
        '- **handlers.py**: line 30 has `raise ValueError("use a list instead")`',
        "5. **logs/log05.txt**: - No errors were found; all entries logged successfully.",
    ):
        assert not reads.advises(report), report


# ---------------------------------------------------------------- the check --


async def test_a_value_given_to_the_wrong_file_is_found_by_looking() -> None:
    # The first reading finds every code somewhere in the results and calls it shown.
    first = verdict(
        grounded=(
            "log04.txt: `code=E-9079`",
            "log05.txt: `code=E-3266`",
            "log06.txt: `code=E-3560`",
        )
    )
    small = Small(first, second=reader())

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None
    assert [(said.text, said.shown) for said in finding.contradicted] == [
        (
            "- **log04.txt**: `code=E-9079`",
            "That text is in what reading log05.txt returned, not log04.txt.",
        ),
        (
            "- **log05.txt**: `code=E-3266`",
            "That text is in what reading log04.txt returned, not log05.txt.",
        ),
    ]
    assert finding.grounded == 1, "what the first reading made of those two is not counted"
    # Which reading holds the text was looked up. The model was asked one thing about
    # each of the two: what the sentence gives the text as. About the third, nothing.
    assert all(quoted(text) for text in small.again)
    assert [text.split("[the text it gives]\n")[1].split("\n")[0] for text in small.again] == [
        "code=E-9079",
        "code=E-3266",
    ]
    assert "worker-" not in "".join(small.again), "no result is read for it"


async def test_a_value_given_bare_is_looked_up_as_a_quote_is() -> None:
    bare = "Here are the ERROR codes:\n\n" + "\n".join(
        f"- **log0{number}.txt**: {code} (batch {batch})"
        for number, code, batch in ((4, "E-9079", 113), (5, "E-3266", 245), (6, "E-3560", 251))
    )
    small = Small(verdict(grounded=("the codes of the three logs",)), second=reader())

    finding = await one(small).checker.check(bare, PIECES)

    assert finding is not None
    assert [(said.text, said.shown) for said in finding.contradicted] == [
        (
            "- **log04.txt**: E-9079 (batch 113)",
            "That text is in what reading log05.txt returned, not log04.txt.",
        ),
        (
            "- **log05.txt**: E-3266 (batch 245)",
            "That text is in what reading log04.txt returned, not log05.txt.",
        ),
    ]
    assert len(small.again) == 2 and all(quoted(text) for text in small.again)


async def test_a_text_the_sentence_gives_as_something_else_is_not_held_against_it() -> None:
    said = "- **log04.txt**: `code=E-3266`, which the runbook lists next to `code=E-0000`"
    small = Small(verdict(grounded=("the code of log04",)), second=reader(gives=NO))

    assert await one(small).checker.check(said, PIECES) is None
    (asked,) = small.again
    assert quoted(asked) and "[the text it gives]\ncode=E-0000\n" in asked


async def test_every_file_of_a_long_answer_is_looked_at_and_the_right_ones_not_asked() -> None:
    # Twelve logs, each quoted rightly but the last: it has the line of the first.
    codes = [f"E-{4100 + number}" for number in range(1, 13)]
    pieces = [
        answercheck.piece(
            "read", {"path": f"logs/run{number:02d}.txt"}, log(number % 10, 40 + number, code)
        )
        for number, code in enumerate(codes, start=1)
    ]
    given = [*codes[:11], codes[0]]
    said = "What went wrong in each:\n\n" + "\n".join(
        f"{number}. **logs/run{number:02d}.txt**\n   - Error: `stopped: code={code} while flushing`"
        for number, code in enumerate(given, start=1)
    )
    small = Small(verdict(grounded=("what went wrong in each",)), second=reader())

    finding = await one(small).checker.check(said, pieces)

    assert finding is not None
    assert [(said.text[:22], said.shown) for said in finding.contradicted] == [
        (
            "12. **logs/run12.txt**",
            "That text is in what reading run01.txt returned, not run12.txt.",
        )
    ]
    assert len(small.again) == 1, "eleven passages stand in the reading of their file"


async def test_a_line_much_like_one_of_the_file_is_held_where_they_differ_in_what_is_said() -> None:
    line = "ERROR worker-4 stopped: code=E-3266 while flushing batch 113"
    wrong = f"- **log04.txt**: `323 2026-12-27T10:04:22Z {line}`".replace("E-3266", "E-7777")
    small = Small(verdict(grounded=("the line of log04",)), second=reader())

    finding = await one(small).checker.check(wrong, PIECES)

    assert finding is not None
    assert finding.contradicted[0].shown == (
        f"What reading log04.txt returned has: 323 2026-12-27T10:04:22Z {line}"
    )
    # The words in which the two differ were looked up and put in front of the model.
    (asked,) = [text for text in small.again if apart(text)]
    assert f"[the line of the file nearest to it]\n323 2026-12-27T10:04:22Z {line}\n" in asked
    assert "the text has: code=E-7777\nthe line has: code=E-3266\n" in asked
    # The line of the file with the time of another: what it reports is the file's.
    slip = f"- **log04.txt**: `2026-12-27T10:04:31Z {line}`"
    small = Small(verdict(grounded=("the line of log04",)), second=reader(differs=NO))
    assert await one(small).checker.check(slip, PIECES) is None
    (asked,) = [text for text in small.again if apart(text)]
    assert "the text has: 2026-12-27T10:04:31Z\nthe line has: 2026-12-27T10:04:22Z" in asked
    assert [text for text in small.again if other(text)] == [], "its line is the file's"
    # What such a passage says the file lacks is asked about next to the reading.
    more = f"{slip} - **Code**: none, the log has no ERROR line"
    small = Small(verdict(grounded=("log04",)), second=reader("log04.txt", differs=NO))
    finding = await one(small).checker.check(more, PIECES)
    assert finding is not None
    assert finding.contradicted[0].shown == (
        "What reading log04.txt returned shows another value there."
    )


SETTINGS = answercheck.piece(
    "read",
    {"path": "src/settings.py"},
    "     1\tDEBUG = True\n     2\tTIMEOUT_SECONDS = 3\n     3\tRETRIES = 0\n",
)


async def test_what_an_answer_would_write_in_place_of_a_line_is_not_held_against_it() -> None:
    small = Small(verdict(grounded=("the review",)), second=reader())

    # The line of the file, and next to it another value for it: nothing is asked.
    beside = "- **settings.py**: `RETRIES = 0` / `RETRIES = 3`"
    assert await one(small).checker.check(beside, [SETTINGS]) is None
    # Advice, by its words: the passage is not put next to the reading at all.
    advice = "- **settings.py**: set `RETRIES = 3` so that a failed call is tried again"
    assert await one(small).checker.check(advice, [SETTINGS]) is None
    assert small.again == []
    # Said as what the file holds, the same value is held against the answer.
    report = "- **settings.py**: sets `RETRIES = 3`"
    finding = await one(small).checker.check(report, [SETTINGS])
    assert finding is not None
    assert finding.contradicted[0].shown == "What reading settings.py returned has: 3 RETRIES = 0"
    (asked,) = [text for text in small.again if apart(text)]
    assert "the text has: 3\nthe line has: 0" in asked


async def test_a_line_like_none_the_turn_read_is_said_without_a_second_question() -> None:
    invented = "- **log04.txt**: `PANIC kernel halted: fault=0x7f3a in scheduler`"
    small = Small(verdict(grounded=("the line of log04",)), second=reader())

    finding = await one(small).checker.check(invented, PIECES)

    assert finding is not None
    assert finding.contradicted[0].shown == "No call of this turn returned that text for log04.txt."
    assert [quoted(text) for text in small.again] == [True]


async def test_what_looking_does_not_settle_is_asked_both_ways_round() -> None:
    small = Small(verdict(grounded=("what went wrong",)), second=reader("log06.txt"))

    finding = await one(small).checker.check(PLAIN, PIECES)

    assert finding is not None
    assert [(said.text, said.shown) for said in finding.contradicted] == [
        (
            "- **log06.txt**: 0 workers stopped, all 380 batches flushed",
            "What reading log06.txt returned shows another value there.",
        )
    ]
    # Each passage was asked about next to the reading of its own file, and no other.
    asked = [text for text in small.again if other(text)]
    assert len(asked) == 3
    about = next(text for text in asked if "that read log06.txt" in text)
    assert '"- **log06.txt**: 0 workers stopped, all 380 batches flushed"' in about
    assert "ERROR worker-6 stopped: code=E-3560" in about, "the line of the part left out"
    assert "worker-4" not in about and "worker-5" not in about
    assert "a later one that leaves a line out does not take it back" in about
    # The one that was doubted was asked about the other way round, and no other.
    again = [text for text in small.again if same(text)]
    assert [text.split("that read ")[1][:9] for text in again] == ["log06.txt"]
    assert about.replace(OTHER.question, SAME.question) in again, "of the same reading"


async def test_what_a_passage_says_a_file_lacks_is_asked_about_though_its_quote_stands() -> None:
    line = "`ERROR worker-4 stopped: code=E-3266 while flushing batch 113`"
    small = Small(verdict(grounded=("the line of log04",)), second=reader())
    # Every text it gives stands: shown, and nothing is asked.
    assert await one(small).checker.check(f"- **log04.txt**: {line}", PIECES) is None
    assert small.again == []
    # What it says is not there cannot be looked up.
    assert await one(small).checker.check(f"- **log04.txt**: {line}, no other", PIECES) is None
    assert [other(text) for text in small.again] == [True]
    assert reads.denies("- **log04.txt**: `code=E-1` - Code: not found in this log")
    assert reads.denies("- log04.txt: the worker didn\u2019t stop")
    assert not reads.denies("- **log04.txt**: `no route to host` on line 12")


async def test_a_passage_only_one_of_the_two_questions_goes_against_stands() -> None:
    # A small model now and then says a result shows another value where the line
    # the answer gives stands in it. Asked the other way round, it finds the line.
    small = Small(
        verdict(grounded=("what went wrong",)),
        second=reader("log05.txt", "log06.txt", shown=("log05.txt",)),
    )

    finding = await one(small).checker.check(PLAIN, PIECES)

    assert finding is not None
    assert [said.text for said in finding.contradicted] == [
        "- **log06.txt**: 0 workers stopped, all 380 batches flushed"
    ]


async def test_an_answer_that_gives_each_file_its_own_stands() -> None:
    right = (
        ANSWER.replace("E-9079", "E-0000").replace("E-3266", "E-9079").replace("E-0000", "E-3266")
    )
    small = Small(verdict(grounded=("the codes of the three logs",)), second=reader())

    assert await one(small).checker.check(right, PIECES) is None
    assert small.again == [], "looking settled all three: nothing was asked"


async def test_the_questions_have_limits_of_their_own() -> None:
    pieces = [
        answercheck.piece(
            "read", {"path": f"logs/run{number:02d}.txt"}, log(number % 10, 60, "E-1")
        )
        for number in range(1, 13)
    ]
    # Ten passages that give nothing to look up, and two that give a text the
    # reading of their file does not hold: one bare, one quoted.
    said = "\n".join(f"- run{number:02d}.txt: 1 worker stopped" for number in range(1, 11))
    said += "\n- run11.txt: E-7777\n- run12.txt: `stopped: code=E-9999 while flushing`"
    small = Small(verdict(grounded=("what went wrong",)), second=reader())

    finding = await one(small).checker.check(said, pieces)

    assert finding is not None
    assert [said.text[:11] for said in finding.contradicted] == ["- run11.txt", "- run12.txt"]
    # A text that is missing is asked about for what it is given as: no result is read.
    assert len([text for text in small.again if quoted(text)]) == 2
    # Next to a reading, the first passages are the ones asked about.
    asked = [text.split("that read ")[1][:9] for text in small.again if other(text)]
    assert asked == [f"run{number:02d}.txt" for number in range(1, reads.PASSAGES + 1)]
    assert reads.QUOTES > reads.PASSAGES


async def test_a_reading_that_was_held_back_is_nothing_to_hold_against_an_answer() -> None:
    key = dropped.key_for("call_7")
    held = answercheck.piece(
        "read",
        {"path": "logs/log07.txt"},
        fitting.held_note("read", "logs/log07.txt", 32_079, key),
        key=key,
    )
    said = "- **log07.txt**: `code=E-6722`"
    small = Small(verdict(grounded=("log07.txt: `code=E-6722`",)), second=reader())

    # Nothing but a reading the model was not given: no question is asked.
    assert await one(small).checker.check(said, [held]) is None
    assert small.again == []
    # Once it is read back, the page is what the answer is put next to.
    back = answercheck.piece("fetch_tool_result", {"key": key}, log(7, 76, "E-1320"))
    finding = await one(small).checker.check(said, [held, back])
    assert finding is not None and finding.contradicted[0].text == said
    assert finding.contradicted[0].shown == (
        "What reading log07.txt returned has: 76 2026-12-27T10:07:22Z ERROR worker-7 stopped: "
        "code=E-1320 while flushing batch 113"
    )


async def test_a_line_the_note_for_a_held_reading_carries_was_given_to_the_model() -> None:
    # The note that stands for a held result has its lines nearest to the request.
    # An answer that gives one of them has it from a call of the turn.
    key = dropped.key_for("call_7")
    whole = log(7, 76, "E-6722")
    note = fitting.held_note(
        "read", "logs/log07.txt", 32_079, key, dropped.near(whole, frozenset({"error"}))
    )
    held = answercheck.piece("read", {"path": "logs/log07.txt"}, note, key=key)
    page = "\n".join(whole.splitlines()[200:])
    back = answercheck.piece("fetch_tool_result", {"key": key, "offset": 16_000}, page)
    assert "E-6722" in note and "E-6722" not in page
    small = Small(verdict(grounded=("the code of log07",)), second=reader())

    assert await one(small).checker.check("- **log07.txt**: `code=E-6722`", [held, back]) is None
    assert small.again == []


async def test_a_text_is_missing_only_from_a_file_the_turn_read_from_its_first_line() -> None:
    # The turn read forty lines from the middle of the file. A line the answer quotes
    # from outside them may come from an earlier turn: it is left to a reading.
    part = "\n".join(log(4, 323, "E-3266").splitlines()[200:240])
    some = answercheck.piece("read", {"path": "logs/log04.txt", "offset": 200, "limit": 40}, part)
    said = "- **log04.txt**: `ERROR worker-4 stopped: code=E-3266 while flushing batch 113`"
    small = Small(verdict(grounded=("the line of log04",)), second=reader())

    assert await one(small).checker.check(said, [some]) is None
    assert [other(text) for text in small.again] == [True], "asked of the reading, and not held"
    # A reading with a limit and no offset began at the top.
    top = answercheck.piece("read", {"path": "logs/log04.txt", "limit": 2_000}, log(4, 323, "E-1"))
    small = Small(verdict(grounded=("the line of log04",)), second=reader())
    assert await one(small).checker.check(said, [top]) is not None
    # Nor is a text missing that a search of the turn returned: a call showed it.
    found = answercheck.piece(
        "grep",
        {"pattern": "ERROR", "path": "logs"},
        "logs/log04.txt:323:2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-7777 while "
        "flushing batch 113",
    )
    said = "- **log04.txt**: `ERROR worker-4 stopped: code=E-7777 while flushing batch 113`"
    small = Small(verdict(grounded=("the line of log04",)), second=reader())
    assert await one(small).checker.check(said, [PIECES[0], found]) is None
    assert not [text for text in small.again if quoted(text)]


async def test_a_file_read_too_many_calls_ago_to_be_kept_whole_is_let_go() -> None:
    evidence: list[answercheck.Piece] = []
    answercheck.record(evidence, read(4, 323, "E-3266"))
    for number in range(answercheck.WHOLE_CALLS):
        answercheck.record(evidence, answercheck.piece("bash", {"command": f"step {number}"}, "ok"))
    answercheck.record(evidence, read(5, 374, "E-9079"))
    assert evidence[0].returned() is None and evidence[-1].returned() is not None
    small = Small(verdict(grounded=("the codes",)), second=reader())

    said = "- **log04.txt**: `code=E-9079`\n- **log05.txt**: `code=E-3266`"
    finding = await one(small).checker.check(said, evidence)

    # The line may stand in what was let go of log04: only log05 is spoken for.
    assert finding is not None
    assert [said.text for said in finding.contradicted] == ["- **log05.txt**: `code=E-3266`"]


async def test_a_question_that_is_not_answered_holds_nothing_against_the_answer() -> None:
    small = Small(verdict(grounded=("the codes",)), second=TimeoutError("too slow"))

    assert await one(small).checker.check(ANSWER, PIECES) is None
    assert await one(small).checker.check(PLAIN, PIECES) is None
