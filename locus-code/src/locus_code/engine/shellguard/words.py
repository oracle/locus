# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A word of a command line as the scan builds it, and where a bracket that was opened closes."""

from __future__ import annotations

from locus_code.engine.shellguard.reading import _ASSIGNMENT, Unsettled


class _Word:
    __slots__ = (
        "braces", "expands", "globs", "parts", "quoted_at", "size", "unquoted", "variables",
    )  # fmt: skip

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        #: Length of the word when its first quoted or escaped part began.
        self.quoted_at: int | None = None
        self.expands = False
        self.globs = False
        self.braces = False
        #: The runs of ordinary characters outside quotes, in order.
        self.unquoted: list[str] = []
        #: The variables the word reads, by name.
        self.variables: list[str] = []

    def add(self, text: str, *, quoted: bool = False) -> None:
        if quoted and self.quoted_at is None:
            self.quoted_at = self.size
        if text:
            self.parts.append(text)
            self.size += len(text)

    def add_plain(self, run: str) -> None:
        """Add a run of ordinary characters that stand outside quotes."""
        self.unquoted.append(run)
        self.add(run)

    def add_variable(self, name: str, text: str) -> None:
        """Add the text of an expansion that reads the variable ``name``."""
        self.variables.append(name)
        self.add(text)

    @property
    def text(self) -> str:
        return "".join(self.parts)

    @property
    def bare(self) -> bool:
        """No quote, escape or expansion anywhere in it."""
        return self.quoted_at is None and not self.expands

    @property
    def brace_group(self) -> bool:
        """Whether the shell writes the word out as several: ``{a,b}``, ``{1..3}``.

        A brace group is expanded when it holds a comma or two dots outside
        quotes. ``HEAD@{1}`` and ``stash@{0}`` hold neither and stay as they
        are. Anything between the first ``{`` and the last ``}`` counts, so
        a word is marked rather too often than too seldom.
        """
        text = "".join(self.unquoted)
        opens, closes = text.find("{"), text.rfind("}")
        if opens < 0 or closes < opens:
            return False
        inside = text[opens + 1 : closes]
        return "," in inside or ".." in inside

    @property
    def argument(self) -> str:
        """The word as a program's argument, marked when the shell rewrites it first.

        A variable's value is not on the line, in quotes or out of them. A
        pattern becomes the names of the files it matches, and a brace group
        becomes one word for each of its parts.
        """
        if self.expands or self.globs or self.brace_group:
            return Unsettled(self.text, self.variables)
        return self.text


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
