# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Intervals as a person writes them: ``5m``, ``2h30m``."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


_UNITS = {
    **dict.fromkeys(("s", "sec", "secs", "second", "seconds"), 1),
    **dict.fromkeys(("m", "min", "mins", "minute", "minutes"), 60),
    **dict.fromkeys(("h", "hr", "hrs", "hour", "hours"), 3_600),
    **dict.fromkeys(("d", "day", "days"), 86_400),
}


_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)")


def parse_interval(text: str) -> float | None:
    """Seconds for ``30s``, ``5m``, ``1h30m`` or ``2 hours``; ``None`` for anything else."""
    compact = text.strip().lower()
    total = 0.0
    end = 0
    for match in _PART.finditer(compact):
        unit = _UNITS.get(match.group(2))
        if unit is None or compact[end : match.start()].strip():
            return None
        total += float(match.group(1)) * unit
        end = match.end()
    if end == 0 or compact[end:].strip():
        return None
    return total


def split_interval(text: str) -> tuple[float | None, str]:
    """``(seconds, prompt)`` for ``5m check the build`` or ``every 2 hours run the tests``.

    ``seconds`` is ``None`` when the text does not start with an interval, and
    the prompt is then the whole text.
    """
    words = text.split()
    start = 1 if len(words) > 1 and words[0].lower() == "every" else 0
    for width in (2, 1):
        if len(words) < start + width:
            continue
        seconds = parse_interval(" ".join(words[start : start + width]))
        if seconds is not None:
            rest = text.split(None, start + width)
            return seconds, rest[start + width] if len(rest) > start + width else ""
    return None, text.strip()


def spell(seconds: float) -> str:
    """A length of time as a person writes it: ``45s``, ``5m``, ``1h 30m``."""
    left = max(0, round(seconds))
    if left < 60:
        return f"{left}s"
    parts = []
    for size, unit in ((86_400, "d"), (3_600, "h"), (60, "m"), (1, "s")):
        count, left = divmod(left, size)
        if count:
            parts.append(f"{count}{unit}")
    return " ".join(parts[:2])
