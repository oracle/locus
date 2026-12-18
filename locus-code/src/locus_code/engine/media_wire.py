# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a provider is sent to make a picture, a clip of speech or a video.

One function per wire shape, each over ``httpx``: the request a provider's
own reference describes, and what is read out of its answer. Nothing here
knows where a file is saved or which provider a session uses; that is
``media.py``.

The shapes were read from the providers' references on 2026-12-18:

- OpenAI: ``POST /images/generations`` and ``/images/edits`` (base64 in
  ``data[0].b64_json``), ``POST /audio/speech`` (the audio as the body), and
  speech from an audio chat model (``POST /chat/completions`` with
  ``modalities`` and ``audio``). Its Videos API was shut down on 2026-09-24.
- OpenRouter: ``POST /images``, ``POST /audio/speech`` (raw PCM unless a
  format is named, and which formats exist depends on the model), and video
  as a job: ``POST /videos``, then the ``polling_url`` until it has ended.
- Google Gemini: the Interactions API (``POST /interactions``) for all three,
  with the result in the ``steps`` of the answer; a video runs in the
  background and is polled.

A key travels in a header and never in an address, and it is sent only to
the provider's own site: its host, or a host under it. An address a
provider's answer names is followed without the key when it leads anywhere
else, and not at all when it is written as this machine or a private network
and the provider is not there itself.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import ipaddress
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

#: The wire shapes.
OPENAI_IMAGES = "openai-images"
OPENROUTER_IMAGES = "openrouter-images"
SPEECH = "speech"
CHAT_AUDIO = "chat-audio"
OPENROUTER_VIDEOS = "openrouter-videos"
GOOGLE = "google-interactions"

GOOGLE_REVISION = "2026-05-20"

#: How long one request may take, in seconds.
IMAGE_SECONDS = 300.0
SPEECH_SECONDS = 180.0
SUBMIT_SECONDS = 120.0
POLL_SECONDS = 60.0
DOWNLOAD_SECONDS = 300.0
#: The pause between two looks at a running job: the first, and the longest.
POLL_FIRST = 3.0
POLL_MOST = 10.0
#: Nothing larger than this is taken from a provider.
MAX_BYTES = 300 * 1024 * 1024
MAX_REDIRECTS = 5

WITHHELD = "[key withheld]"
READ_ALOUD = (
    "Read the user's text aloud exactly as written, in the language it is written in. "
    "Add nothing, leave nothing out, and do not answer it."
)

#: Set by tests: how a pause is taken, and what time it is.
sleep = asyncio.sleep
clock = time.monotonic

Progress = Callable[[str], Awaitable[None]]


class MediaError(Exception):
    """Nothing was made; the message says why, in plain words and without a key."""


#: Words of a refusal that is about what was asked for, and not about who was asked.
_ABOUT_THE_REQUEST = re.compile(
    r"safety|moderat|content[ _-]?(?:polic|filter|manage)|usage[ _-]?polic|blocked|violat"
    r"|flagged|harmful|sensitive|inappropriate|responsible ai|not allowed|prohibited",
    re.IGNORECASE,
)


class Refused(MediaError):
    """The provider answered the request with an error status."""

    def __init__(self, text: str, status: int = 0, said: str = "") -> None:
        super().__init__(text)
        self.status = status
        #: The provider's own words, without the key.
        self.said = said

    @property
    def elsewhere(self) -> bool:
        """Whether the same request may go to somebody else.

        When this provider cannot serve it: the sign-in, the credit, the model
        or the region. Not when it turned down what was asked for, because
        another provider is not a way around that; and not when it failed on
        its side or ran out of time, because it may have made something.
        """
        if not 400 <= self.status < 500 or self.status == 408:
            return False
        return not _ABOUT_THE_REQUEST.search(self.said)


@dataclass(frozen=True)
class Route:
    """Where a request goes: one provider, one model, and the key for it."""

    #: The name the provider is signed in under: the prefix of ``label``.
    name: str
    way: str
    model: str
    key: str = field(repr=False)
    base_url: str
    #: The provider's own name, for messages.
    said: str = ""
    #: What signs a request where a key in a header does not: Oracle Cloud.
    auth: httpx.Auth | None = field(default=None, repr=False, compare=False)

    @property
    def label(self) -> str:
        return f"{self.name}:{self.model}"

    @property
    def who(self) -> str:
        return self.said or self.name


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


# ------------------------------------------------------------------- sizes --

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


# ------------------------------------------------------------------- calls --


def scrub(text: str, key: str) -> str:
    """``text`` without ``key``."""
    return text.replace(key, WITHHELD) if key and key in text else text


def _said(response: httpx.Response) -> str:
    """What a provider's error answer says, in its own words."""
    try:
        body = response.json()
    except ValueError:
        return " ".join(response.text.split())[:300]
    found: list[str] = []
    if isinstance(body, list) and body and isinstance(body[0], dict):
        # Google wraps its error in a list on some paths.
        body = body[0]
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            found += [str(error.get(k)) for k in ("message", "status") if error.get(k)]
        elif isinstance(error, str):
            found.append(error)
        for key in ("message", "detail"):
            if isinstance(body.get(key), str):
                found.append(body[key])
        for entry in body.get("errors") or []:
            if isinstance(entry, dict) and entry.get("message"):
                found.append(str(entry["message"]))
    return " ".join(" ".join(found).split())[:400] or " ".join(response.text.split())[:300]


def _refused(route: Route, response: httpx.Response) -> Refused:
    status = response.status_code
    said = scrub(_said(response), route.key)
    if status in (401, 403):
        lead = f"{route.who} did not accept the sign-in (HTTP {status})"
    elif status == 402:
        lead = f"{route.who} says the account has no credit for this (HTTP 402)"
    elif status == 404:
        lead = f"{route.who} has nothing at that address or no model {route.model!r} (HTTP 404)"
    elif status == 429:
        lead = f"{route.who} is limiting requests or the quota is used up (HTTP 429)"
    else:
        lead = f"{route.who} refused the request (HTTP {status})"
    return Refused(f"{lead}: {said}" if said else lead, status, said)


def _unreached(route: Route, exc: Exception, seconds: float) -> MediaError:
    if isinstance(exc, httpx.TimeoutException):
        return MediaError(f"{route.who} did not answer within {seconds:.0f} seconds")
    return MediaError(f"{route.who} could not be reached ({type(exc).__name__})")


def _bearer(route: Route) -> dict[str, str]:
    if route.auth is not None or not route.key:
        return {}
    return {"Authorization": f"Bearer {route.key}"}


_PORTS = {"http": 80, "https": 443}


def _host(url: str) -> tuple[str, str, int | None]:
    """The scheme, the host and the port of ``url``; an empty host when it has none."""
    try:
        parts = urlsplit(url)
        port = parts.port or _PORTS.get(parts.scheme)
    except ValueError:
        return "", "", None
    return parts.scheme, (parts.hostname or "").rstrip("."), port


def same_site(url: str, base_url: str) -> bool:
    """Whether ``url`` is on the provider's own site, so that the key may go with it.

    The provider's host, or a host under it: the regional host of the same
    service (``eu.openrouter.ai`` under ``openrouter.ai``). A host beside it
    under a shared parent is somebody else's: ``storage.googleapis.com`` holds
    anybody's files, and ``generativelanguage.googleapis.com`` is the API.
    """
    scheme, theirs, port = _host(url)
    own_scheme, mine, own_port = _host(base_url)
    if not theirs or not mine or scheme not in _PORTS or scheme != own_scheme:
        return False
    if port != own_port:
        return False
    return theirs == mine or theirs.endswith("." + mine)


_NUMERIC = re.compile(r"^(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+))*$")


def inward(host: str) -> bool:
    """Whether ``host``, as written, is this machine or a private network.

    A name is taken at its word: what it resolves to is not looked up.
    """
    host = host.strip("[]").rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # 2130706433 and 0x7f.1 are addresses to a resolver, and never a media host.
        return bool(_NUMERIC.match(host))
    mapped = getattr(address, "ipv4_mapped", None)
    return not (mapped or address).is_global


async def _call(
    client: httpx.AsyncClient,
    route: Route,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    seconds: float,
    **sent: Any,
) -> httpx.Response:
    try:
        response = await client.request(
            method, url, headers=headers, timeout=seconds, auth=route.auth, **sent
        )
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise _unreached(route, exc, seconds) from None
    if response.status_code >= 400:
        raise _refused(route, response)
    if response.status_code >= 300:
        # Not followed: the key would go wherever the answer points.
        raise MediaError(
            f"{route.who} sent the request on to another address "
            f"(HTTP {response.status_code}), and it was not followed"
        )
    return response


def _json(route: Route, response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise MediaError(f"{route.who} answered with something that is not JSON")
    return body


def _decoded(route: Route, text: Any) -> bytes:
    if not isinstance(text, str) or not text:
        raise MediaError(f"{route.who} returned no data")
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1]
    try:
        return base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError):
        raise MediaError(f"{route.who} returned data that cannot be read") from None


async def _download(client: httpx.AsyncClient, route: Route, url: str) -> Made:
    """What is at ``url``. The key goes along only to the provider's own site.

    A redirect is followed here and not by the client, so that each address
    on the way is looked at before the key is sent to it.
    """
    got = bytearray()
    home = _host(route.base_url)[1]
    try:
        for _ in range(MAX_REDIRECTS + 1):
            scheme, host, _port = _host(url)
            if scheme not in _PORTS or not host:
                raise MediaError(f"{route.who} named a download address that cannot be fetched")
            if inward(host) and not inward(home):
                # A provider on this machine may name this machine; no other may.
                raise MediaError(
                    f"{route.who} named a download address on this machine or a private "
                    "network, and it was not fetched"
                )
            ours = same_site(url, route.base_url)
            async with client.stream(
                "GET",
                url,
                headers=_auth(route) if ours else {},
                auth=route.auth if ours else None,
                timeout=DOWNLOAD_SECONDS,
                follow_redirects=False,
            ) as response:
                moved = response.headers.get("location", "")
                if response.status_code in (301, 302, 303, 307, 308) and moved:
                    url = str(response.url.join(moved))
                    continue
                if response.status_code >= 400:
                    await response.aread()
                    raise _refused(route, response)
                async for piece in response.aiter_bytes():
                    got += piece
                    if len(got) > MAX_BYTES:
                        raise MediaError(f"what {route.who} made is over {MAX_BYTES >> 20} MB")
                return Made(bytes(got), response.headers.get("content-type", ""))
    except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as exc:
        raise _unreached(route, exc, DOWNLOAD_SECONDS) from None
    raise MediaError(f"{route.who} sent the download from one address to the next without end")


def _auth(route: Route) -> dict[str, str]:
    if route.way == GOOGLE:
        return {"x-goog-api-key": route.key}
    return _bearer(route)


def _cost(body: dict[str, Any]) -> float | None:
    usage = body.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else None


class _Pace:
    """The pauses between looks at a job, and the end of the patience for it."""

    def __init__(self, route: Route, wait: float) -> None:
        self._route = route
        self._wait = wait
        self._began = clock()
        self._pause = POLL_FIRST

    @property
    def waited(self) -> float:
        return clock() - self._began

    async def rest(self) -> None:
        if self.waited >= self._wait:
            raise MediaError(
                f"{self._route.who} had not finished the video after {self._wait:.0f} seconds. "
                "It may still finish there; nothing was saved here"
            )
        await sleep(self._pause)
        self._pause = min(POLL_MOST, self._pause * 1.5)


async def _tell(ask: Ask, text: str) -> None:
    if ask.progress is not None:
        with contextlib.suppress(Exception):
            await ask.progress(text)


# ---------------------------------------------------------------- pictures --

_OPENAI_SIZES = {"1:1": "1024x1024", "wide": "1536x1024", "tall": "1024x1536"}


def _openai_size(wanted: Shape) -> str:
    if wanted.pixels:
        return wanted.pixels
    if not wanted.ratio:
        return ""
    across, down = (int(n) for n in wanted.ratio.split(":"))
    return _OPENAI_SIZES["1:1" if across == down else "wide" if across > down else "tall"]


async def _first_image(client: httpx.AsyncClient, route: Route, body: dict[str, Any]) -> Made:
    items = body.get("data")
    item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
    cost = _cost(body)
    if item.get("b64_json"):
        return Made(_decoded(route, item["b64_json"]), str(item.get("media_type") or ""), cost)
    if isinstance(item.get("url"), str) and item["url"]:
        made = await _download(client, route, item["url"])
        made.cost = cost
        return made
    raise MediaError(f"{route.who} returned no picture")


async def openai_image(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """``/images/generations``, or ``/images/edits`` when there are reference pictures."""
    fields: dict[str, Any] = {"model": route.model, "prompt": ask.text}
    if size := _openai_size(ask.shape):
        fields["size"] = size
    base = route.base_url.rstrip("/")
    if ask.references:
        files = [
            ("image[]", (f"reference-{n}.{_suffix(mime)}", data, mime))
            for n, (data, mime) in enumerate(ask.references, 1)
        ]
        response = await _call(
            client,
            route,
            "POST",
            f"{base}/images/edits",
            headers=_bearer(route),
            seconds=IMAGE_SECONDS,
            data=fields,
            files=files,
        )
    else:
        response = await _call(
            client,
            route,
            "POST",
            f"{base}/images/generations",
            headers=_bearer(route),
            seconds=IMAGE_SECONDS,
            json=fields,
        )
    return await _first_image(client, route, _json(route, response))


def _suffix(mime: str) -> str:
    return {"image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}.get(mime, "png")


def _data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


async def openrouter_image(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """OpenRouter's ``/images``."""
    body: dict[str, Any] = {"model": route.model, "prompt": ask.text}
    if ask.shape.pixels:
        body["size"] = ask.shape.pixels
    else:
        if ask.shape.ratio:
            body["aspect_ratio"] = ask.shape.ratio
        if ask.shape.tier.endswith("K"):
            body["resolution"] = ask.shape.tier
    if ask.references:
        body["input_references"] = [
            {"type": "image_url", "image_url": {"url": _data_url(data, mime)}}
            for data, mime in ask.references
        ]
    response = await _call(
        client,
        route,
        "POST",
        f"{route.base_url.rstrip('/')}/images",
        headers=_bearer(route),
        seconds=IMAGE_SECONDS,
        json=body,
    )
    return await _first_image(client, route, _json(route, response))


# ------------------------------------------------------------------ speech --

SPEECH_FORMATS = ("mp3", "wav", "opus", "aac", "flac")
#: The voice used when none is named, by the start of the model's name.
_VOICES = (
    ("google/", "Kore"),
    ("gemini", "Kore"),
    ("openai", "alloy"),
    ("gpt-", "alloy"),
    ("tts-", "alloy"),
    ("hexgrad/", "af_heart"),
)


def _is(route: Route, host: str) -> bool:
    mine = _host(route.base_url)[1]
    return mine == host or mine.endswith("." + host)


def _usual_voice(model: str) -> str:
    return next((voice for start, voice in _VOICES if model.lower().startswith(start)), "")


async def _openrouter_voice(client: httpx.AsyncClient, route: Route) -> str:
    """A voice the model has: the usual one when it is among them, else its first."""
    usual = _usual_voice(route.model)
    url = f"{route.base_url.rstrip('/')}/audio/speech/models/{quote(route.model, safe='/')}"
    try:
        # The list of models is public: no key goes with the question.
        response = await client.get(url, timeout=POLL_SECONDS)
        body = response.json() if response.status_code == 200 else {}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return usual
    found: list[str] = []
    for output in body.get("output_modalities") or [] if isinstance(body, dict) else []:
        named = (output.get("supported_parameters") or {}) if isinstance(output, dict) else {}
        voices = (named.get("voice") or {}).get("values") if isinstance(named, dict) else None
        if isinstance(voices, list):
            found += [str(v) for v in voices]
    if not found or usual in found:
        return usual
    return found[0]


async def speech(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """``/audio/speech``: the audio is the body of the answer."""
    body: dict[str, Any] = {"model": route.model, "input": ask.text}
    voice = ask.voice
    if _is(route, "openrouter.ai"):
        # Which formats exist depends on the model; raw PCM, the default, they all have.
        voice = voice or await _openrouter_voice(client, route)
    else:
        body["response_format"] = ask.format if ask.format in SPEECH_FORMATS else "mp3"
        voice = voice or _usual_voice(route.model)
    if voice:
        body["voice"] = voice
    response = await _call(
        client,
        route,
        "POST",
        f"{route.base_url.rstrip('/')}/audio/speech",
        headers=_bearer(route),
        seconds=SPEECH_SECONDS,
        json=body,
    )
    mime = response.headers.get("content-type", "")
    if mime.startswith("application/json"):
        raise MediaError(f"{route.who} returned no audio")
    return Made(response.content, mime, None, voice)


async def chat_audio(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """Speech from an audio chat model: it is told to read the text aloud as written."""
    voice = ask.voice or "alloy"
    body = {
        "model": route.model,
        "modalities": ["text", "audio"],
        "audio": {"voice": voice, "format": "mp3" if ask.format == "mp3" else "wav"},
        "messages": [
            {"role": "system", "content": READ_ALOUD},
            {"role": "user", "content": ask.text},
        ],
    }
    response = await _call(
        client,
        route,
        "POST",
        f"{route.base_url.rstrip('/')}/chat/completions",
        headers=_bearer(route),
        seconds=SPEECH_SECONDS,
        json=body,
    )
    answer = _json(route, response)
    choices = answer.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    audio = message.get("audio") if isinstance(message, dict) else None
    if not isinstance(audio, dict) or not audio.get("data"):
        said = message.get("refusal") or message.get("content") if isinstance(message, dict) else ""
        raise MediaError(
            f"{route.who} returned no audio"
            + (f": {' '.join(str(said).split())[:200]}" if said else "")
        )
    return Made(_decoded(route, audio["data"]), "", _cost(answer), voice)


# ------------------------------------------------------------------- video --

_ENDED_BADLY = ("failed", "cancelled", "canceled", "expired")


async def openrouter_video(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """OpenRouter's video jobs: submit, look until it has ended, download."""
    base = route.base_url.rstrip("/")
    body: dict[str, Any] = {"model": route.model, "prompt": ask.text}
    if ask.seconds:
        body["duration"] = ask.seconds
    if ask.shape.pixels:
        body["size"] = ask.shape.pixels
    else:
        if ask.shape.tier:
            body["resolution"] = ask.shape.tier
        if ask.shape.ratio:
            body["aspect_ratio"] = ask.shape.ratio
    response = await _call(
        client,
        route,
        "POST",
        f"{base}/videos",
        headers=_bearer(route),
        seconds=SUBMIT_SECONDS,
        json=body,
    )
    job = _json(route, response)
    job_id = str(job.get("id") or "")
    if not job_id:
        raise MediaError(f"{route.who} accepted the request and named no job")
    named = job.get("polling_url")
    # The regional host the job runs on, when the answer names one of the provider's.
    own = f"{base}/videos/{quote(job_id, safe='')}"
    poll = named if isinstance(named, str) and same_site(named, base) else own
    pace = _Pace(route, ask.wait)
    while True:
        status = str(job.get("status") or "")
        if status == "completed":
            break
        if status in _ENDED_BADLY:
            why = " ".join(str(job.get("error") or "").split())[:300]
            raise MediaError(
                f"{route.who} did not make the video: it {status}" + (f": {why}" if why else "")
            )
        detail = str(job.get("status_detail") or status or "waiting").replace("_", " ")
        done = job.get("progress")
        percent = (
            f", {done:.0f}%" if isinstance(done, int | float) and not isinstance(done, bool) else ""
        )
        await _tell(ask, f"{detail}{percent} ({pace.waited:.0f} s)")
        await pace.rest()
        looked = await _call(
            client, route, "GET", poll, headers=_bearer(route), seconds=POLL_SECONDS
        )
        job = _json(route, looked)
    await _tell(ask, "downloading")
    made = await _download(client, route, _video_address(job, base, job_id))
    made.cost = _cost(job)
    return made


def _video_address(job: dict[str, Any], base: str, job_id: str) -> str:
    for key in ("unsigned_urls", "urls"):
        found = job.get(key)
        if isinstance(found, list) and found and isinstance(found[0], str) and found[0]:
            return found[0]
    return f"{base}/videos/{quote(job_id, safe='')}/content?index=0"


# ------------------------------------------------------------------ Google --


def google_root(base_url: str) -> str:
    """The Gemini API's own address, from the OpenAI-compatible one a sign-in holds."""
    root = base_url.rstrip("/")
    return root[: -len("/openai")] if root.endswith("/openai") else root


def _google_headers(route: Route) -> dict[str, str]:
    return {"x-goog-api-key": route.key, "Api-Revision": GOOGLE_REVISION}


def _google_part(route: Route, body: dict[str, Any], kind: str) -> dict[str, Any]:
    """The last piece of ``kind`` the model put out."""
    found: dict[str, Any] | None = None
    for step in body.get("steps") or []:
        if not isinstance(step, dict) or step.get("type") != "model_output":
            continue
        for part in step.get("content") or []:
            if isinstance(part, dict) and part.get("type") == kind:
                found = part
    if found is None:
        why = _google_errors(body)
        raise MediaError(f"{route.who} returned no {kind}" + (f": {why}" if why else ""))
    return found


def _google_errors(body: dict[str, Any]) -> str:
    said: list[str] = []
    for entry in body.get("errors") or []:
        if isinstance(entry, dict):
            said += [str(entry[k]) for k in ("code", "message") if entry.get(k)]
        elif isinstance(entry, str):
            said.append(entry)
    error = body.get("error")
    if isinstance(error, dict) and error.get("message"):
        said.append(str(error["message"]))
    return " ".join(" ".join(said).split())[:300]


async def _interact(
    client: httpx.AsyncClient, route: Route, body: dict[str, Any], seconds: float
) -> dict[str, Any]:
    response = await _call(
        client,
        route,
        "POST",
        f"{google_root(route.base_url)}/interactions",
        headers=_google_headers(route),
        seconds=seconds,
        json=body,
    )
    return _json(route, response)


async def google_image(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    parts: list[dict[str, Any]] = [{"type": "text", "text": ask.text}]
    for data, mime in ask.references:
        parts.append(
            {"type": "image", "mime_type": mime, "data": base64.b64encode(data).decode("ascii")}
        )
    body: dict[str, Any] = {"model": route.model, "input": parts}
    wanted: dict[str, Any] = {}
    if ask.shape.aspect:
        wanted["aspect_ratio"] = ask.shape.aspect
    if ask.shape.tier.endswith("K"):
        wanted["image_size"] = ask.shape.tier
    if wanted:
        body["response_format"] = {"type": "image", **wanted}
    part = _google_part(route, await _interact(client, route, body, IMAGE_SECONDS), "image")
    return Made(_decoded(route, part.get("data")), str(part.get("mime_type") or ""))


async def google_speech(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    voice = ask.voice or "Kore"
    body = {
        "model": route.model,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": ask.text}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }
    part = _google_part(route, await _interact(client, route, body, SPEECH_SECONDS), "audio")
    return Made(_decoded(route, part.get("data")), str(part.get("mime_type") or ""), voice=voice)


async def google_video(client: httpx.AsyncClient, route: Route, ask: Ask) -> Made:
    """A video, made in the background and looked at until it has ended."""
    root = google_root(route.base_url)
    wanted: dict[str, Any] = {"type": "video"}
    if ask.seconds:
        wanted["duration"] = f"{ask.seconds}s"
    if ask.shape.tier:
        wanted["resolution"] = ask.shape.tier.lower()
    if ask.shape.aspect:
        wanted["aspect_ratio"] = ask.shape.aspect
    body: dict[str, Any] = {"model": route.model, "input": ask.text, "background": True}
    if len(wanted) > 1:
        body["response_format"] = wanted
    try:
        job = await _interact(client, route, body, SUBMIT_SECONDS)
    except MediaError as exc:
        if "HTTP 400" not in str(exc) or "background" not in str(exc).lower():
            raise
        # A model that does not run in the background: one long request instead.
        body.pop("background")
        await _tell(ask, "generating")
        job = await _interact(client, route, body, ask.wait)
    job_id = str(job.get("id") or "")
    pace = _Pace(route, ask.wait)
    try:
        while True:
            status = str(job.get("status") or "")
            if status == "completed":
                break
            if status in _ENDED_BADLY or status == "requires_action":
                why = _google_errors(job)
                raise MediaError(
                    f"{route.who} did not make the video: it {status.replace('_', ' ')}"
                    + (f": {why}" if why else "")
                )
            if not job_id:
                raise MediaError(f"{route.who} accepted the request and named no job")
            await _tell(ask, f"{status.replace('_', ' ') or 'waiting'} ({pace.waited:.0f} s)")
            await pace.rest()
            looked = await _call(
                client,
                route,
                "GET",
                f"{root}/interactions/{quote(job_id, safe='')}",
                headers=_google_headers(route),
                seconds=POLL_SECONDS,
            )
            job = _json(route, looked)
    except (asyncio.CancelledError, MediaError):
        if job_id and str(job.get("status") or "") == "in_progress":
            await _google_cancel(client, route, root, job_id)
        raise
    part = _google_part(route, job, "video")
    if part.get("data"):
        return Made(_decoded(route, part["data"]), str(part.get("mime_type") or ""))
    address = part.get("uri")
    if not isinstance(address, str) or not address:
        raise MediaError(f"{route.who} returned no video")
    await _tell(ask, "downloading")
    return await _download(client, route, address)


async def _google_cancel(client: httpx.AsyncClient, route: Route, root: str, job_id: str) -> None:
    """Tell the provider to stop a job nobody waits for any more. Best effort."""

    async def stop() -> None:
        with contextlib.suppress(httpx.HTTPError):
            await client.post(
                f"{root}/interactions/{quote(job_id, safe='')}/cancel",
                headers=_google_headers(route),
                timeout=10.0,
            )

    with contextlib.suppress(asyncio.CancelledError, Exception):
        await asyncio.shield(stop())


# ---------------------------------------------------------------- dispatch --

Maker = Callable[[httpx.AsyncClient, Route, Ask], Awaitable[Made]]

IMAGE, SPEECH_KIND, VIDEO = "image", "speech", "video"

#: What each wire shape can make, and with which function.
MAKERS: dict[tuple[str, str], Maker] = {
    (OPENAI_IMAGES, IMAGE): openai_image,
    (OPENROUTER_IMAGES, IMAGE): openrouter_image,
    (SPEECH, SPEECH_KIND): speech,
    (CHAT_AUDIO, SPEECH_KIND): chat_audio,
    (OPENROUTER_VIDEOS, VIDEO): openrouter_video,
    (GOOGLE, IMAGE): google_image,
    (GOOGLE, SPEECH_KIND): google_speech,
    (GOOGLE, VIDEO): google_video,
}


async def make(client: httpx.AsyncClient, route: Route, kind: str, ask: Ask) -> Made:
    """Have ``route`` make one piece of ``kind``."""
    maker = MAKERS.get((route.way, kind))
    if maker is None:
        raise MediaError(f"{route.who} is not set up here to make {kind}")
    try:
        return await maker(client, route, ask)
    except Refused as exc:
        raise Refused(scrub(str(exc), route.key), exc.status, exc.said) from None
    except MediaError as exc:
        raise MediaError(scrub(str(exc), route.key)) from None
    except Exception as exc:
        # Whatever it was, its words are not passed on: a header is in some of them.
        raise MediaError(f"{route.who} could not be asked ({type(exc).__name__})") from None
