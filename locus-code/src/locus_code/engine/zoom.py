# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A closer look at part of a picture: ``zoom_image``.

A model is shown a picture scaled to fit its input, and the small print of a
screenshot or the labels of a diagram are lost on the way. ``zoom_image`` cuts
a region out of a picture file and sends that region at the size it has in
the file, so what was too small to read is read.

The cutting is done by a program the machine already has: ImageMagick where
it is installed, ``sips`` on macOS otherwise. Without either the tool is not
offered. The region is named in fractions of the picture, which a model that
saw the whole picture can estimate; pixels it cannot.

``sips`` cuts wrongly at the edges of a picture: an offset of zero is taken
for "from the middle", and a region in the lower-left corner is not cut at
all. So the picture is first given a margin on every side, and the region is
cut from inside it, where neither happens. What comes back is checked to
have the size that was asked for before it is sent.
"""

from __future__ import annotations

import asyncio
import os
import re
import struct
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from locus.core import media
from locus.tools.decorator import Tool, tool

from locus_code.engine import onpath, pictures
from locus_code.engine.winpaths import on_windows, program_name

NAME = "zoom_image"

#: The longest side of what is sent: a region larger than this is scaled down to it.
MAX_SIDE = 1568
#: A region smaller than this on a side shows nothing worth sending.
MIN_SIDE = 8
CUT_SECONDS = 30.0

SIPS = "/usr/bin/sips"
#: The margin a picture is given before ``sips`` cuts it, in pixels on each side.
MARGIN = 16
_SIZE = re.compile(r"pixel(Width|Height):\s*(\d+)")


class ZoomError(Exception):
    """The region could not be cut; the message says why."""


def _outside(project: str | os.PathLike[str] | None) -> list[str] | None:
    """The folders a picture program is never taken from: the project's, when it is known."""
    return None if project is None else onpath.project(project)


def cutter(project: str | os.PathLike[str] | None = None) -> str | None:
    """The program that cuts pictures on this machine: its full path, or ``None``.

    Found on ``PATH`` outside ``project``, the folder the session works in.
    Left out, that is the folder the engine was started in.
    """
    outside = _outside(project)
    # On Windows ``convert`` is the system's own tool for changing a disk's
    # file system, not ImageMagick's: only ``magick`` is taken there.
    found = onpath.find("magick", outside=outside) or (
        None if on_windows() else onpath.find("convert", outside=outside)
    )
    if found:
        return found
    if sys.platform == "darwin" and Path(SIPS).is_file():
        return SIPS
    return None


def _is_magick(how: str) -> bool:
    """Whether ``how`` is ImageMagick's one program, which reads sizes itself (``magick identify``).

    Windows finds it as ``magick.EXE``; the older installs elsewhere have a
    separate ``identify`` beside ``convert``.
    """
    return (program_name(how) if on_windows() else Path(how).name) == "magick"


def png_size(data: bytes) -> tuple[int, int] | None:
    """The width and height a PNG declares, or ``None`` when it is not one."""
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _run(command: list[str]) -> str:
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            # Not the code page of the system, which is what Windows would read it in.
            encoding="utf-8",
            errors="replace",
            timeout=CUT_SECONDS,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise ZoomError(f"the picture took over {CUT_SECONDS:.0f} s to cut") from exc
    except OSError as exc:
        raise ZoomError(f"{Path(command[0]).name} could not be run: {exc}") from exc
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip().splitlines()
        raise ZoomError(said[-1] if said else f"{Path(command[0]).name} failed")
    return done.stdout


def size_of(how: str, path: Path) -> tuple[int, int]:
    """The width and height of the picture in ``path``, in pixels."""
    if how == SIPS:
        found = dict(_SIZE.findall(_run([how, "-g", "pixelWidth", "-g", "pixelHeight", str(path)])))
        if "Width" not in found or "Height" not in found:
            raise ZoomError("its size could not be read")
        return int(found["Width"]), int(found["Height"])
    # The ``identify`` that came with this ``convert``: the one in its folder.
    beside = "" if _is_magick(how) else str(Path(how).with_name("identify"))
    identify = [how, "identify"] if _is_magick(how) else [beside]
    if beside and not Path(beside).is_file():
        raise ZoomError("ImageMagick's identify is not installed")
    # The first frame: an animation is cut where it starts.
    said = _run([*identify, "-format", "%w %h", f"{path}[0]"]).split()
    if len(said) < 2 or not (said[0].isdigit() and said[1].isdigit()):
        raise ZoomError("its size could not be read")
    return int(said[0]), int(said[1])


def cut(
    how: str, path: Path, box: tuple[int, int, int, int], out: Path, size: tuple[int, int]
) -> None:
    """Write the region ``box`` (x, y, width, height) of ``path`` to ``out`` as a PNG.

    ``size`` is the picture's own width and height.
    """
    x, y, width, height = box
    if how == SIPS:
        wide, high = size
        padded = out.with_name("padded.png")
        # A margin all round: the region is then nowhere near an edge.
        pad = [str(high + 2 * MARGIN), str(wide + 2 * MARGIN)]
        _run(
            [
                how,
                "-s",
                "format",
                "png",
                "--padToHeightWidth",
                *pad,
                str(path),
                "--out",
                str(padded),
            ]
        )
        _run(
            [
                how,
                "-s",
                "format",
                "png",
                "--cropToHeightWidth",
                str(height),
                str(width),
                "--cropOffset",
                str(y + MARGIN),
                str(x + MARGIN),
                str(padded),
                "--out",
                str(out),
            ]
        )
        if max(width, height) > MAX_SIDE:
            _run([how, "-Z", str(MAX_SIDE), str(out)])
        return
    _run(
        [
            how,
            f"{path}[0]",
            "-crop",
            f"{width}x{height}+{x}+{y}",
            "+repage",
            "-resize",
            f"{MAX_SIDE}x{MAX_SIDE}>",
            f"png24:{out}",
        ]
    )


def region(
    size: tuple[int, int], left: float, top: float, right: float, bottom: float
) -> tuple[int, int, int, int]:
    """The box in pixels that the fractions name. Raises when they name none."""
    for name, value in (("left", left), ("top", top), ("right", right), ("bottom", bottom)):
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
            raise ZoomError(
                f"{name} is {value!r}: each edge is a fraction of the picture, from 0 to 1"
            )
    if right <= left or bottom <= top:
        raise ZoomError("the region is empty: right has to be above left, and bottom above top")
    wide, high = size
    x, y = round(left * wide), round(top * high)
    width, height = round(right * wide) - x, round(bottom * high) - y
    if width < MIN_SIDE or height < MIN_SIDE:
        raise ZoomError(
            f"the region is {width} by {height} pixels of a {wide} by {high} picture: "
            "too small to show anything. Name a larger one"
        )
    return x, y, width, height


def zoomed(
    how: str, path: Path, left: float, top: float, right: float, bottom: float
) -> tuple[bytes, tuple[int, int], tuple[int, int, int, int]]:
    """The region as PNG bytes, with the picture's size and the box that was cut."""
    size = size_of(how, path)
    box = region(size, left, top, right, bottom)
    with tempfile.TemporaryDirectory(prefix="locus-code-zoom-") as folder:
        out = Path(folder) / "region.png"
        cut(how, path, box, out, size)
        try:
            data = out.read_bytes()
        except OSError as exc:
            raise ZoomError("the region was not written") from exc
    scale = min(1.0, MAX_SIDE / max(box[2], box[3]))
    wanted = (round(box[2] * scale), round(box[3] * scale))
    got = png_size(data)
    if got is None or abs(got[0] - wanted[0]) > 1 or abs(got[1] - wanted[1]) > 1:
        # Never send a picture that is not the region that was asked for.
        raise ZoomError("the region could not be cut on this machine")
    try:
        pictures.checked(data)
    except pictures.NotAPicture as exc:
        raise ZoomError(f"the region cannot be sent: {exc}") from exc
    return data, size, box


def make_tool(cwd: Callable[[], Path], sees: Callable[[], bool], how: str) -> Tool:
    """The ``zoom_image`` tool. ``cwd`` is the folder a relative path is read against."""

    async def zoom_image(
        path: str, left: float = 0.0, top: float = 0.0, right: float = 1.0, bottom: float = 1.0
    ) -> str:
        """Look closer at part of a picture file: the region is sent at its full size.

        Use it when a picture you were shown holds something too small to
        read: the text of a screenshot, a label in a diagram, one cell of a
        chart. Name the region in fractions of the picture: 0 is the left or
        the top edge, 1 the right or the bottom edge. The upper-left quarter
        is left 0, top 0, right 0.5, bottom 0.5.

        Args:
            path: The picture file: PNG, JPEG, GIF or WebP.
            left: Where the region starts, from the left edge (0 to 1).
            top: Where the region starts, from the top edge (0 to 1).
            right: Where the region ends, from the left edge (0 to 1).
            bottom: Where the region ends, from the top edge (0 to 1).
        """
        if not sees():
            return "Error: the model in use cannot see pictures."
        if how != SIPS and onpath.inside(how, onpath.project(cwd())):
            # The session may work in another folder than the one the program
            # was looked up from: it is weighed again against this one.
            return (
                "Error: the only program that cuts pictures on this machine lies inside "
                "the project folder, and is not started from there."
            )
        if not str(path or "").strip():
            return "Error: name the picture file."
        if not pictures.is_picture_file(str(path)):
            return f"Error: {path} is not a PNG, JPEG, GIF or WebP file."
        found = Path(path).expanduser()
        if not found.is_absolute():
            found = cwd() / found
        if not found.is_file():
            return f"Error: there is no file at {path}."
        try:
            data, (wide, high), (x, y, width, height) = await asyncio.to_thread(
                zoomed, how, found, left, top, right, bottom
            )
        except ZoomError as exc:
            return f"Error: {path}: {exc}."
        return (
            f"{path}: the region from ({x}, {y}), {width} by {height} pixels, of a picture "
            f"{wide} by {high}." + media.encode_image(data, "image/png")
        )

    return tool(name=NAME, read_only=True)(zoom_image)
