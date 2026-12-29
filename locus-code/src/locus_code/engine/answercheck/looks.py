# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Whether the reading of a file holds what an answer gives it: looked up, not asked.

A passage of an answer gives a file something: a line it quotes, a code, a
number. Whether what a call returned holds that text is no matter of reading.
The engine kept what each call returned, so it looks.

That settles most of an answer without a question:

* A passage whose every quote and value stands in a reading of its file is
  shown. It is not asked about: a small model asked about twelve right
  passages now and then doubts one, and an answer about twelve files would
  have its last ones left out.
* A passage that gives text no call of the turn returned for its file is the
  one to ask about, and little is left to ask: what the sentence gives the
  text as, and, where the reading holds a line much like it, whether the two
  differ in what the sentence reports.
* A text much like a line of the file, in a passage that gives that line
  too, is what the answer would write in its place. Nothing is asked.

What stands is the text itself, whatever its spacing and case, or its words
in their order within a few lines: an answer shortens what it quotes, to a
signature without its types or a line without its number.

It is said of little. Text of one short word, or a small number, may be the
agent's own (a count, a name), so it settles nothing either way. And nothing
is said of a file when a call of the turn is no longer kept whole: the text
may stand in the part that was let go.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Sequence
from dataclasses import dataclass

#: What an answer quotes: text in backticks, or in quotation marks.
QUOTE = re.compile(r"(`+)(.+?)\1|\"([^\"]+)\"|“([^”]+)”")
#: A value given bare: letters and digits that hold a digit, with what joins them.
_BARE = re.compile(r"[A-Za-z0-9_][\w.:=/+-]*")
_TOKEN = re.compile(r"[A-Za-z0-9_]+")
#: Where a quote leaves something out.
_GAP = re.compile(r"…|\.{3,}")
#: The number a reading gives a line, which a quote may carry or get wrong: it
#: is the tool's, and not in the file.
_NUMBERED = re.compile(r"^\s*\d+\s+(?=\S)")
#: A tab or the end of a line, written out as an answer now and then writes it.
_ESCAPED = re.compile(r"\\[tnr]")
#: What a line of a list begins with before it says anything.
_MARKS = re.compile(r"^[\s>*•\-\d.)|#_]+")
#: Lines of a result the words of one quote may be spread over.
WINDOW = 4
#: What a fenced block begins with: the name of its language.
_FENCE = re.compile(r"^\s*[A-Za-z+#-]+\s+(?=\S)")
#: A word of this many characters is no accident where it stands: a code, a name.
TELLING = 4
#: The least of a quote's words a line holds to be shown as the nearest to it.
NEAR_SHARE = 0.5


def tokens(text: str) -> list[str]:
    """The words and numbers of ``text``, in lower case."""
    return [found.lower() for found in _TOKEN.findall(text)]


def telling(thing: str) -> bool:
    """Whether ``thing`` is text an answer copies and does not work out: it has a long word."""
    return any(len(token) >= TELLING for token in tokens(thing))


def _in_order(wanted: Sequence[str], words: Sequence[str]) -> bool:
    """Whether ``words`` holds every word of ``wanted``, in that order."""
    rest = iter(words)
    return all(word in rest for word in wanted)


class Kept:
    """What one call returned, read for the text it holds."""

    def __init__(self, text: str) -> None:
        self.lines = text.splitlines()
        self._flat = " ".join(text.lower().split())
        # The same without the numbers a reading gives its lines: a quote of
        # several lines has none between them.
        self._plain = " ".join(
            " ".join(_NUMBERED.sub("", line).lower().split()) for line in self.lines
        )
        self._words = [tokens(line) for line in self.lines]
        self._all = frozenset(word for words in self._words for word in words)

    def holds(self, thing: str) -> bool:
        """Whether ``thing`` stands here: word for word, or its words in order within a few
        lines.

        A quote that begins with the number of a line stands when the line
        does, and so does one that writes a tab out as ``\\t``.
        """
        said = {thing, _ESCAPED.sub(" ", thing)}
        said |= {_NUMBERED.sub("", text) for text in said}
        return any(self._holds(text) for text in said)

    def _holds(self, thing: str) -> bool:
        parts = [" ".join(part.lower().split()) for part in _GAP.split(thing)]
        if all(part in self._flat for part in parts) or all(part in self._plain for part in parts):
            return True
        wanted = tokens(thing)
        if not self._all.issuperset(wanted):
            return False
        return any(
            _in_order(
                wanted, [word for words in self._words[start : start + WINDOW] for word in words]
            )
            for start in range(len(self._words))
        )

    def nearest(self, thing: str) -> tuple[float, str]:
        """The line that holds most of the words of ``thing``, and the share of them it holds."""
        wanted = frozenset(tokens(thing))
        if not wanted or not self._words:
            return 0.0, ""
        share, at = max(
            (len(wanted.intersection(words)), -n) for n, words in enumerate(self._words)
        )
        return share / len(wanted), " ".join(self.lines[-at].split())


def gives(passage: str, name: str) -> tuple[list[str], list[str]]:
    """The texts ``passage`` quotes for the file ``name``, and the values it gives bare.

    What names the file is neither, nor is the number a line of a list begins
    with.
    """
    said = re.sub(rf"[\w./\\-]*{re.escape(name)}", " ", passage, flags=re.IGNORECASE)
    quotes = [
        _FENCE.sub("", found.group(2)) if len(found.group(1) or "") >= 3 else quoted
        for found in QUOTE.finditer(said)
        for quoted in [next(part for part in found.groups()[1:] if part)]
    ]
    bare = _MARKS.sub("", QUOTE.sub(" ", said))
    values = [
        found.group().rstrip(".:=/+-")
        for found in _BARE.finditer(bare)
        if any(letter.isdigit() for letter in found.group())
    ]
    return [quote for quote in quotes if tokens(quote)], values


class Look(enum.Enum):
    """What looking made of a passage."""

    #: Every text it gives stands in a reading of its file.
    SHOWN = "shown"
    #: It gives a text, quoted or bare, that no call of the turn returned for its file.
    MISSING = "missing"
    #: Looking settles nothing: it is left to a reading.
    OPEN = "open"


@dataclass(frozen=True)
class Looked:
    """What looking made of a passage, and the texts it found missing."""

    look: Look
    things: tuple[str, ...] = ()


def look(passage: str, name: str, own: Sequence[Kept], rest: Sequence[Kept] | None) -> Looked:
    """What ``passage`` gives the file ``name``, looked up in what the turn's calls returned.

    ``own`` is what the calls that read the file returned. ``rest`` is what
    the turn's other calls returned, apart from the readings of other files:
    a search or a command may have shown a line of this file. It is ``None``
    when one of them is no longer kept whole, and then nothing is found
    missing.
    """
    quotes, values = gives(passage, name)
    things = [*quotes, *values]
    missing = [thing for thing in things if not any(kept.holds(thing) for kept in own)]
    if not missing:
        return Looked(Look.SHOWN if any(telling(thing) for thing in things) else Look.OPEN)
    if rest is None:
        return Looked(Look.OPEN)
    nowhere = tuple(
        thing for thing in missing if telling(thing) and not any(kept.holds(thing) for kept in rest)
    )
    return Looked(Look.MISSING, nowhere) if nowhere else Looked(Look.OPEN)


def differ(thing: str, line: str) -> tuple[str, str]:
    """The words of ``thing`` that ``line`` lacks, and the words of ``line`` that ``thing``
    lacks.

    The number a reading gives a line is not a word of the file, in the line
    or at the head of a text that carries it. A tab an answer writes out is no
    word at all.
    """
    said, held = _ESCAPED.sub(" ", thing).split(), _NUMBERED.sub("", line).split()
    if len(said) > 1 and said[0].isdigit() and said[0] not in held:
        said = said[1:]
    return (
        " ".join(word for word in said if word not in held),
        " ".join(word for word in held if word not in said),
    )


def beside(passage: str, line: str) -> bool:
    """Whether ``passage`` gives ``line`` of the file itself.

    A text much like a line, given next to that line, is what the answer
    would write in its place ("`RETRIES = 0` is risky, `RETRIES = 3`"), or
    the line with something added. It is not a wrong copy of the line.
    """
    return Kept(passage).holds(line)


def near(thing: str, own: Sequence[Kept]) -> str:
    """The line of ``own`` most like ``thing``; empty when none holds half its words."""
    share, line = max((kept.nearest(thing) for kept in own), default=(0.0, ""))
    return line if share >= NEAR_SHARE else ""
