# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Media as files: what kind a file is, its size or length, and where a result is saved."""

from __future__ import annotations

import os
import re
import struct
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from locus_code.engine.media.base import (
    _ONE,
    FOLDER,
    IMAGE,
    MAX_REFERENCE_BYTES,
    MAX_REFERENCES,
    SPEECH,
    VIDEO,
)
from locus_code.engine.media_wire import Made, MediaError, Route
from locus_code.engine.winpaths import odd_name, on_windows

if TYPE_CHECKING:
    pass


@dataclass(frozen=True)
class Kind:
    """What a file is, read from its first bytes."""

    ending: str
    #: ``image``, ``speech`` or ``video``.
    kind: str
    called: str


_PNG = Kind("png", IMAGE, "a PNG picture")


_JPEG = Kind("jpg", IMAGE, "a JPEG picture")


_GIF = Kind("gif", IMAGE, "a GIF picture")


_WEBP = Kind("webp", IMAGE, "a WebP picture")


_SVG = Kind("svg", IMAGE, "an SVG picture")


_WAV = Kind("wav", SPEECH, "WAV audio")


_MP3 = Kind("mp3", SPEECH, "MP3 audio")


_OGG = Kind("ogg", SPEECH, "Ogg audio")


_FLAC = Kind("flac", SPEECH, "FLAC audio")


_AAC = Kind("aac", SPEECH, "AAC audio")


_M4A = Kind("m4a", SPEECH, "M4A audio")


_MP4 = Kind("mp4", VIDEO, "an MP4 video")


_WEBM = Kind("webm", VIDEO, "a WebM video")


def kind_of(data: bytes) -> Kind | None:
    """What ``data`` is, or ``None`` when it is none of the types a provider returns."""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return _PNG
    if head.startswith(b"\xff\xd8\xff"):
        return _JPEG
    if head.startswith((b"GIF87a", b"GIF89a")):
        return _GIF
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return _WEBP
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return _WAV
    if head.startswith(b"OggS"):
        return _OGG
    if head.startswith(b"fLaC"):
        return _FLAC
    if head[4:8] == b"ftyp":
        return _M4A if head[8:12] in (b"M4A ", b"M4B ") else _MP4
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return _WEBM
    if head.startswith(b"ID3"):
        return _MP3
    if len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0:
        # A frame of MPEG audio; with no layer named it is AAC in its transport form.
        return _AAC if head[1] & 0x06 == 0 else _MP3
    opening = data[:400].lstrip().lower()
    if opening.startswith(b"<svg") or (opening.startswith(b"<?xml") and b"<svg" in opening):
        return _SVG
    return None


def pcm_to_wav(data: bytes, rate: int = 24_000, channels: int = 1) -> bytes:
    """Raw 16-bit little-endian PCM as a WAV file."""
    data = data[: len(data) - len(data) % (2 * channels)]
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        channels,
        rate,
        rate * channels * 2,
        channels * 2,
        16,
        b"data",
        len(data),
    )
    return header + data


_PCM = ("audio/pcm", "audio/l16", "audio/raw")


def _pcm(mime: str) -> tuple[int, int] | None:
    """The rate and channels of raw PCM named by ``mime``, or ``None`` when it is not PCM."""
    kind, _, rest = mime.lower().partition(";")
    if kind.strip() not in _PCM:
        return None
    named = dict(part.strip().split("=", 1) for part in rest.split(";") if "=" in part)

    def number(key: str, usual: int) -> int:
        value = named.get(key, "")
        return int(value) if value.isdigit() and int(value) > 0 else usual

    return number("rate", 24_000), min(number("channels", 1), 8)


def picture_size(data: bytes) -> tuple[int, int] | None:
    """The width and height a PNG, JPEG, GIF or WebP declares."""
    try:
        if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
            width, height = struct.unpack(">II", data[16:24])
            return width, height
        if data.startswith((b"GIF87a", b"GIF89a")):
            width, height = struct.unpack("<HH", data[6:10])
            return width, height
        if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            return _webp_size(data)
        if data.startswith(b"\xff\xd8"):
            return _jpeg_size(data)
    except (struct.error, IndexError):
        return None
    return None


def _webp_size(data: bytes) -> tuple[int, int] | None:
    form = data[12:16]
    if form == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    if form == b"VP8 ":
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if form == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:
            at += 1
            continue
        marker = data[at + 1]
        if marker in (0xFF, 0x00, 0x01) or 0xD0 <= marker <= 0xD9:
            at += 2
            continue
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return width, height
        at += 2 + length
    return None


def wav_seconds(data: bytes) -> float | None:
    """How long a WAV file plays."""
    at, rate = 12, 0
    while at + 8 <= len(data):
        name, size = data[at : at + 4], int.from_bytes(data[at + 4 : at + 8], "little")
        if name == b"fmt " and at + 20 <= len(data):
            rate = int.from_bytes(data[at + 16 : at + 20], "little")
        elif name == b"data":
            # A file written as it was made can declare a length it does not have.
            held = min(size, len(data) - at - 8) if size else len(data) - at - 8
            return held / rate if rate else None
        at += 8 + size + (size & 1)
    return None


def _boxes(data: bytes, start: int, end: int) -> list[tuple[bytes, int, int]]:
    """The boxes of an MP4 between two offsets: name, where its content starts and ends."""
    found: list[tuple[bytes, int, int]] = []
    at = start
    while at + 8 <= end:
        size, name = int.from_bytes(data[at : at + 4], "big"), data[at + 4 : at + 8]
        head = 8
        if size == 1 and at + 16 <= end:
            size, head = int.from_bytes(data[at + 8 : at + 16], "big"), 16
        elif size == 0:
            size = end - at
        if size < head or at + size > end:
            break
        found.append((name, at + head, at + size))
        at += size
    return found


def mp4_facts(data: bytes) -> tuple[float | None, tuple[int, int] | None]:
    """How long an MP4 plays, and its width and height."""
    seconds: float | None = None
    size: tuple[int, int] | None = None
    for name, start, end in _boxes(data, 0, len(data)):
        if name != b"moov":
            continue
        for inner, at, stop in _boxes(data, start, end):
            if inner == b"mvhd" and stop - at >= 32:
                long = data[at] == 1
                scale = int.from_bytes(
                    data[at + (20 if long else 12) : at + (24 if long else 16)], "big"
                )
                length = int.from_bytes(
                    data[at + (24 if long else 16) : at + (32 if long else 20)], "big"
                )
                seconds = length / scale if scale else None
            elif inner == b"trak" and size is None:
                for part, a, b in _boxes(data, at, stop):
                    if part == b"tkhd" and b - a >= 8:
                        wide = int.from_bytes(data[b - 8 : b - 4], "big") >> 16
                        high = int.from_bytes(data[b - 4 : b], "big") >> 16
                        if wide and high:
                            size = (wide, high)
    return seconds, size


def _bytes(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f} MB"
    return f"{max(1, round(count / 1000))} KB"


def facts(data: bytes, what: Kind) -> str:
    """What is known of a file: its type, its size or length, and how big it is."""
    parts = [what.called]
    if what.kind == IMAGE:
        size = picture_size(data)
        if size:
            parts.append(f"{size[0]} by {size[1]} pixels")
    elif what is _WAV:
        seconds = wav_seconds(data)
        if seconds:
            parts.append(f"{seconds:.1f} seconds")
    elif what is _MP4:
        seconds, size = mp4_facts(data)
        if seconds:
            parts.append(f"{seconds:.1f} seconds")
        if size:
            parts.append(f"{size[0]} by {size[1]} pixels")
    parts.append(_bytes(len(data)))
    return ", ".join(parts)


_WORD = re.compile(r"[a-z0-9]+")


SLUG_CHARS = 48


def slug(text: str, fallback: str) -> str:
    """A file name made from the first words of ``text``."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    name = ""
    for word in _WORD.findall(plain)[:8]:
        if len(name) + len(word) + 1 > SLUG_CHARS:
            break
        name = f"{name}-{word}" if name else word
    return name or fallback


def settle(path: str, cwd: Path, text: str, kind: str) -> Path:
    """Where a file of ``kind`` goes, without its ending. Raises when it may not go there."""
    root = cwd.resolve()
    named = str(path or "").strip()
    if not named:
        return root / FOLDER / slug(text, kind)
    odd = odd_name(named) if on_windows() else None
    if odd:
        raise MediaError(f"{named} is {odd}: name the file itself")
    try:
        wanted = Path(named).expanduser()
        # Resolved, so that a link inside the project that leads out of it counts as out.
        target = (wanted if wanted.is_absolute() else root / wanted).resolve()
        folder = target.is_dir()
    except (OSError, RuntimeError, ValueError):
        raise MediaError(f"{named!r} is not a path a file can be saved at") from None
    if target != root and root not in target.parents:
        raise MediaError(f"{named} is outside the project: a generated file is saved inside it")
    # Compared without case: on a disk that ignores it, .GIT is .git.
    if ".git" in (part.lower() for part in target.relative_to(root).parts):
        raise MediaError(f"{named} is inside .git: name another place")
    if target == root or named.endswith(("/", os.sep)) or folder:
        return target / slug(text, kind)
    # The ending is the type that comes back, so the one named is set aside.
    return target.with_suffix("") if target.suffix.lower().lstrip(".") in _ENDINGS else target


_ENDINGS = frozenset(
    {"png", "jpg", "jpeg", "gif", "webp", "svg", "wav", "mp3", "ogg", "opus", "flac", "aac", "m4a"}
    | {"mp4", "webm", "mov", "pcm"}
)


def save(stem: Path, ending: str, data: bytes) -> Path:
    """Write ``data`` beside ``stem`` with ``ending``, never over a file that is there."""
    try:
        stem.parent.mkdir(parents=True, exist_ok=True)
        for n in range(1, 1000):
            target = stem.with_name(f"{stem.name}{'' if n == 1 else f'-{n}'}.{ending}")
            if target.is_symlink():
                # Windows makes a new file through a link that leads nowhere, and the
                # link may lead out of the project: a link is a file that is there.
                continue
            try:
                with open(target, "xb") as out:
                    out.write(data)
            except FileExistsError:
                continue
            return target
    except OSError as exc:
        raise MediaError(
            f"the file could not be written: {exc.strerror or type(exc).__name__}"
        ) from None
    raise MediaError(f"there are too many files named {stem.name} already")


def finish(kind: str, made: Made, route: Route) -> tuple[bytes, Kind]:
    """What was returned, as a file of ``kind``.

    Raw sound gets a header. Anything that is not ``kind`` is refused.
    """
    data = made.data
    if not data:
        raise MediaError(f"{route.who} returned nothing")
    what = kind_of(data)
    raw = _pcm(made.mime)
    # Raw samples can start like a frame of MP3 by chance, so the type named
    # decides; only a file with a header of its own is left as it is.
    if kind == SPEECH and raw is not None and what not in _CONTAINED:
        data, what = pcm_to_wav(data, *raw), _WAV
    if what is None or what.kind != kind:
        if kind == SPEECH and what is _MP4:
            # Sound in an MP4 container.
            return data, _M4A
        got = what.called if what else "something that is not a media file"
        raise MediaError(f"{route.who} returned {got} where {_ONE[kind]} was asked for")
    return data, what


#: Sound that says what it is in its first bytes, whatever type was named for it.
_CONTAINED = (_WAV, _OGG, _FLAC, _M4A, _MP4, _WEBM)


def _shown(saved: Path, cwd: Path) -> str:
    try:
        return saved.relative_to(cwd.resolve()).as_posix()
    except ValueError:
        return str(saved)


def _references(paths: list[str], cwd: Path) -> list[tuple[bytes, str]]:
    found: list[tuple[bytes, str]] = []
    if len(paths) > MAX_REFERENCES:
        raise MediaError(f"at most {MAX_REFERENCES} reference pictures can be sent")
    for named in paths:
        try:
            file = Path(str(named)).expanduser()
            file = file if file.is_absolute() else cwd / file
            # Only a file: a device or a pipe has no end to read to.
            if not file.is_file():
                raise OSError
            if file.stat().st_size > MAX_REFERENCE_BYTES:
                raise MediaError(
                    f"the reference picture {named} is over {MAX_REFERENCE_BYTES >> 20} MB"
                )
            with open(file, "rb") as held:
                data = held.read(MAX_REFERENCE_BYTES + 1)
        except (OSError, RuntimeError, ValueError):
            raise MediaError(f"the reference picture {named} could not be read") from None
        what = kind_of(data)
        if what is None or what.kind != IMAGE or what is _SVG:
            raise MediaError(f"the reference {named} is not a PNG, JPEG, GIF or WebP picture")
        if len(data) > MAX_REFERENCE_BYTES:
            raise MediaError(
                f"the reference picture {named} is over {MAX_REFERENCE_BYTES >> 20} MB"
            )
        mime = "image/jpeg" if what is _JPEG else f"image/{what.ending}"
        found.append((data, mime))
    return found


_SAVED = re.compile(r"^Saved (.+?): (?:an? )?[A-Za-z0-9]+ (?:picture|audio|video)\b")


def saved_path(result: str) -> str | None:
    """The file a tool's answer says it saved, as it names it, or ``None`` for an error."""
    found = _SAVED.match(str(result or ""))
    return found[1] if found else None
