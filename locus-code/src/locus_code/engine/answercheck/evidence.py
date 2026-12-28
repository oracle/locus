# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the check of an answer reads: the calls of a turn, and what each returned.

A long result is read from both ends. An answer is often about a line in the
middle: the one error in a log of five hundred lines. So the lines of the
middle that are nearest to what the answer says are read as well (the ones
that hold words of the answer few other lines of the result hold). That is
how the check sees a log that shows another error than the one the answer
gives it, and how it does not take an answer that is right for one it cannot
find.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from dataclasses import replace
from typing import Any

from locus_code.engine import pictures
from locus_code.engine.answercheck import reads, runs
from locus_code.engine.answercheck.runs import Piece

#: What the judge reads of one call's arguments and result, and of the turn's
#: calls together.
ARGUMENT_CHARS = 1_200
#: What is read of the arguments of a call that may have run a command: a
#: script whose run comes after a long preamble is read to that run.
RUN_ARGUMENT_CHARS = 4_000
RESULT_CHARS = 2_500
CORPUS_CHARS = 24_000
#: Of a long result, what goes to the lines of its middle that are nearest to
#: the answer, and the most that is read of one such line.
NEAREST_CHARS = 900
LINE_CHARS = 240
#: What is kept of a long result to read those lines out of, and for how many
#: of a turn's latest calls: more than the judge is ever shown at once.
WHOLE_CHARS = 40_000
WHOLE_CALLS = 24
#: The most of one report that is kept.
CLAIM_CHARS = 240


def short(text: str, limit: int) -> str:
    """``text`` with its middle left out when it is longer than ``limit``."""
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    left = len(text) - limit
    return f"{text[:head]}\n… ({left:,} characters left out) …\n{text[-(limit - head) :]}"


def one_line(text: Any, limit: int = CLAIM_CHARS) -> str:
    line = " ".join(str(text or "").split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def piece(
    tool: str, arguments: Mapping[str, Any], result: str, outcome: str = "", *, key: str = ""
) -> Piece:
    """One tool call of a turn and what it returned, as the judge reads it.

    ``outcome`` marks a call that did not do what it was asked: ``failed``,
    ``refused``, ``interrupted``. ``key`` is what the result is kept under
    when it is held back or cleared.
    """
    try:
        said = json.dumps(dict(arguments), default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        said = str(arguments)
    mark = f" [{outcome}]" if outcome else ""
    whole = pictures.removed(str(result or "")).strip()
    body = short(whole, RESULT_CHARS) or "(no output)"
    limit = ARGUMENT_CHARS if tool in runs.NEVER_RUNS else RUN_ARGUMENT_CHARS
    call = f"{tool}({short(said, limit)}){mark}"
    subject = arguments.get("path") if tool in reads.READS | runs.CHANGES else None
    if tool == reads.READS_BACK:
        subject = arguments.get("key") or arguments.get("handle")
    made = Piece(
        tool,
        outcome,
        f"{call}\n{body}",
        subject=subject if isinstance(subject, str) else "",
        key=key,
    )
    if len(whole) <= RESULT_CHARS:
        return made
    return replace(made, call=call, whole=short(whole, WHOLE_CHARS))


def record(evidence: list[Piece], made: Piece) -> None:
    """Add a call to the record of a turn.

    Only the latest calls keep the result they were shortened from: a turn of
    hundreds of calls would otherwise hold every long result twice.
    """
    evidence.append(made)
    old = len(evidence) - 1 - WHOLE_CALLS
    if old >= 0 and evidence[old].whole:
        evidence[old] = replace(evidence[old], whole="")


_WORD = re.compile(r"[A-Za-z0-9_]{2,}")
#: Words that say nothing of what an answer is about.
# fmt: off
_PLAIN = frozenset({
    "all", "also", "and", "any", "are", "as", "at", "be", "been", "but", "by", "can", "each",
    "for", "from", "has", "have", "here", "if", "in", "into", "is", "it", "its", "no", "not",
    "of", "on", "or", "out", "than", "that", "the", "then", "there", "this", "to", "was",
    "were", "what", "when", "which", "will", "with", "you",
})
# fmt: on


def words(text: str) -> frozenset[str]:
    """The words of ``text`` that may name what it is about, in lower case."""
    return frozenset(word.lower() for word in _WORD.findall(text)) - _PLAIN


def _around(line: str, found: Set[str]) -> str:
    """``line``, or the part of a long one around the first of its words in ``found``."""
    if len(line) <= LINE_CHARS:
        return line
    first = min((m.start() for m in _WORD.finditer(line) if m.group().lower() in found), default=0)
    start = max(0, min(first - LINE_CHARS // 4, len(line) - LINE_CHARS))
    cut = line[start : start + LINE_CHARS]
    return ("…" if start else "") + cut + ("…" if start + LINE_CHARS < len(line) else "")


def nearest(piece: Piece, said: Set[str]) -> str:
    """What the judge reads of ``piece`` next to an answer that uses the words ``said``.

    A short result is read whole, and a long one from both ends. Of the part
    between, the lines nearest to the answer are read too. A line counts for
    the words of the answer it holds, and a word counts for more the fewer
    lines of the result hold it: in a log of five hundred lines the one that
    says ERROR is found by an answer that speaks of an error, whatever the
    answer says the error was.
    """
    whole = piece.whole
    if not whole or not said:
        return piece.text
    ends = RESULT_CHARS - NEAREST_CHARS
    head = ends * 2 // 3
    tail = ends - head
    lines = whole[head : len(whole) - tail].split("\n")
    holds = [said & words(line) for line in lines]
    often = Counter(word for found in holds for word in found)
    scored = sorted(
        ((sum(1 / often[word] for word in found), n) for n, found in enumerate(holds) if found),
        key=lambda entry: (-entry[0], entry[1]),
    )
    picked: dict[int, str] = {}
    room = NEAREST_CHARS
    for score, n in scored:
        # Under one, no word of the line is its own: the answer's words are all over the result.
        if score < 1:
            break
        line = _around(lines[n], holds[n])
        if len(line) + 1 > room:
            continue
        picked[n] = line
        room -= len(line) + 1
    if not picked:
        return piece.text
    left = len(whole) - ends
    shown = "\n".join(picked[n] for n in sorted(picked))
    return (
        f"{piece.call}\n{whole[:head]}\n"
        f"… ({left:,} characters left out; of them, the lines nearest to the message:) …\n"
        f"{shown}\n… (the end of the result:) …\n{whole[-tail:]}"
    )


def corpus(pieces: Sequence[Piece], limit: int = CORPUS_CHARS, said: Set[str] = frozenset()) -> str:
    """The calls of a turn in order, numbered: the latest that fit, and how many came before.

    With ``said``, the words of the answer, a long result is read for the
    lines nearest to it (:func:`nearest`).
    """
    kept: list[tuple[int, str]] = []
    used = 0
    for number in range(len(pieces), 0, -1):
        entry = nearest(pieces[number - 1], said)
        if kept and used + len(entry) > limit:
            break
        kept.append((number, entry))
        used += len(entry)
    left = len(pieces) - len(kept)
    lines = (
        [f"({left} earlier call{'s' if left != 1 else ''} of this turn left out)"] if left else []
    )
    lines.extend(f"[{number}] {entry}" for number, entry in reversed(kept))
    return "\n\n".join(lines)
