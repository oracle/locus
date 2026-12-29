# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Whether the reading of a file holds what an answer gives it, looked up."""

from __future__ import annotations

from locus_code.engine.answercheck import looks
from locus_code.engine.answercheck.looks import Kept, Look
from test_answercheck import log

LOG = Kept(log(4, 323, "E-3266"))
CODE = Kept(
    "     1\tfrom decimal import Decimal\n"
    "     2\t\n"
    "     3\tdef total(items: list[Item], tax: Decimal = Decimal(0)) -> Decimal:\n"
    '     4\t    """The price of ``items`` with ``tax``."""\n'
    "     5\t    return sum(item.price for item in items) * (1 + tax)\n"
)


def test_a_text_stands_word_for_word_whatever_its_spacing_and_case() -> None:
    assert LOG.holds("ERROR worker-4 stopped: code=E-3266 while flushing batch 113")
    assert LOG.holds("error  worker-4   stopped")
    assert LOG.holds("323\t2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266")
    assert LOG.holds("code=E-3266") and LOG.holds("E-3266")
    assert not LOG.holds("ERROR worker-4 stopped: code=E-9079 while flushing batch 113")
    # The line with the time of another line, seven lines down, is not the line.
    assert not LOG.holds("2026-12-27T10:04:30Z ERROR worker-4 stopped: code=E-3266")


def test_a_quote_an_answer_shortened_stands_where_its_words_do() -> None:
    # A signature without its types, a line with its middle left out.
    assert CODE.holds("def total(items, tax)")
    assert CODE.holds("return sum(item.price … (1 + tax)")
    assert LOG.holds("ERROR worker-4 ... flushing batch 113")
    assert not CODE.holds("ERROR ... batch")
    # Two lines as one, without the numbers the reading gave them, word for word or not.
    assert CODE.holds('"""The price of ``items`` with ``tax``.""" return sum(item.price for item')
    assert CODE.holds("def total(items, tax): return sum(item.price for item in items)")
    # Words that are all in the file, in another order or far apart, are no quote of it.
    assert not CODE.holds("return sum(tax for item in items)")
    assert not LOG.holds("ERROR worker-4 stopped: flushed batch 480")


def test_the_number_of_a_line_is_the_tool_s_and_a_wrong_one_takes_nothing_from_the_line() -> None:
    line = "2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266 while flushing batch 113"

    assert LOG.holds(f"232\t{line}"), "the line stands, under another number"
    assert LOG.holds(f"323\\t{line}"), "and with its tab written out"
    assert not LOG.holds(f"323\t{line}".replace("E-3266", "E-9079"))
    assert not LOG.holds("9999")


def test_what_a_passage_gives_is_what_it_quotes_and_the_values_it_gives_bare() -> None:
    quotes, values = looks.gives(
        '4. **logs/log04.txt**: - Error: `code=E-3266` at 10:04:22Z, batch 113 ("stopped")',
        "log04.txt",
    )
    assert quotes == ["code=E-3266", "stopped"]
    assert values == ["10:04:22Z", "113"], "not the file, and not the number of the list"
    # The file named in backticks is no quote of it, and marks alone quote nothing.
    assert looks.gives("- `logs/log04.txt`: **E-3266** `->`", "log04.txt") == ([], ["E-3266"])
    assert looks.gives("From ``log04.txt``: ``code=E-1``, nothing else", "log04.txt") == (
        ["code=E-1"],
        [],
    )
    # A fenced block is quoted without the name of its language.
    fenced = "**calc.py** ```python def total(items, tax): return 0 ```"
    assert looks.gives(fenced, "calc.py") == (["def total(items, tax): return 0 "], [])


def test_looking_settles_a_passage_or_leaves_it_to_a_reading() -> None:
    other = [Kept(log(5, 374, "E-9079"))]

    def look(passage: str, rest: list[Kept] | None = None) -> tuple[Look, tuple[str, ...]]:
        found = looks.look(passage, "log04.txt", [LOG], [] if rest is None else rest)
        return found.look, found.things

    # Every text it gives stands in the reading: shown.
    assert look("- log04.txt: `code=E-3266` (batch 113)") == (Look.SHOWN, ())
    # A text with a long word that no call returned for the file: missing, quoted or bare.
    assert look("- log04.txt: `code=E-9079`") == (Look.MISSING, ("code=E-9079",))
    assert look("- log04.txt: E-9079 (batch 113)") == (Look.MISSING, ("E-9079",))
    assert look("- log04.txt: `code=E-3266`, then `code=E-9079` and E-7777") == (
        Look.MISSING,
        ("code=E-9079", "E-7777"),
    )
    # A count, a short name: the agent's own, as likely as the file's.
    assert look("- log04.txt: 12 errors in `run`") == (Look.OPEN, ())
    assert look("- log04.txt: 380 lines") == (Look.OPEN, ()), "it stands, and tells nothing"
    assert look("- log04.txt: nothing went wrong") == (Look.OPEN, ())
    # A text that a search or a command of the turn returned was shown by a call.
    assert look("- log04.txt: `code=E-9079`", other) == (Look.OPEN, ())
    # One of the turn's other calls is no longer kept whole: nothing is found missing.
    assert looks.look("- log04.txt: `code=E-9079`", "log04.txt", [LOG], None).look is Look.OPEN


def test_the_nearest_line_is_one_that_holds_half_the_words_of_the_text() -> None:
    wrong = "ERROR worker-4 stopped: code=E-9079 while flushing batch 637"

    assert looks.near(wrong, [LOG]) == (
        "323 2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266 while flushing batch 113"
    )
    assert looks.near("PANIC kernel halted: fault=0x7f3a in scheduler", [LOG]) == ""
    assert looks.near(wrong, []) == ""
    assert looks.telling("code=E-1") and not looks.telling("E-1") and not looks.telling("run")
    # The words in which a text and a line differ, each way.
    line = "323 2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266 while flushing batch 113"
    assert looks.differ(wrong, line) == ("code=E-9079 637", "2026-12-27T10:04:22Z code=E-3266 113")
    assert looks.differ("ERROR worker-4 stopped:", line)[0] == ""
    # The number a reading gives the line is the tool's, and a written-out tab is no word.
    assert looks.differ("RETRIES = 3", "3 RETRIES = 0") == ("3", "0")
    assert looks.differ("76\\t2026-12-27T10:04:31Z ERROR", line)[0] == "2026-12-27T10:04:31Z"


def test_a_text_given_next_to_the_line_of_the_file_is_what_would_be_written_in_its_place() -> None:
    line = "3 RETRIES = 0"
    assert looks.beside("### `settings.py` 1. Wrong: `RETRIES = 0` Suggested: `RETRIES = 3`", line)
    assert looks.beside("- settings.py: `RETRIES = 0`, or `RETRIES = 3` with a backoff", line)
    # The line with something added holds the line.
    assert looks.beside(
        "- calc.py: `return total / len(items) if items else 0`", "7 return total / len(items)"
    )
    # A passage that gives only another value does not give the line.
    assert not looks.beside("- settings.py: sets `RETRIES = 3`", line)
    assert not looks.beside(
        "4. **log04.txt**: `ERROR worker-4 stopped: code=E-9079 while flushing batch 637`",
        "323 2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266 while flushing batch 113",
    )
