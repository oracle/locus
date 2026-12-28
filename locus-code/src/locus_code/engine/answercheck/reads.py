# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What an answer says a file holds, next to the reading of that file.

The first reading sorts a whole answer against every call of the turn. A small
model finds a value somewhere in the results and takes the report for shown:
an answer that gives one file the error of another passes, because that error
is in the results too. Which call read which file is no matter of reading,
though. The engine made the calls, so it knows.

So each passage of the answer that begins with one file the turn read, and
gives something for it, is put next to the results of reading that file and no
others, with a typed question (:mod:`locus.decision`): does a result show
another value there than the passage gives. A passage that is doubted is
asked about once more, the other way round: does a result show the value the
passage gives. Only a passage both questions go against is held against the
answer, since a small model now and then answers one of them wrongly for a
line that stands in the result word for word.

It is asked of little, so that it is seldom asked for nothing:

* of a passage that begins with the file ("log04.txt: code E-1"), as a list
  of findings does, and not of a sentence that names it in passing;
* of a file the turn only read: what an answer says of a file it changed is
  about the change;
* of readings the model was given. One that was held back is no result, and
  a passage with nothing but such readings is not asked about.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import PurePosixPath

from locus.decision import Decision as Answers
from locus.decision import Field

from locus_code.engine.answercheck.runs import CHANGES, Piece
from locus_code.engine.answercheck.words import OTHER, SAME

#: Tools whose call reads one named file, and the tool that reads a kept result back.
READS = frozenset({"read"})
READS_BACK = "fetch_tool_result"
#: Passages of one answer that are put next to a reading, at most, and the most of one.
PASSAGES = 8
PASSAGE_CHARS = 600
#: What stands in place of a result the model was not given begins with this.
HELD = "[Held back, not read yet:"

Typed = Callable[[str, Sequence[Field]], Awaitable[Answers | None]]
#: The record of some calls, read for the lines nearest to some words of the answer.
Record = Callable[[Sequence[Piece], str], str]

#: Something a passage gives for a file: a number, or words it quotes.
_VALUE = re.compile(r"\d|`[^`]+`|\"[^\"]+\"")
#: What a line of a list begins with before it says anything: a bullet, a
#: number, the bar of a table, the marks of emphasis.
_MARKS = re.compile(r"^[\s>*•\-\d.)|#`_]+")
#: How far into a line the name of its file may begin: after "From `", "In
#: logs/", "File: ".
LEAD_CHARS = 16


def name_of(path: str) -> str:
    """The name a file goes by in an answer: the last part of its path, in lower case."""
    return PurePosixPath(path.replace("\\", "/")).name.lower()


def files(pieces: Sequence[Piece]) -> list[str]:
    """For each call, the name of the file it read; empty for a call that read none.

    A file is read by its path, and read back by the key a reading of it was
    kept under. A file the turn changed is left out, with every reading of it.
    """
    changed = {name_of(piece.subject) for piece in pieces if piece.tool in CHANGES}
    kept: dict[str, str] = {}
    names = []
    for piece in pieces:
        name = ""
        if piece.tool in READS and piece.subject:
            name = name_of(piece.subject)
            if piece.key:
                kept[piece.key] = name
        elif piece.tool == READS_BACK:
            name = kept.get(piece.subject, "")
        names.append("" if name in changed else name)
    return names


def _names(line: str, name: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", line) is not None


def _begins(line: str, name: str) -> bool:
    """Whether ``line`` begins with the file ``name``, after the marks of a list."""
    return 0 <= _MARKS.sub("", line).find(name) <= LEAD_CHARS


def _sorted(answer: str, names: Sequence[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """The passages of ``answer`` about one file each, and the lines outside every passage."""
    wanted = sorted(set(names) - {""})
    found: list[tuple[str, str]] = []
    rest: list[str] = []
    open_name = ""
    held: list[str] = []

    def close() -> None:
        text = " ".join(held)[:PASSAGE_CHARS]
        outside = text.lower().replace(open_name, " ")
        if open_name and _VALUE.search(outside):
            found.append((text, open_name))

    for line in answer.splitlines():
        text = " ".join(line.split())
        named = [name for name in wanted if _names(text.lower(), name)]
        if not text or named:
            close()
            open_name, held = "", []
        if len(named) == 1 and _begins(text.lower(), named[0]):
            open_name, held = named[0], [text]
        elif open_name and text:
            held.append(text)
        elif text and not named:
            rest.append(text)
    close()
    return found, rest


def passages(answer: str, names: Sequence[str]) -> list[tuple[str, str]]:
    """The passages of ``answer`` that begin with one file of ``names`` and give something
    for it.

    A passage is a line that begins with one file and names no other, with
    the lines under it up to the next line that names a file, or an empty
    one: a list gives each file a line, or a heading and a few lines.
    """
    return _sorted(answer, names)[0][:PASSAGES]


def around(answer: str, names: Sequence[str]) -> str:
    """What ``answer`` says outside every passage: the lines that name no file.

    "log04.txt: E-1" has no word a line of the log could be found by. The line
    above the list says what the list gives: the codes of the errors. What the
    answer says of the other files is left out: their values are in this file
    too, in lines that have nothing to do with them.
    """
    return " ".join(_sorted(answer, names)[1])


def given(piece: Piece) -> bool:
    """Whether the model was given the result of ``piece``: not one held back."""
    return not piece.text.partition("\n")[2].startswith(HELD)


def asked(passage: str, name: str, record: str) -> str:
    """What the question about ``passage`` is asked of."""
    return (
        f'[sentence from the agent\'s last message]\n"{passage}"\n\n'
        f"[the calls of the turn that read {name}, in order, each with what it returned; "
        f"a later result replaces an earlier one]\n{record}"
    )


async def misread(
    answer: str, pieces: Sequence[Piece], typed: Typed, record: Record
) -> list[tuple[str, str]]:
    """The passages of ``answer`` a reading is against, each with the file it names.

    ``record`` writes down the calls about one file as the judge reads them: a
    long result for the lines nearest to the passage and to what the answer
    says around its passages (:func:`around`). A question that is not answered
    holds nothing against the answer.
    """
    names = files(pieces)
    about = {
        name: [piece for piece, read in zip(pieces, names, strict=True) if read == name]
        for name in set(names) - {""}
    }
    doubted = [
        (passage, name, [piece for piece in about[name] if given(piece)])
        for passage, name in passages(answer, names)
    ]
    doubted = [entry for entry in doubted if entry[2]]
    beside = around(answer, names)

    async def against(passage: str, name: str, read: Sequence[Piece]) -> bool:
        text = asked(passage, name, record(read, f"{passage} {beside}"))
        other = await typed(text, [OTHER])
        if other is None or other[OTHER.name].p_yes < 0.5:
            return False
        same = await typed(text, [SAME])
        return same is not None and same[SAME.name].p_yes < 0.5

    held = await asyncio.gather(*(against(*entry) for entry in doubted))
    return [(passage, name) for (passage, name, _), yes in zip(doubted, held, strict=True) if yes]
