# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An answer a model gives twice in one reply.

Some models now and then write their answer, then think that the question is
already answered, and then write the answer once more in other words: all in
one reply, with no tool call in it. On the screen that is the same answer
twice with a thought between.

The second copy is left out, and only where three things hold together: the
thought between the two says the answer was already given, the second text is
no longer than a second copy would be, and its words are largely the words of
the first. Text that comes after such a thought is held back until the reply
ends, so that it can be compared; anything else is shown as it arrives.
"""

from __future__ import annotations

import difflib
import re

#: A thought that looks back at an answer already written.
_ALREADY = re.compile(
    r"\balready\s+(?:been\s+)?(?:answered|responded|replied|done|provided|given|gave|"
    r"addressed|said|explained|summari[sz]ed|covered|delivered)\b"
    r"|\b(?:we|i)\s+(?:have\s+|already\s+|have\s+already\s+)?(?:responded|answered|replied)\b"
    r"|\bno\s+(?:further|more|other)\s+(?:action|actions|response|answer|steps?|work)\b"
    r"|\bnothing\s+(?:more|else|further)\b",
    re.IGNORECASE,
)
#: A second copy is about as long as the first: at most this many times its
#: length, and this many characters more.
LONGER = 1.5
SLACK = 40
#: How much of the two texts, word for word and in order, has to be the same.
ALIKE = 0.45
_WORD = re.compile(r"[a-z0-9_]+")


def announced(thought: str) -> bool:
    """Whether a thought written after an answer says the answer was already given."""
    return bool(_ALREADY.search(thought))


def may_repeat(second: str, first: str) -> bool:
    """Whether ``second`` is still short enough to be a second copy of ``first``."""
    return bool(first.strip()) and len(second.strip()) <= len(first.strip()) * LONGER + SLACK


def restates(second: str, first: str) -> bool:
    """Whether ``second`` says again what ``first`` said."""
    if not second.strip() or not may_repeat(second, first):
        return False
    before, after = _WORD.findall(first.lower()), _WORD.findall(second.lower())
    if not before or not after:
        return False
    return difflib.SequenceMatcher(None, before, after, autojunk=False).ratio() >= ALIKE
