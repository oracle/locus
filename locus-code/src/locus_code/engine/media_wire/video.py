# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Video from OpenRouter: asked for, waited for, fetched."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from locus_code.engine.media_wire.base import POLL_SECONDS, SUBMIT_SECONDS, MediaError, Route
from locus_code.engine.media_wire.calls import (
    _bearer,
    _call,
    _cost,
    _download,
    _json,
    _Pace,
    _tell,
    same_site,
)
from locus_code.engine.media_wire.sizes import Ask, Made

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
