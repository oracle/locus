# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The lines of a text nearest to some words.

A line counts for the words it holds, and a word counts for more the fewer
lines of the text hold it: in a log of five hundred lines the one that says
ERROR is found by words that speak of an error, whatever they say the error
was. The check of an answer reads a long result this way, next to the words
of the answer. The note that stands for a result the model is not sent whole
is written this way too, next to the words of the request.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Set

#: The most that is taken of one line.
LINE_CHARS = 240

_WORD = re.compile(r"[A-Za-z0-9_]{2,}")
#: Words that say nothing of what a text is about.
# fmt: off
_PLAIN = frozenset({
    "all", "also", "and", "any", "are", "as", "at", "be", "been", "but", "by", "can", "each",
    "for", "from", "has", "have", "here", "if", "in", "into", "is", "it", "its", "no", "not",
    "of", "on", "or", "out", "than", "that", "the", "then", "there", "this", "to", "was",
    "were", "what", "when", "which", "will", "with", "you",
})
# fmt: on


def _base(word: str) -> str:
    """``word`` in lower case, and a plural as its singular."""
    word = word.lower()
    plural = len(word) > 3 and word.endswith("s") and not word.endswith("ss")
    return word[:-1] if plural else word


def words(text: str) -> frozenset[str]:
    """The words of ``text`` that may name what it is about, in lower case.

    A plural counts as its singular: an answer that says "no errors" is read
    next to the line that says ERROR.
    """
    return frozenset(_base(word) for word in _WORD.findall(text) if word.lower() not in _PLAIN)


def around(line: str, found: Set[str]) -> str:
    """``line``, or the part of a long one around the first of its words in ``found``."""
    if len(line) <= LINE_CHARS:
        return line
    first = min((m.start() for m in _WORD.finditer(line) if _base(m.group()) in found), default=0)
    start = max(0, min(first - LINE_CHARS // 4, len(line) - LINE_CHARS))
    cut = line[start : start + LINE_CHARS]
    return ("…" if start else "") + cut + ("…" if start + LINE_CHARS < len(line) else "")


def pick(text: str, said: Set[str], room: int, *, least: float = 1.0) -> list[str]:
    """The lines of ``text`` nearest to the words ``said``, in the order of the text.

    They take ``room`` characters at most. A line scores the sum, over the
    words of ``said`` it holds, of one over the number of lines that hold the
    word. Under ``least`` a line is left out: at one, a line needs a word no
    other line holds, or several that few do.
    """
    lines = text.split("\n")
    holds = [said & words(line) for line in lines]
    often = Counter(word for found in holds for word in found)
    scored = sorted(
        ((sum(1 / often[word] for word in found), n) for n, found in enumerate(holds) if found),
        key=lambda entry: (-entry[0], entry[1]),
    )
    picked: dict[int, str] = {}
    for score, n in scored:
        if score < least:
            break
        line = around(lines[n], holds[n])
        if len(line) + 1 > room:
            continue
        picked[n] = line
        room -= len(line) + 1
    return [picked[n] for n in sorted(picked)]
