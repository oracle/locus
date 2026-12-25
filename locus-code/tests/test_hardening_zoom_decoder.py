# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``zoom_image`` hands a picture program only what the bytes say is a picture.

The name of a file says nothing about what is in it. A file is looked at
first: unless its content starts as a PNG, a JPEG, a GIF or a WebP does, no
program is started on it. ImageMagick is then told which decoder to use, and
is run under a policy that leaves it those four and nothing else.
"""

from __future__ import annotations

import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest

from locus_code.engine import zoom

MAGICK = "/opt/tools/magick"


def png(wide: int = 40, high: int = 30) -> bytes:
    """A small PNG of one colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    row = bytes([0]) + bytes((200, 30, 30)) * wide
    header = struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * high))
        + chunk(b"IEND", b"")
    )


class Started:
    """Every program ``zoom`` starts, with what it was started with."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.commands: list[list[str]] = []
        self.policies: list[str | None] = []
        monkeypatch.setattr(subprocess, "run", self.run)

    def run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        self.commands.append([str(word) for word in command])
        folder = (options.get("env") or {}).get("MAGICK_CONFIGURE_PATH")
        policy = Path(folder) / "policy.xml" if folder else None
        self.policies.append(policy.read_text(encoding="utf-8") if policy else None)
        return subprocess.CompletedProcess(command, 0, "40 30\n", "")


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Started:
    return Started(monkeypatch)


@pytest.mark.parametrize("how", [MAGICK, zoom.SIPS])
@pytest.mark.parametrize(
    "content",
    [
        b"plain text under a picture's name\n",
        b"<svg xmlns='http://www.w3.org/2000/svg'/>\n",
        b"",
    ],
)
def test_a_file_that_is_no_picture_by_its_content_reaches_no_program(
    how: str, content: bytes, tmp_path: Path, started: Started
) -> None:
    named = tmp_path / "shot.png"
    named.write_bytes(content)

    for call in (
        lambda: zoom.zoomed(how, named, 0, 0, 1, 1),
        lambda: zoom.size_of(how, named),
        lambda: zoom.cut(how, named, (0, 0, 8, 8), tmp_path / "out.png", (40, 30)),
    ):
        with pytest.raises(zoom.ZoomError, match="content is not a PNG, JPEG, GIF or WebP"):
            call()
    assert started.commands == []


async def test_the_tool_says_the_content_is_no_picture(tmp_path: Path, started: Started) -> None:
    (tmp_path / "shot.png").write_text("plain text under a picture's name", encoding="utf-8")
    made = zoom.make_tool(lambda: tmp_path, lambda: True, MAGICK)

    said = await made.fn("shot.png")

    assert said == "Error: shot.png: its content is not a PNG, JPEG, GIF or WebP picture."
    assert started.commands == []


@pytest.mark.parametrize(
    ("head", "decoder"),
    [
        (png(), "png"),
        (b"\xff\xd8\xff\xe0" + b"\0" * 32, "jpeg"),
        (b"GIF89a" + b"\0" * 32, "gif"),
        (b"RIFF\x24\0\0\0WEBPVP8 " + b"\0" * 32, "webp"),
    ],
)
def test_imagemagick_is_told_the_decoder_the_bytes_declare(
    head: bytes, decoder: str, tmp_path: Path, started: Started
) -> None:
    # Whatever the name says: the bytes choose, and they choose one of four.
    picture = tmp_path / "shot.png"
    picture.write_bytes(head)

    assert zoom.size_of(MAGICK, picture) == (40, 30)
    zoom.cut(MAGICK, picture, (0, 0, 8, 8), tmp_path / "out.png", (40, 30))

    sizing, cutting = started.commands
    assert sizing[:2] == [MAGICK, "identify"] and sizing[-1] == f"{decoder}:{picture}[0]"
    assert cutting[1] == f"{decoder}:{picture}[0]"


def test_imagemagick_runs_under_a_policy_that_leaves_it_four_decoders(
    tmp_path: Path, started: Started
) -> None:
    picture = tmp_path / "shot.png"
    picture.write_bytes(png())

    zoom.size_of(MAGICK, picture)
    zoom.cut(MAGICK, picture, (0, 0, 8, 8), tmp_path / "out.png", (40, 30))

    assert len(started.policies) == 2
    for policy in started.policies:
        assert policy is not None
        # Every coder and every program ImageMagick could start is shut out first.
        assert '<policy domain="coder" rights="none" pattern="*"/>' in policy
        assert '<policy domain="delegate" rights="none" pattern="*"/>' in policy
        assert '<policy domain="path" rights="none" pattern="@*"/>' in policy
        allowed = policy.split('rights="read|write" pattern="{', 1)[1].split("}", 1)[0]
        assert set(allowed.split(",")) == {"PNG", "PNG24", "JPEG", "JPG", "GIF", "WEBP"}


def test_the_program_is_handed_a_copy_under_a_name_of_the_engine_s_own(
    tmp_path: Path, started: Started
) -> None:
    # What is checked is what is decoded, and the file's own name reaches no command line.
    picture = tmp_path / "a name [with] %d odd parts.png"
    picture.write_bytes(png())

    with pytest.raises(zoom.ZoomError, match="the region was not written"):
        zoom.zoomed(MAGICK, picture, 0, 0, 1, 1)

    assert started.commands
    for command in started.commands:
        assert not [word for word in command if "odd parts" in word]
    assert Path(started.commands[0][-1].removeprefix("png:").removesuffix("[0]")).name == (
        "source.png"
    )


# ------------------------------------------------------ the real program --

REAL = zoom.cutter(Path(__file__).resolve().parent)
needs_imagemagick = pytest.mark.skipif(
    REAL is None or REAL == zoom.SIPS, reason="ImageMagick is not installed"
)


@needs_imagemagick
def test_under_the_policy_imagemagick_takes_none_but_the_four(tmp_path: Path) -> None:
    assert REAL is not None
    made = tmp_path / "made.png"
    # A canvas of one colour: a coder that reads no file, and is not one of the four.
    canvas = [REAL, "-size", "8x8", "xc:red", f"png:{made}"]

    zoom._run(canvas)
    assert made.is_file(), "without the policy the program makes it"

    made.unlink()
    with pytest.raises(zoom.ZoomError, match=r"policy|not authorized"):
        zoom._run(canvas, policy=True)
    assert not made.exists()


@needs_imagemagick
@pytest.mark.parametrize("kind", ["png", "jpeg", "gif"])
def test_a_real_picture_of_each_kind_is_still_cut(kind: str, tmp_path: Path) -> None:
    assert REAL is not None
    # Named for another kind than it is: the bytes decide.
    picture = tmp_path / ("shot.gif" if kind == "png" else "shot.png")
    zoom._run([REAL, "-size", "64x48", "xc:red", f"{kind}:{picture}"])

    data, size, box = zoom.zoomed(REAL, picture, 0.25, 0.25, 0.75, 0.75)

    assert size == (64, 48) and box == (16, 12, 32, 24)
    assert zoom.png_size(data) == (32, 24)


@pytest.mark.skipif(
    sys.platform != "darwin" or not Path(zoom.SIPS).is_file(), reason="sips is on macOS"
)
def test_sips_is_handed_the_copy_too(tmp_path: Path) -> None:
    picture = tmp_path / "shot.png"
    picture.write_bytes(png(64, 48))

    data, size, box = zoom.zoomed(zoom.SIPS, picture, 0.25, 0.25, 0.75, 0.75)

    assert size == (64, 48) and box == (16, 12, 32, 24)
    assert zoom.png_size(data) == (32, 24)
