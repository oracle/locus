# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A word of a command line as the scan builds it, and where a bracket that was opened closes."""

from __future__ import annotations

from locus_code.engine.shellguard.reading import _ASSIGNMENT


class _Word:
    __slots__ = ("braces", "expands", "globs", "parts", "quoted_at", "size")

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        #: Length of the word when its first quoted or escaped part began.
        self.quoted_at: int | None = None
        self.expands = False
        self.globs = False
        self.braces = False

    def add(self, text: str, *, quoted: bool = False) -> None:
        if quoted and self.quoted_at is None:
            self.quoted_at = self.size
        if text:
            self.parts.append(text)
            self.size += len(text)

    @property
    def text(self) -> str:
        return "".join(self.parts)

    @property
    def bare(self) -> bool:
        """No quote, escape or expansion anywhere in it."""
        return self.quoted_at is None and not self.expands


def _assigns(word: _Word) -> bool:
    """Whether ``word`` is ``NAME=value`` with the name written plainly."""
    found = _ASSIGNMENT.match(word.text)
    if found is None:
        return False
    return word.quoted_at is None or word.quoted_at >= found.end()


def _closing_paren(text: str, start: int) -> int:
    """Index just past the ``)`` closing a group opened before ``start``; -1 if none."""
    depth = 1
    quote = ""
    j, n = start, len(text)
    while j < n:
        c = text[j]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            j += 1
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def _closing_brace(text: str, start: int) -> int:
    """Index of the ``}`` closing a ``${`` opened before ``start``; -1 if none."""
    depth = 1
    j, n = start, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1
