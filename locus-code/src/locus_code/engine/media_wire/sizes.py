# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What is asked for and what was made: the size of a picture or a video as each provider
spells it, the request, and the result.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from locus_code.engine.media_wire.base import MediaError, Progress


@dataclass(frozen=True)
class Shape:
    """The size that was asked for, as far as it was named."""

    width: int = 0
    height: int = 0
    #: An aspect ratio, ``16:9``.
    ratio: str = ""
    #: A resolution tier, ``720p`` or ``2K``.
    tier: str = ""

    @property
    def pixels(self) -> str:
        return f"{self.width}x{self.height}" if self.width and self.height else ""

    @property
    def aspect(self) -> str:
        """The ratio named, or the one the pixels have."""
        if self.ratio or not (self.width and self.height):
            return self.ratio
        return _nearest_ratio(self.width, self.height)


@dataclass
class Ask:
    """What to make."""

    text: str
    shape: Shape = field(default_factory=Shape)
    seconds: int = 0
    voice: str = ""
    #: The audio format wanted, from the file name: ``mp3``, ``wav``.
    format: str = ""
    #: Reference pictures, as bytes and media type.
    references: list[tuple[bytes, str]] = field(default_factory=list)
    progress: Progress | None = None
    #: The longest a video job is waited for, in seconds.
    wait: float = 900.0


@dataclass
class Made:
    """What a provider returned."""

    data: bytes
    #: The media type the provider named, with its parameters.
    mime: str = ""
    #: What the provider says it charged, in US dollars.
    cost: float | None = None
    voice: str = ""


_PIXELS = re.compile(r"^(\d{2,5})\s*[x\u00d7]\s*(\d{2,5})$")


_RATIO = re.compile(r"^(\d{1,2}):(\d{1,2})$")


_LINES = re.compile(r"^(\d{3,4})p$")


_TIER = re.compile(r"^([1248])k$")


_WORDS = {
    "square": "1:1",
    "landscape": "16:9",
    "wide": "16:9",
    "portrait": "9:16",
    "tall": "9:16",
}


_COMMON = ("1:1", "3:2", "2:3", "4:3", "3:4", "16:9", "9:16", "21:9", "9:21")


SIZE_HELP = "write it as 1024x1024, 16:9, 720p, 2K, square, landscape or portrait"


def _nearest_ratio(width: int, height: int) -> str:
    shared = math.gcd(width, height)
    exact = f"{width // shared}:{height // shared}"
    if exact in _COMMON:
        return exact
    wanted = width / height

    def distance(ratio: str) -> float:
        across, down = ratio.split(":")
        return abs(math.log(wanted / (int(across) / int(down))))

    return min(_COMMON, key=distance)


def shape(text: str) -> Shape:
    """The size ``text`` names. Raises when a part of it is not understood."""
    width = height = 0
    ratio = tier = ""
    for part in re.split(r"[\s,]+", str(text or "").strip().lower()):
        if not part:
            continue
        if found := _PIXELS.match(part):
            width, height = int(found[1]), int(found[2])
        elif (found := _RATIO.match(part)) and int(found[1]) and int(found[2]):
            ratio = f"{int(found[1])}:{int(found[2])}"
        elif found := _LINES.match(part):
            tier = part
        elif found := _TIER.match(part):
            tier = found[1] + "K"
        elif part in _WORDS:
            ratio = _WORDS[part]
        else:
            raise MediaError(f"the size {str(text).strip()!r} is not understood: {SIZE_HELP}")
    return Shape(width, height, ratio, tier)
