# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures, speech and video the agent has made for it.

``generate_image``, ``generate_speech`` and ``generate_video`` send a
description to a provider the person is signed in to and save what comes
back as a file in the project. A language model does not make these itself:
each kind is made by a media model, and which one is a setting::

    "media": {
      "image": "openai:gpt-image-2.5-flare",
      "speech": "openrouter:google/gemini-3.8-flash-tts",
      "video": "openrouter"
    }

A value is the name a provider is signed in under, then a model; with the
name alone the provider's usual model is used. A kind that is not set goes
to the first provider signed in that can make it. A kind nobody can make
has no tool, and :func:`available` says what to sign in to.

A file is saved inside the project, under ``generated/`` unless a path is
named, and never over an existing file: the name gets a number instead. Its
ending is the type that was actually returned, whatever was asked for.

The provider bills the person's account for each call, a video the most.
This module never reads the stored sign-ins: it is handed ``key_for``, which
answers for one provider name with its key and address.

Models and addresses were checked on 2026-12-18:

- OpenAI: https://developers.openai.com/api/docs/guides/image-generation,
  https://developers.openai.com/api/docs/guides/audio-chat-completions and
  https://developers.openai.com/api/docs/deprecations (the speech models of
  ``/audio/speech`` end on 2027-01-06, so speech uses ``gpt-audio-1.5``; the
  Videos API ended on 2026-09-24, so there is no video from OpenAI).
- Google Gemini: https://ai.google.dev/gemini-api/docs/image-generation,
  https://ai.google.dev/gemini-api/docs/speech-generation and
  https://ai.google.dev/gemini-api/docs/omni (Veo in the Gemini API ended on
  2026-10-22; video is Gemini Omni Flash).
- OpenRouter: https://openrouter.ai/docs/openapi/openapi.yaml
"""

from __future__ import annotations

import contextlib
import os
import re
import struct
import unicodedata
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from locus.tools import tool
from locus.tools.context import current_tool_context, report_progress

from locus_code.engine import media_wire as wire
from locus_code.engine.media_wire import Ask, Made, MediaError, Route

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

IMAGE, SPEECH, VIDEO = wire.IMAGE, wire.SPEECH_KIND, wire.VIDEO
KINDS = (IMAGE, SPEECH, VIDEO)
#: The tool of each kind.
NAMES = {IMAGE: "generate_image", SPEECH: "generate_speech", VIDEO: "generate_video"}
TOOLS = tuple(NAMES.values())
#: What a kind is called in a sentence, and one piece of it.
_CALLED = {IMAGE: "pictures", SPEECH: "speech", VIDEO: "video"}
_ONE = {IMAGE: "a picture", SPEECH: "speech", VIDEO: "a video"}

#: The folder a file goes to when no path is named.
FOLDER = "generated"
SETTING = "media"
#: The length of a video when none is named, in seconds.
VIDEO_SECONDS = 5
MOST_SECONDS = 60
#: The longest a video is waited for, in seconds.
VIDEO_WAIT = 900.0
MAX_REFERENCES = 4
MAX_REFERENCE_BYTES = 20 * 1024 * 1024
MAX_PROMPT_CHARS = 8_000
MAX_SPEECH_CHARS = 20_000

#: The day the table below was checked against the providers' references.
CHECKED = "2026-12-18"


@dataclass(frozen=True)
class Offer:
    """How one provider makes one kind: the wire shape and its usual model."""

    way: str
    model: str


@dataclass(frozen=True)
class Provider:
    label: str
    base_url: str
    offers: Mapping[str, Offer]


#: The providers that make media, by the name they are signed in under.
PROVIDERS: dict[str, Provider] = {
    # Its address has the region in it, so the sign-in names it; requests are
    # signed, not sent with a key.
    "oci": Provider(
        "OCI Generative AI",
        "",
        {
            IMAGE: Offer(wire.OPENAI_IMAGES, "openai.gpt-image-1.5"),
            SPEECH: Offer(wire.SPEECH, "openai.gpt-4o-mini-tts"),
        },
    ),
    "openai": Provider(
        "OpenAI",
        "https://api.openai.com/v1",
        {
            IMAGE: Offer(wire.OPENAI_IMAGES, "gpt-image-2.5-flare"),
            SPEECH: Offer(wire.CHAT_AUDIO, "gpt-audio-1.5"),
        },
    ),
    "gemini": Provider(
        "Google Gemini",
        "https://generativelanguage.googleapis.com/v1beta",
        {
            IMAGE: Offer(wire.GOOGLE, "gemini-3.1-flash-image"),
            SPEECH: Offer(wire.GOOGLE, "gemini-3.8-flash-tts"),
            VIDEO: Offer(wire.GOOGLE, "gemini-omni-1.2-flash"),
        },
    ),
    "openrouter": Provider(
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        {
            IMAGE: Offer(wire.OPENROUTER_IMAGES, "google/gemini-3.1-flash-image"),
            SPEECH: Offer(wire.SPEECH, "google/gemini-3.8-flash-tts"),
            VIDEO: Offer(wire.OPENROUTER_VIDEOS, "google/gemini-omni-1.2-flash"),
        },
    ),
}
#: Who is tried first for a kind that is not set.
ORDER = ("oci", "openai", "gemini", "openrouter")
#: Any other endpoint that speaks the OpenAI API: the standard paths, and a
#: model that has to be named, because there is no usual one.
COMPATIBLE = {IMAGE: wire.OPENAI_IMAGES, SPEECH: wire.SPEECH}
_HOSTS = (
    ("oraclecloud.com", "oci"),
    ("api.openai.com", "openai"),
    ("openrouter.ai", "openrouter"),
    ("generativelanguage.googleapis.com", "gemini"),
)


@dataclass(frozen=True)
class Signed:
    """What a request to a signed-in provider needs."""

    key: str = field(default="", repr=False)
    #: Empty for the provider's usual address.
    base_url: str = ""
    #: What signs a request where a key in a header does not: Oracle Cloud.
    auth: httpx.Auth | None = field(default=None, repr=False)


#: ``key_for(name)``: what the provider signed in under ``name`` needs, as a
#: :class:`Signed` or as a key and an address, or ``None`` when nobody is.
KeyFor = Callable[[str], "Signed | tuple[str, str] | None"]
Settings = Mapping[str, Any] | Callable[[], Mapping[str, Any]] | None
#: ``progress(call_id, text)``: what a long job is doing, for the tool's view.
Progress = Callable[[str, str], Awaitable[None]]


# ------------------------------------------------------------------ choice --


def _kin(name: str, base_url: str) -> str:
    """The provider in the table that ``name`` is, or ``""`` for another endpoint."""
    host = urlsplit(base_url).hostname or ""
    for ending, provider in _HOSTS:
        if host == ending or host.endswith("." + ending):
            return provider
    return name if name in PROVIDERS and not host else ""


def _way(kin: str, kind: str, model: str) -> str:
    if kin == "openai" and kind == SPEECH:
        # The audio chat models speak through a chat; the others have a path of their own.
        return wire.CHAT_AUDIO if model.startswith("gpt-audio") else wire.SPEECH
    if kin:
        offer = PROVIDERS[kin].offers.get(kind)
        return offer.way if offer else ""
    return COMPATIBLE.get(kind, "")


def _read(settings: Settings) -> Mapping[str, Any]:
    found = settings() if callable(settings) else settings
    return found if isinstance(found, Mapping) else {}


def _route(kind: str, name: str, model: str, key_for: KeyFor) -> Route | None:
    """The route for ``kind`` through ``name``, or ``None`` when it is not signed in."""
    found = key_for(name)
    if found is None:
        return None
    signed = found if isinstance(found, Signed) else Signed(*found)
    key, base_url = signed.key, signed.base_url
    kin = _kin(name, base_url)
    usual = PROVIDERS[kin] if kin else None
    offer = usual.offers.get(kind) if usual else None
    model = model or (offer.model if offer else "")
    way = _way(kin, kind, model)
    if not way:
        raise MediaError(f"{usual.label if usual else name} does not make {_CALLED[kind]} here")
    if not model:
        raise MediaError(
            f"the {SETTING}.{kind} setting names {name} and no model: write it as "
            f'"{name}:<model>", with a model of that endpoint that makes {_CALLED[kind]}'
        )
    address = base_url or (usual.base_url if usual else "")
    if not address:
        raise MediaError(f"{name} has no address to send a request to")
    # Whoever looks up the sign-ins also knows which models the machine's
    # administrator allows: a media model is a model.
    permitted = getattr(key_for, "allowed", None)
    if permitted is not None and not permitted(f"{name}:{model}"):
        raise MediaError(
            f"{name}:{model} is not among the models your administrator allows on this machine"
        )
    return Route(name, way, model, key, address, usual.label if usual else name, signed.auth)


def choices(kind: str, settings: Settings, key_for: KeyFor) -> list[Route]:
    """Everybody who may be asked for ``kind``, the first choice first.

    The one the setting names, and nobody else. With no setting, each provider
    signed in that makes it, in :data:`ORDER`: the next one is asked when the
    one before cannot serve the request. Raises when the setting names
    something that cannot be used, or when nobody signed in can be used and
    one of them says why.
    """
    wanted = _read(settings).get(kind)
    if isinstance(wanted, str) and wanted.strip():
        name, _, model = wanted.strip().partition(":")
        route = _route(kind, name.strip(), model.strip(), key_for)
        if route is None:
            raise MediaError(
                f"the {SETTING}.{kind} setting names {name.strip()}, which is not signed in: "
                f"sign in with /login, or change the setting"
            )
        return [route]
    found: list[Route] = []
    problems: list[MediaError] = []
    for name in ORDER:
        if kind not in PROVIDERS[name].offers:
            continue
        try:
            route = _route(kind, name, "", key_for)
        except MediaError as exc:
            problems.append(exc)
            continue
        if route is not None:
            found.append(route)
    if not found and problems:
        raise problems[0]
    return found


def choose(kind: str, settings: Settings, key_for: KeyFor) -> Route | None:
    """Who makes ``kind``: the setting, else the first provider signed in that can.

    ``None`` when nobody can. Raises when the setting names something that
    cannot be used.
    """
    found = choices(kind, settings, key_for)
    return found[0] if found else None


def missing(kind: str) -> str:
    """What to do when nobody signed in makes ``kind``."""
    who = [PROVIDERS[name].label for name in ORDER if kind in PROVIDERS[name].offers]
    return (
        f"Nobody signed in makes {_CALLED[kind]}. Sign in to {_any_of(who)} with /login, or "
        f"name an endpoint and a model in the {SETTING} setting "
        f'("{SETTING}": {{"{kind}": "name:model"}}).'
    )


def _any_of(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def routes(settings: Settings, key_for: KeyFor) -> dict[str, Route]:
    """The kinds that can be made now, and who makes each."""
    found: dict[str, Route] = {}
    for kind in KINDS:
        with contextlib.suppress(MediaError):
            route = choose(kind, settings, key_for)
            if route is not None:
                found[kind] = route
    return found


def available(settings: Settings, key_for: KeyFor) -> list[str]:
    """One line for each kind: who makes it, or what to sign in to."""
    lines: list[str] = []
    for kind in KINDS:
        try:
            route = choose(kind, settings, key_for)
        except MediaError as exc:
            lines.append(f"{_CALLED[kind].capitalize()}: not available: {exc}.")
            continue
        said = f"made by {route.label}" if route else "not available. " + missing(kind)
        lines.append(f"{_CALLED[kind].capitalize()}: {said}")
    return lines


# ------------------------------------------------------------------- files --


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
        return str(saved.relative_to(cwd.resolve()))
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


# ------------------------------------------------------------------- tools --


def make_tools(
    cwd: Callable[[], Path],
    key_for: KeyFor,
    settings: Settings = None,
    *,
    progress: Progress | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    wait: float = VIDEO_WAIT,
) -> list[Tool]:
    """The tools of the kinds somebody signed in can make now.

    ``cwd`` is called for the project folder: a session can move. ``settings``
    is the ``media`` setting, or a function that returns it. ``progress`` is
    told what a video job is doing. ``transport`` replaces the network, for
    tests.
    """
    #: For each kind, who could not serve a request in this session: asked last
    #: from then on, so that each piece does not start with the same refusal.
    later: dict[str, set[str]] = {}

    async def asked(route: Route, kind: str, ask: Ask) -> tuple[Made | None, MediaError | None]:
        """What ``route`` made; or ``None`` and why somebody else may be asked.

        Somebody else may be asked only when its first answer was a refusal to
        serve: after any other answer, a job may be running on its side.
        """
        answers: list[int] = []

        async def heard(response: httpx.Response) -> None:
            answers.append(response.status_code)

        try:
            async with httpx.AsyncClient(
                transport=transport, event_hooks={"response": [heard]}
            ) as client:
                return await wire.make(client, route, kind, ask), None
        except wire.Refused as exc:
            if len(answers) == 1 and exc.elsewhere:
                return None, exc
            raise

    async def generate(
        kind: str, text: str, path: str, ask: Ask, references: list[str] | None = None
    ) -> str:
        folder = Path(cwd())
        key = ""
        #: What each provider said that could not serve the request.
        turned: list[str] = []
        try:
            found = choices(kind, settings, key_for)
            if not found:
                return "Error: " + missing(kind)
            found.sort(key=lambda route: route.name in later.get(kind, ()))
            key = found[0].key
            stem = settle(path, folder, text, kind)
            ask.references = _references(list(references or []), folder)
            route, made, refusal = found[0], None, None
            for route in found:
                key = route.key
                made, refusal = await asked(route, kind, ask)
                if made is not None or route is found[-1]:
                    break
                turned.append(wire.scrub(str(refusal), key).rstrip("."))
                later.setdefault(kind, set()).add(route.name)
            if made is None:
                raise refusal or MediaError(f"{route.who} returned nothing")
            data, what = finish(kind, made, route)
            saved = save(stem, what.ending, data)
        except MediaError as exc:
            said = [*turned, wire.scrub(str(exc), key).rstrip(".")]
            return "Error: " + " ".join(f"{one}." for one in said)
        line = f"Saved {_shown(saved, folder)}: {facts(data, what)}. Made by {route.label}"
        if made.voice:
            line += f" (voice {made.voice})"
        if made.cost is not None:
            line += f". {route.who} charged ${made.cost:.4f}".rstrip("0").rstrip(".")
        line += "."
        if turned:
            line += (
                f" Before that, {'. '.join(turned)}. The {SETTING} setting can name who to "
                f'ask first ("{SETTING}": {{"{kind}": "{route.name}"}}).'
            )
        return line

    def said(text: str, most: int, what: str) -> str | None:
        """Why ``text`` cannot be sent, or ``None``."""
        if not str(text or "").strip():
            return f"Error: {what} is empty."
        if len(text) > most:
            return f"Error: {what} is {len(text):,} characters, and at most {most:,} are sent."
        return None

    async def generate_image(
        prompt: str,
        path: str = "",
        size: str = "",
        references: list[str] = [],  # noqa: B006 - read, never changed
    ) -> str:
        """Make a picture from a description and save it as a file in the project.

        A media model of a provider the user is signed in to makes it, and the
        user's account is billed for it. Describe what the picture shows, its
        style and any text in it. To change or combine existing pictures, name
        them as references and say what to do with them. Look at the result
        with the read tool when you need to check it.

        Args:
            prompt: What the picture shows.
            path: Where to save it, inside the project. Left out, a name is
                made from the prompt under generated/. An existing file is
                never replaced.
            size: 1024x1024, an aspect ratio like 16:9, or square, landscape,
                portrait. Left out, the provider decides.
            references: Up to four picture files to edit or to draw on.
        """
        if problem := said(prompt, MAX_PROMPT_CHARS, "the prompt"):
            return problem
        try:
            wanted = wire.shape(size)
        except MediaError as exc:
            return f"Error: {exc}."
        return await generate(IMAGE, prompt, path, Ask(prompt.strip(), wanted), references)

    async def generate_speech(text: str, path: str = "", voice: str = "") -> str:
        """Have a text spoken aloud and save the audio as a file in the project.

        A speech model of a provider the user is signed in to speaks it, and
        the user's account is billed for it. The text is spoken as written.

        Args:
            text: The words to speak.
            path: Where to save it, inside the project. Left out, a name is
                made from the text under generated/. An existing file is never
                replaced, and the file's ending is the format that came back.
            voice: A voice of the provider. Left out, its usual one.
        """
        if problem := said(text, MAX_SPEECH_CHARS, "the text"):
            return problem
        wanted = Path(str(path or "")).suffix.lower().lstrip(".")
        ask = Ask(text.strip(), voice=str(voice or "").strip(), format=wanted)
        return await generate(SPEECH, text, path, ask)

    async def generate_video(prompt: str, path: str = "", seconds: int = 0, size: str = "") -> str:
        """Make a short video from a description and save it as a file in the project.

        A video model of a provider the user is signed in to makes it. It takes
        minutes and costs far more than a picture, by the second: keep it
        short, and make one only when the user wants a video.

        Args:
            prompt: What happens in the video: the subject, the motion, the
                camera, the sound.
            path: Where to save it, inside the project. Left out, a name is
                made from the prompt under generated/. An existing file is
                never replaced.
            seconds: Its length. Left out, 5 seconds. Each model has lengths it
                accepts, and says so when another is asked for.
            size: A resolution like 720p, an aspect ratio like 16:9, or
                1280x720. Left out, the provider decides.
        """
        if problem := said(prompt, MAX_PROMPT_CHARS, "the prompt"):
            return problem
        length: Any = seconds
        if isinstance(length, float) and length.is_integer():
            # A model writes 5.0 as readily as 5.
            length = int(length)
        if (
            isinstance(length, bool)
            or not isinstance(length, int)
            or not 0 <= length <= MOST_SECONDS
        ):
            return f"Error: seconds is {seconds!r}: a whole number up to {MOST_SECONDS}."
        try:
            wanted = wire.shape(size)
        except MediaError as exc:
            return f"Error: {exc}."
        context = current_tool_context()
        call_id = getattr(context, "tool_call_id", None) or NAMES[VIDEO]
        ticks = 0

        async def tell(text: str) -> None:
            nonlocal ticks
            ticks += 1
            with contextlib.suppress(Exception):
                report_progress(float(ticks), None, text)
            if progress is not None:
                await progress(call_id, text)

        ask = Ask(prompt.strip(), wanted, length or VIDEO_SECONDS, progress=tell, wait=wait)
        return await generate(VIDEO, prompt, path, ask)

    made_by: dict[str, Callable[..., Awaitable[str]]] = {
        IMAGE: generate_image,
        SPEECH: generate_speech,
        VIDEO: generate_video,
    }
    can = routes(settings, key_for)
    return [
        tool(name=NAMES[kind], emits_progress=kind == VIDEO)(made_by[kind])
        for kind in KINDS
        if kind in can
    ]
