# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Locus mark, for what the launcher prints before the interface starts.

The same six rows as the banner of the terminal client
(``client/src/render/mark.ts``): generated from the mark's drawing, and data.
A test holds the two copies together.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

#: One row of braille cells, and the colour class of each cell: ``o`` is the
#: outline, in the terminal's own foreground; ``r`` is Oracle red.
ROWS: tuple[tuple[str, str], ...] = (
    ("    ⣠⠞⠳⣄    ", "    oooo    "),
    ("  ⣠⠞⡖⠲⠤⣀⠳⣄  ", "  oorrrroo  "),
    ("⣠⠞⠁⡜⢰⡶⢶⡆⢉⡇⠳⣄", "ooorrrrrrroo"),
    ("⠙⢦⢸⣁⠸⠷⠾⠇⡜⢀⡴⠋", "oorrrrrrrooo"),
    ("  ⠙⢦⠉⠒⠦⠼⡴⠋  ", "  oorrrroo  "),
    ("    ⠙⢦⡴⠋    ", "    oooo    "),
)
WIDTH = 12
#: The terminal is this wide before the mark is drawn beside a text.
MIN_COLUMNS = 60

RED = "\x1b[38;2;199;70;52m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
RESET = "\x1b[0m"


def supported(env: Mapping[str, str] | None = None) -> bool:
    """Whether the terminal can draw the mark: a UTF-8 locale, and not a dumb terminal."""
    env = os.environ if env is None else env
    if env.get("TERM") == "dumb":
        return False
    locale = env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG") or ""
    return "utf-8" in locale.lower() or "utf8" in locale.lower()


def coloured(env: Mapping[str, str] | None = None) -> bool:
    """Whether colour is wanted: ``NO_COLOR`` unset and not a dumb terminal."""
    env = os.environ if env is None else env
    return not env.get("NO_COLOR") and env.get("TERM") != "dumb"


def lines(*, colour: bool) -> list[str]:
    """The mark as text rows, each :data:`WIDTH` cells wide."""
    if not colour:
        return [text for text, _ in ROWS]
    drawn: list[str] = []
    for text, classes in ROWS:
        row, red = "", False
        for cell, kind in zip(text, classes, strict=True):
            if (kind == "r") != red:
                red = kind == "r"
                row += RED if red else RESET
            row += cell
        drawn.append(row + (RESET if red else ""))
    return drawn


__all__ = ["MIN_COLUMNS", "ROWS", "WIDTH", "coloured", "lines", "supported"]
