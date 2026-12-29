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
gives something for it or says it lacks something, is put next to the results
of reading that file and no others.

First the engine looks (:mod:`~locus_code.engine.answercheck.looks`). It kept
what each call returned, so whether a reading holds the line a passage quotes
is looked up and not asked:

* A passage whose every quote and value stands in a reading of its file is
  shown, and no question is asked about it. One that also says the file
  lacks something ("and no other ERROR line") is the exception: what is not
  there cannot be looked up, so it is asked about next to the reading.
* A passage that gives a text no call of the turn returned for its file is
  asked about for what the sentence gives the text as: a line of the file, or
  what the code would do, a command, its own words. Given as what the file
  holds, it is held against the answer where the text is in the reading of
  another file, and where the reading of its own holds nothing like it.
* A text much like a line of the file is not held where the passage gives
  that line too: it is what the answer would write in its place.
* Where the reading holds a line much like the text, one more thing is
  asked: do the two differ in what the sentence reports. A small model copies
  a line with the time of another now and then, and the error it reports is
  still the file's.

What looking does not settle is asked of the model next to the reading, with
a typed question (:mod:`locus.decision`): does a result show another value
there than the passage gives. A passage that is doubted is asked about once
more, the other way round: do the results show what the passage says. Only a
passage both questions go against is held against the answer, since a small
model now and then answers one of them wrongly for a line that stands in the
result word for word. A passage that says the file holds none of something
("no ERROR line") is against a reading that holds one, and both questions
say so.

An answer about any number of files is looked at whole. The questions have
limits: :data:`QUOTES` passages are asked about for a text they give, and
:data:`PASSAGES` next to a reading.

It is asked of little, so that it is seldom asked for nothing:

* of a passage that begins with the file ("log04.txt: code E-1"), as a list
  of findings does, and not of a sentence that names it in passing;
* of a file the turn only read: what an answer says of a file it changed is
  about the change;
* of a passage that reports. One whose words make it advice ("should",
  "instead", "set the timeout to") says what the file should hold;
* of readings the model was given. One that was held back is no result, and
  a passage with nothing but such readings is not asked about;
* of readings that are kept whole. In a turn of more calls than are kept
  (:data:`~locus_code.engine.answercheck.evidence.WHOLE_CALLS`) the oldest
  are shortened, and a passage about a file read that long ago is let go: the
  line it gives may stand in the part that is gone;
* a text is held to be missing only from a file the turn read from its
  first line. A turn that read lines 40 to 80 may quote line 12 from an
  earlier turn, which the check does not see.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from pathlib import PurePosixPath
from typing import NamedTuple

from locus.decision import Decision as Answers
from locus.decision import Field

from locus_code.engine.answercheck import looks
from locus_code.engine.answercheck.looks import Kept, Look
from locus_code.engine.answercheck.runs import CHANGES, Piece
from locus_code.engine.answercheck.words import APART, OTHER, QUOTED, SAME

#: Tools whose call reads one named file, and the tool that reads a kept result back.
READS = frozenset({"read"})
READS_BACK = "fetch_tool_result"
#: Passages of one answer the model is asked about next to a reading, at most, and
#: the most of one.
PASSAGES = 8
PASSAGE_CHARS = 600
#: Passages it is asked about for a text they give, at most, and the texts of
#: one passage. Those questions read no result, so there is room for more of
#: them.
QUOTES = 16
TEXTS = 3
#: What is shown of a text an answer quotes, and of a line of a result, in a notice.
SHOWN_CHARS = 110
#: Where a call says its reading begins, and the first line of a file as each
#: way of saying it counts it.
_BEGINS = re.compile(r'"(offset|line_start)"\s*:\s*(\d+)')
_FIRST_LINE = {"offset": 0, "line_start": 1}
#: What stands in place of a result the model was not given begins with this.
HELD = "[Held back, not read yet:"
#: Words that make a passage advice: what the file should hold, and not what
#: it holds. A small model takes "set `RETRIES = 3`" for a setting the file
#: has, so this is read from the words, outside what the passage quotes: a
#: word of advice anywhere, or a verb that tells the reader what to do where
#: a clause begins. They cost a report now and then ("it should be 30, and it
#: is 45"): such a passage is not put next to the reading.
_ADVICE = re.compile(
    r"\b(?:should|would|could|must|ought|needs?\s+to|recommend\w*|suggest\w*|consider\w*|"
    r"propos\w+|advis\w+|prefer\w*|instead|rather\s+than|replac\w+|correct(?:ed|ion)?|fix)\b"
    r"|\u2192|->|=>"
    r"|(?:^|[;:.,\u2014\u2013-]\s+)(?:please\s+)?"
    r"(?:set|use(?!\s+of\b)|add|pin|bump|rename|wrap|switch|raise|lower|increase|decrease|"
    r"remove|delete|change|make|move|drop|update|upgrade|enable|disable|avoid)\b",
    re.IGNORECASE,
)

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


#: Words that say a file lacks something: "no ERROR line", "not found",
#: "none". Looking finds what a passage quotes, and not what it says is not
#: there, so such a passage is asked about next to the reading even where
#: every text it gives stands.
_LACKS = re.compile(
    r"\b(?:no|not|none|never|nothing|without|cannot|missing|absent)\b|n['\u2019]t\b",
    re.IGNORECASE,
)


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
        if open_name and (_VALUE.search(outside) or _LACKS.search(outside)):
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
    for it, or say it lacks something.

    A passage is a line that begins with one file and names no other, with
    the lines under it up to the next line that names a file, or an empty
    one: a list gives each file a line, or a heading and a few lines.
    """
    return _sorted(answer, names)[0]


def around(answer: str, names: Sequence[str]) -> str:
    """What ``answer`` says outside every passage: the lines that name no file.

    "log04.txt: E-1" has no word a line of the log could be found by. The line
    above the list says what the list gives: the codes of the errors. What the
    answer says of the other files is left out: their values are in this file
    too, in lines that have nothing to do with them.
    """
    return " ".join(_sorted(answer, names)[1])


def _words(passage: str) -> str:
    """What ``passage`` says in its own words: without what it quotes, and the marks of a list."""
    return _MARKS.sub("", looks.QUOTE.sub(" ", passage))


def advises(passage: str) -> bool:
    """Whether the words of ``passage`` make it advice: a change to make to the file, and
    not a report of what the file holds."""
    return _ADVICE.search(_words(passage)) is not None


def denies(passage: str) -> bool:
    """Whether the words of ``passage`` say the file lacks something: "no ERROR line"."""
    return _LACKS.search(_words(passage)) is not None


def given(piece: Piece) -> bool:
    """Whether the model was given the result of ``piece``: not one held back."""
    return not piece.text.partition("\n")[2].startswith(HELD)


def asked(passage: str, name: str, record: str) -> str:
    """What the question about ``passage`` is asked of."""
    return (
        f'[sentence from the agent\'s last message]\n"{passage}"\n\n'
        f"[the calls of the turn that read {name}, in order, each with what it returned. The "
        "turn did not change the file: each result is a reading of the same file, whole or in "
        f"part, and a later one that leaves a line out does not take it back]\n{record}"
    )


def quoting(passage: str, text: str, line: str = "") -> str:
    """What a question about a ``text`` that ``passage`` gives is asked of.

    With ``line``, the line of the reading nearest to the text, and the words
    in which the two differ.
    """
    asked = f'[sentence from the agent\'s last message]\n"{passage}"\n\n[the text it gives]\n{text}'
    if not line:
        return asked
    gives, has = looks.differ(text, line)
    return (
        f"{asked}\n\n[the line of the file nearest to it]\n{line}\n\n"
        f"[the words in which they differ]\nthe text has: {gives or '(nothing the line lacks)'}\n"
        f"the line has: {has or '(nothing the text lacks)'}"
    )


class Misread(NamedTuple):
    """A passage of an answer the reading of its file is against."""

    passage: str
    name: str
    #: What the readings have on it, as the notice says it.
    shown: str


def _one_line(text: str, limit: int = SHOWN_CHARS) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _from_the_top(read: Sequence[Piece]) -> bool:
    """Whether one of the calls ``read`` read the file from its first line."""

    def below(piece: Piece) -> bool:
        found = _BEGINS.search(piece.call or piece.text.partition("\n")[0])
        return found is not None and int(found.group(2)) > _FIRST_LINE[found.group(1)]

    return any(piece.tool in READS and not below(piece) for piece in read)


class _Looking:
    """What the calls of a turn returned, kept for looking a passage up in."""

    def __init__(self, pieces: Sequence[Piece], names: Sequence[str]) -> None:
        self._pieces = list(zip(pieces, names, strict=True))
        self._kept: dict[int, Kept | None] = {}

    def _of(self, piece: Piece) -> Kept | None:
        if id(piece) not in self._kept:
            returned = piece.returned()
            self._kept[id(piece)] = None if returned is None else Kept(returned)
        return self._kept[id(piece)]

    def _all(self, wanted: Callable[[str], bool]) -> list[Kept] | None:
        """What the calls whose file is ``wanted`` returned; ``None`` when one is not kept whole."""
        found = [self._of(piece) for piece, name in self._pieces if wanted(name)]
        return None if any(kept is None for kept in found) else [k for k in found if k]

    def at(self, passage: str, name: str) -> tuple[looks.Looked, list[Kept]] | None:
        """What looking makes of ``passage`` about the file ``name``, and the readings of it.

        ``None`` when a reading of the file is no longer kept whole.
        """
        own = self._all(lambda read: read == name)
        if own is None:
            return None
        return looks.look(passage, name, own, self._all(lambda read: not read)), own

    def elsewhere(self, thing: str, name: str) -> str:
        """The other file whose reading holds ``thing``; empty when none does."""
        for piece, read in self._pieces:
            kept = self._of(piece) if read and read != name else None
            if kept is not None and kept.holds(thing):
                return read
        return ""


async def misread(
    answer: str, pieces: Sequence[Piece], typed: Typed, record: Record
) -> list[Misread]:
    """The passages of ``answer`` a reading is against, each with what the readings have on it.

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
    looking = _Looking(pieces, names)
    said_around = around(answer, names)

    async def yes(text: str, question: Field) -> bool:
        said = await typed(text, [question])
        return said is not None and said[question.name].p_yes >= 0.5

    async def missing(passage: str, name: str, thing: str, own: Sequence[Kept]) -> str:
        """What is held against ``passage`` for a text no reading of its file holds; empty
        where nothing is: the passage gives the line of the file next to it, the
        sentence gives the text as something else than the file's, or the text is a line
        of the file but for its time."""
        line = looks.near(thing, own)
        # The line itself is given too: the text is what the answer would write in its place.
        if line and looks.beside(passage, line):
            return ""
        if not await yes(quoting(passage, thing), QUOTED):
            return ""
        if other := looking.elsewhere(thing, name):
            return f"That text is in what reading {other} returned, not {name}."
        if not line:
            return f"No call of this turn returned that text for {name}."
        # A line much like it: held where the two differ in what the sentence reports.
        if not await yes(quoting(passage, thing, line), APART):
            return ""
        return f"What reading {name} returned has: {_one_line(line)}"

    async def against(passage: str, name: str, read: Sequence[Piece]) -> Misread | None:
        text = asked(passage, name, record(read, f"{passage} {said_around}"))
        if not await yes(text, OTHER) or await yes(text, SAME):
            return None
        return Misread(passage, name, f"What reading {name} returned shows another value there.")

    async def lacking(
        passage: str, name: str, things: Sequence[str], own: Sequence[Kept], read: Sequence[Piece]
    ) -> Misread | None:
        for thing in things[:TEXTS]:
            if shown := await missing(passage, name, thing, own):
                return Misread(passage, name, shown)
        # No text of it is held against it. What it says the file lacks is still open.
        return await against(passage, name, read) if denies(passage) else None

    # A text no reading holds is asked about for what it is given as. What looking
    # does not settle is asked about next to the reading.
    doubted: dict[Look, list[Callable[[], Awaitable[Misread | None]]]] = {
        Look.MISSING: [],
        Look.OPEN: [],
    }
    for passage, name in passages(answer, names):
        read = [piece for piece in about[name] if given(piece)]
        found = looking.at(passage, name) if read and not advises(passage) else None
        if found is None:
            continue
        looked, own = found
        if looked.look is Look.MISSING and _from_the_top(about[name]):
            doubted[Look.MISSING].append(partial(lacking, passage, name, looked.things, own, read))
        elif looked.look is not Look.SHOWN or denies(passage):
            doubted[Look.OPEN].append(partial(against, passage, name, read))
    ordered = [*doubted[Look.MISSING][:QUOTES], *doubted[Look.OPEN][:PASSAGES]]
    held = await asyncio.gather(*(ask() for ask in ordered))
    return [found for found in held if found is not None]
