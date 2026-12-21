# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Speech: the speech endpoint, and a chat model that answers aloud."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from locus_code.engine.media_wire.base import (
    POLL_SECONDS,
    READ_ALOUD,
    SPEECH_SECONDS,
    MediaError,
    Route,
)
from locus_code.engine.media_wire.calls import _bearer, _call, _cost, _decoded, _host, _json
from locus_code.engine.media_wire.sizes import Ask, Made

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
