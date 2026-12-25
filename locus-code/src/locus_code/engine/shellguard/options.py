# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How an option may be spelled, so that a check knows it under every spelling.

A program takes ``--output`` in full, cut short to any prefix none of its
other options shares, and with its value after ``=`` or in the next word. It
takes ``-o`` on its own or anywhere in a cluster of short options (``-uo``).
A check that knows one of these spellings is passed by the others.

The checks of the read-only and the harmless list read options through this
module, in one of two ways:

- :func:`uses` looks for the few options that make a reading program write or
  start something, where the program has too many options to list.
- :func:`only` and :func:`taken` accept the options known to be safe and
  nothing else, where they can be listed.

Every word is read, the ones after a ``--`` too: a ``--`` that is the value
of the option before it ends nothing.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass


def is_option(word: str) -> bool:
    """Whether ``word`` is written as an option: a dash and something after it."""
    return len(word) > 1 and word.startswith("-") and word != "--"


def name_of(option: str) -> str:
    """A long option without its value: ``--output=x`` is ``--output``."""
    return option.split("=", 1)[0]


def may_be(word: str, *, long: Collection[str] = (), short: str = "") -> bool:
    """Whether ``word`` is, or may be taken for, one of the options named.

    ``long`` are full names (``--output``). A word counts as one of them when
    either begins with the other: the name cut short, at any length, and a
    longer name that begins with it. Which prefixes a program takes depends
    on its other options, so no length is assumed to be safe.

    ``short`` are single letters. A word counts when one of them stands
    anywhere after a single dash, since ``-uo`` holds ``-o``. A letter that
    is in fact the value of the option before it counts too.
    """
    if not is_option(word):
        return False
    if word.startswith("--"):
        name = name_of(word)
        return any(full.startswith(name) or name.startswith(full) for full in long)
    return any(letter in word[1:] for letter in short)


def uses(arguments: Sequence[str], *, long: Collection[str] = (), short: str = "") -> bool:
    """Whether any argument is, or may be taken for, one of the options named."""
    return any(may_be(argument, long=long, short=short) for argument in arguments)


@dataclass(frozen=True)
class Taken:
    """How a command's arguments divide, when every option among them is known."""

    #: Each option as it was written, without a value that stood in the next word.
    options: tuple[str, ...]
    #: The words that are neither an option nor the value of one.
    operands: tuple[str, ...]


def taken(
    arguments: Sequence[str],
    *,
    flags: Collection[str] = (),
    valued: Collection[str] = (),
    also: re.Pattern[str] | None = None,
) -> Taken | None:
    """Divide ``arguments`` into options and operands, or ``None`` if an option is not known.

    ``flags`` take no value and are matched exactly. ``valued`` take one:
    written ``--name=value``, or as the next word, which is then the value
    whatever it looks like. ``also`` matches further spellings of a flag,
    such as a short option with its number attached (``-n5``).

    Nothing is matched by prefix or inside a cluster: a spelling that is not
    listed is not known, and the caller asks.
    """
    options: list[str] = []
    operands: list[str] = []
    is_value = False
    for argument in arguments:
        if is_value:
            is_value = False
            continue
        if not is_option(argument):
            operands.append(argument)
            continue
        assigned = argument.startswith("--") and "=" in argument and name_of(argument) in valued
        spelled = also is not None and also.fullmatch(argument) is not None
        if not (argument in flags or argument in valued or assigned or spelled):
            return None
        options.append(argument)
        is_value = argument in valued
    return Taken(tuple(options), tuple(operands))


def only(
    arguments: Sequence[str],
    *,
    flags: Collection[str] = (),
    valued: Collection[str] = (),
    also: re.Pattern[str] | None = None,
) -> bool:
    """Whether every option among ``arguments`` is one of those listed (see :func:`taken`)."""
    return taken(arguments, flags=flags, valued=valued, also=also) is not None
