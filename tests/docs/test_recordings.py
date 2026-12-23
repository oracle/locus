# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""A terminal recording plays once, and its page says how long it runs.

A recording is an animated AVIF inside ``<figure class="locus-term">``. It
plays once and stands still on its last frame, and ``term-picture.js`` then
offers to play it again. A browser does not say when an animated image has
ended, so the figure states the length in ``data-seconds`` and the script
counts it down.

Both facts are read from the file here. The edit list of the recording's
track says whether it repeats, and the movie header says how long it runs. A
recording taken again with another length, or encoded to repeat, fails.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
IMAGES = DOCS / "code" / "img"
RECORDINGS = sorted(IMAGES.glob("*-animated.avif"))

#: The boxes that hold the two boxes read here.
CONTAINERS = frozenset({"moov", "trak", "edts"})
#: A box starts with its size and its name, four bytes each.
BOX_HEADER = 8
#: The header of a box whose size did not fit in four bytes.
WIDE_BOX_HEADER = 16
#: The first bit of an edit list's flags: the edit repeats.
REPEATS = 1
#: A page states the length to a tenth of a second.
ROUNDING = 0.05

FIGURE = re.compile(
    r'<figure class="locus-term"(?P<attributes>[^>]*)>(?P<body>.*?)</figure>', re.DOTALL
)
ANIMATED = re.compile(r'srcset="[^"]*?(?P<name>[\w-]+-animated\.avif)"')
SECONDS = re.compile(r'data-seconds="(?P<seconds>[\d.]+)"')


class Stated(NamedTuple):
    """A figure that states how long its recording runs."""

    page: str
    recording: str
    seconds: float


def _boxes(data: bytes, start: int = 0, end: int | None = None) -> Iterator[tuple[str, bytes]]:
    """Each box by name with what it holds, the boxes inside ``CONTAINERS`` included."""
    end = len(data) if end is None else end
    while start + BOX_HEADER <= end:
        size, name = struct.unpack(">I4s", data[start : start + BOX_HEADER])
        header = BOX_HEADER
        if size == 1:
            (size,) = struct.unpack(">Q", data[start + BOX_HEADER : start + WIDE_BOX_HEADER])
            header = WIDE_BOX_HEADER
        elif size == 0:
            size = end - start
        if size < header:
            return
        kind = name.decode("latin-1")
        yield kind, data[start + header : start + size]
        if kind in CONTAINERS:
            yield from _boxes(data, start + header, start + size)
        start += size


def _box(recording: Path, kind: str) -> bytes:
    for name, body in _boxes(recording.read_bytes()):
        if name == kind:
            return body
    raise AssertionError(f"{recording.name} has no {kind} box")


def _seconds(recording: Path) -> float:
    """How long the recording runs, from its movie header."""
    header = _box(recording, "mvhd")
    wide_times = header[0] == 1
    timescale, duration = struct.unpack_from(
        ">IQ" if wide_times else ">II", header, 20 if wide_times else 12
    )
    return duration / timescale


def _repeats(recording: Path) -> bool:
    """Whether the recording starts again when it has ended, from its edit list."""
    flags = int.from_bytes(_box(recording, "elst")[1:4], "big")
    return bool(flags & REPEATS)


def _stated() -> list[Stated]:
    found = []
    for page in sorted(DOCS.rglob("*.md")):
        for figure in FIGURE.finditer(page.read_text(encoding="utf-8")):
            animated = ANIMATED.search(figure["body"])
            seconds = SECONDS.search(figure["attributes"])
            if animated and seconds:
                found.append(
                    Stated(
                        page.relative_to(DOCS).as_posix(),
                        animated["name"],
                        float(seconds["seconds"]),
                    )
                )
    return found


STATED = _stated()


def test_there_are_recordings_and_pages_that_state_their_length() -> None:
    assert RECORDINGS, "no recording under docs/code/img"
    assert STATED, "no figure states data-seconds"


@pytest.mark.parametrize("recording", RECORDINGS, ids=lambda path: path.name)
def test_a_recording_plays_once(recording: Path) -> None:
    assert not _repeats(recording), (
        f"{recording.name} starts again by itself: encode it to play once (ffmpeg -loop 1)"
    )


@pytest.mark.parametrize("stated", STATED, ids=lambda s: f"{s.page}:{s.recording}")
def test_the_seconds_on_a_page_are_the_length_of_its_recording(stated: Stated) -> None:
    length = _seconds(IMAGES / stated.recording)
    assert abs(stated.seconds - length) <= ROUNDING, (
        f'{stated.page} states data-seconds="{stated.seconds}" for {stated.recording}, '
        f"which runs {length:.1f} s"
    )


def test_a_recording_that_repeats_is_told_from_one_that_plays_once(tmp_path: Path) -> None:
    once = RECORDINGS[0].read_bytes()
    flags = once.index(b"elst") + 4 + 3  # the last of the three flag bytes after the version
    repeating = tmp_path / "repeating.avif"
    repeating.write_bytes(once[:flags] + bytes([once[flags] | REPEATS]) + once[flags + 1 :])

    assert _repeats(repeating)
    assert _seconds(repeating) == _seconds(RECORDINGS[0])
