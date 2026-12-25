# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A closer look at part of a picture: ``zoom_image``."""

from __future__ import annotations

import base64
import shutil
import struct
import sys
import zlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from locus.core import media
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import models, zoom
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session

RED, GREEN, BLUE, YELLOW = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0)
WIDE, HIGH = 400, 300

CUTTERS = [
    how
    for how in (
        zoom.SIPS if sys.platform == "darwin" and Path(zoom.SIPS).is_file() else None,
        # On Windows "convert" is the system's own program for disks, not ImageMagick's.
        shutil.which("magick") or (None if sys.platform == "win32" else shutil.which("convert")),
    )
    if how
]
needs_cutter = pytest.mark.skipif(not CUTTERS, reason="no program that cuts pictures here")


def _chunk(kind: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def quadrants() -> bytes:
    """A 400 by 300 PNG: red and green above, blue and yellow below."""
    rows = []
    for y in range(HIGH):
        row = bytearray([0])
        for x in range(WIDE):
            top, left = y < HIGH // 2, x < WIDE // 2
            row += bytes(RED if top and left else GREEN if top else BLUE if left else YELLOW)
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", WIDE, HIGH, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + _chunk(b"IEND", b"")
    )


def looked_at(png: bytes) -> tuple[tuple[int, int], tuple[int, int, int]]:
    """The size of a PNG and the colour of its first pixel."""
    at, packed, header = 8, b"", None
    while at < len(png):
        length, kind = struct.unpack(">I4s", png[at : at + 8])
        body = png[at + 8 : at + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            packed += body
        at += 12 + length
    assert header is not None and header[2] == 8 and header[3] in (2, 6), header
    raw = zlib.decompress(packed)
    # The first pixel of the first row is stored as it is under every PNG filter.
    return (header[0], header[1]), (raw[1], raw[2], raw[3])


@pytest.fixture
def picture(project: Path) -> Path:
    path = project / "quad.png"
    path.write_bytes(quadrants())
    return path


@pytest.fixture
def seeing(monkeypatch: pytest.MonkeyPatch) -> None:
    real = models.info
    monkeypatch.setattr(
        models, "info", lambda name: replace(real(name), vision=name != "demo:blind")
    )


# ------------------------------------------------------------ the region --


def test_fractions_name_a_box_in_pixels() -> None:
    assert zoom.region((400, 300), 0, 0, 1, 1) == (0, 0, 400, 300)
    assert zoom.region((400, 300), 0.5, 0.5, 1, 1) == (200, 150, 200, 150)
    assert zoom.region((400, 300), 0.25, 0, 0.75, 0.1) == (100, 0, 200, 30)


@pytest.mark.parametrize(
    ("edges", "why"),
    [
        ((0.5, 0, 0.5, 1), "the region is empty"),
        ((0, 0.9, 1, 0.2), "the region is empty"),
        ((-0.1, 0, 1, 1), "left is -0.1"),
        ((0, 0, 200, 1), "right is 200"),
        ((0, 0, 0.01, 1), "too small to show anything"),
    ],
)
def test_a_region_that_is_none_is_refused_in_words(edges: tuple[float, ...], why: str) -> None:
    with pytest.raises(zoom.ZoomError, match=why):
        zoom.region((400, 300), *edges)


def gradient() -> bytes:
    """A 400 by 300 PNG in which every pixel's colour says where it is."""
    rows = []
    for y in range(HIGH):
        row = bytearray([0])
        for x in range(WIDE):
            row += bytes((x % 256, y % 256, (x // 256) * 16 + y // 256))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", WIDE, HIGH, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + _chunk(b"IEND", b"")
    )


def origin(colour: tuple[int, int, int]) -> tuple[int, int]:
    red, green, blue = colour
    return red + 256 * (blue // 16), green + 256 * (blue % 16)


#: Regions as fractions: the corners and the edges, where a cutter goes wrong, and the middle.
REGIONS = [
    (0, 0, 0.5, 0.5),
    (0.5, 0, 1, 0.5),
    (0, 0.5, 0.5, 1),
    (0.5, 0.5, 1, 1),
    (0, 0, 1, 1),
    (0, 0.5, 1, 1),
    (0, 0, 1, 0.5),
    (0, 0, 0.5, 1),
    (0, 2 / 3, 0.25, 1),
    (0.6, 0.6, 0.9, 0.8),
    (0, 0, 0.02, 0.03),
    (0.98, 0.97, 1, 1),
    (0.31, 0.07, 0.83, 0.52),
]


@needs_cutter
@pytest.mark.parametrize("how", CUTTERS)
def test_the_region_is_cut_where_it_was_named(how: str, project: Path) -> None:
    path = project / "gradient.png"
    path.write_bytes(gradient())
    assert zoom.size_of(how, path) == (WIDE, HIGH)

    for edges in REGIONS:
        data, size, box = zoom.zoomed(how, path, *edges)
        assert size == (WIDE, HIGH)
        cut_size, first = looked_at(data)
        assert (cut_size, origin(first)) == ((box[2], box[3]), (box[0], box[1])), edges
    assert zoom.zoomed(how, path, 0.6, 0.6, 0.9, 0.8)[2] == (240, 180, 120, 60)


@needs_cutter
@pytest.mark.parametrize("how", CUTTERS)
def test_a_large_region_is_scaled_down_to_what_a_model_takes(how: str, project: Path) -> None:
    wide, high = 2000, 40
    row = bytes([0]) + bytes((10, 20, 30)) * wide
    header = struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(row * high))
        + _chunk(b"IEND", b"")
    )
    path = project / "wide.png"
    path.write_bytes(png)

    data, size, box = zoom.zoomed(how, path, 0, 0, 1, 1)

    assert size == (wide, high) and box == (0, 0, wide, high)
    got = zoom.png_size(data)
    assert got is not None and got[0] == zoom.MAX_SIDE and abs(got[1] - 31) <= 1


def test_a_cut_of_the_wrong_size_is_never_sent(
    project: Path, monkeypatch: pytest.MonkeyPatch, picture: Path
) -> None:
    whole = picture.read_bytes()
    monkeypatch.setattr(zoom, "size_of", lambda how, path: (WIDE, HIGH))
    monkeypatch.setattr(
        zoom, "cut", lambda how, path, box, out, size: out.write_bytes(whole) and None
    )
    with pytest.raises(zoom.ZoomError, match="could not be cut on this machine"):
        zoom.zoomed("a-cutter", picture, 0, 0, 0.5, 0.5)
    assert zoom.png_size(b"not a png") is None


@needs_cutter
@pytest.mark.parametrize("how", CUTTERS)
def test_a_file_that_is_no_picture_says_so(how: str, project: Path) -> None:
    fake = project / "fake.png"
    fake.write_text("not a picture", encoding="utf-8")
    with pytest.raises(zoom.ZoomError):
        zoom.zoomed(how, fake, 0, 0, 1, 1)


# -------------------------------------------------------------- the tool --


@needs_cutter
async def test_the_tool_sends_the_region_as_a_picture(picture: Path, project: Path) -> None:
    made = zoom.make_tool(lambda: project, lambda: True, CUTTERS[0])

    said = await made.fn("quad.png", 0.5, 0.5, 1.0, 1.0)

    assert said.startswith(
        "quad.png: the region from (200, 150), 200 by 150 pixels, of a picture 400 by 300."
    )
    (sent,) = media.images(said)
    assert sent.media_type == "image/png"
    assert looked_at(base64.b64decode(sent.data)) == ((200, 150), YELLOW)

    assert (await made.fn("quad.png", 0.5, 0, 0.2, 1)).startswith("Error: quad.png: the region is")
    assert await made.fn("nowhere.png") == "Error: there is no file at nowhere.png."
    assert await made.fn("README.md") == "Error: README.md is not a PNG, JPEG, GIF or WebP file."
    blind = zoom.make_tool(lambda: project, lambda: False, CUTTERS[0])
    assert await blind.fn("quad.png") == "Error: the model in use cannot see pictures."


@needs_cutter
async def test_a_model_that_sees_is_offered_the_tool_and_can_use_it(
    picture: Path, project: Path, monkeypatch: pytest.MonkeyPatch, seeing: None
) -> None:
    results: list[str] = []

    def script(self: Any, request: Any, prompt: str, seen: list[str], offered: set[str]) -> Any:
        results[:] = seen
        if not seen:
            arguments = {"path": "quad.png", "left": 0, "top": 0, "right": 0.5, "bottom": 0.5}
            return tool_call("zoom_image", call_id="z1", arguments=arguments)
        return text("The upper-left quarter is red.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "zoom_image" in session._tool_names

    await session.prompt(say("what colour is the upper-left quarter of quad.png?"))

    assert results and results[0].startswith("quad.png: the region from (0, 0), 200 by 150")
    (view,) = host.by_tool("zoom_image")
    assert view.status == "completed" and view.title == "Zoom(quad.png)"
    assert "base64" not in (view.summary or "") and "base64" not in (view.text or "")
    await session.close()


async def test_a_model_that_does_not_see_is_not_offered_it(project: Path, seeing: None) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:blind")
    assert "zoom_image" not in session._tool_names
    await session.close()


async def test_without_a_program_that_cuts_the_tool_is_not_offered(
    project: Path, monkeypatch: pytest.MonkeyPatch, seeing: None
) -> None:
    monkeypatch.setattr(zoom, "cutter", lambda project=None: None)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert "zoom_image" not in session._tool_names
    await session.close()
