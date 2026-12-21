# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures from the OpenAI and OpenRouter image endpoints."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from locus_code.engine.media_wire.base import IMAGE_SECONDS, MediaError, Route
from locus_code.engine.media_wire.calls import _bearer, _call, _cost, _decoded, _download, _json
from locus_code.engine.media_wire.sizes import Ask, Made, Shape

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
