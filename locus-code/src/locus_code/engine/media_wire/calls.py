# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One HTTP call to a provider: sent, its failure put in words, and what it returns downloaded."""

from __future__ import annotations

import base64
import binascii
import contextlib
import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from locus_code.engine.media_wire.base import (
    DOWNLOAD_SECONDS,
    GOOGLE,
    MAX_BYTES,
    MAX_REDIRECTS,
    POLL_FIRST,
    POLL_MOST,
    WITHHELD,
    MediaError,
    Refused,
    Route,
    clock,
    sleep,
)
from locus_code.engine.media_wire.sizes import Ask, Made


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
