# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""A terminal recording loops, as a GIF does, with nothing to press.

A recording is an animated AVIF inside ``<figure class="locus-term">``. It
starts by itself and starts again at its end. The edit list of the
recording's track says whether it repeats; a recording encoded to play once
(``ffmpeg -loop 1``) fails.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from pathlib import Path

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


def _repeats(recording: Path) -> bool:
    """Whether the recording starts again when it has ended, from its edit list."""
    flags = int.from_bytes(_box(recording, "elst")[1:4], "big")
    return bool(flags & REPEATS)


def test_there_are_recordings() -> None:
    assert RECORDINGS, "no recording under docs/code/img"


@pytest.mark.parametrize("recording", RECORDINGS, ids=lambda path: path.name)
def test_a_recording_loops(recording: Path) -> None:
    assert _repeats(recording), f"{recording.name} plays once: encode it to loop (ffmpeg -loop 0)"


def test_a_recording_that_plays_once_is_told_from_one_that_loops(tmp_path: Path) -> None:
    looping = RECORDINGS[0].read_bytes()
    flags = looping.index(b"elst") + 4 + 3  # the last of the three flag bytes after the version
    once = tmp_path / "once.avif"
    once.write_bytes(looping[:flags] + bytes([looping[flags] & ~REPEATS]) + looping[flags + 1 :])

    assert not _repeats(once)
