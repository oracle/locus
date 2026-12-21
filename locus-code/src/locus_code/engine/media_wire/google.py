# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Google: pictures, speech and video through its interactions API."""

from __future__ import annotations

import asyncio
import base64
import contextlib
from typing import Any
from urllib.parse import quote

import httpx

from locus_code.engine.media_wire.base import (
    GOOGLE_REVISION,
    IMAGE_SECONDS,
    POLL_SECONDS,
    SPEECH_SECONDS,
    SUBMIT_SECONDS,
    MediaError,
    Route,
)
from locus_code.engine.media_wire.calls import _call, _decoded, _download, _json, _Pace, _tell
from locus_code.engine.media_wire.sizes import Ask, Made
from locus_code.engine.media_wire.video import _ENDED_BADLY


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
