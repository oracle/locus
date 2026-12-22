# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Checking a key: one request to the provider's model list, and what its answer means."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

from locus_code import __version__
from locus_code.engine import connections
from locus_code.engine.connections import (
    API_ANTHROPIC,
)
from locus_code.engine.login.base import (
    _FAMILIES,
    _NOT_CHAT,
    CHECK_SECONDS,
    MAX_MODELS,
    OFFERED_MODELS,
    Checked,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A key is sent to the address the person gave, and to no other."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _fetch(url: str, headers: dict[str, str]) -> tuple[int, Any]:
    opener = urllib.request.build_opener(_NoRedirect)
    # The scheme is http or https: normal_url refuses any other.
    request = urllib.request.Request(
        url, headers={"User-Agent": f"locus-code/{__version__}", **headers}
    )
    try:
        with opener.open(request, timeout=CHECK_SECONDS) as response:
            status = int(response.status)
            body = response.read(4_000_000)
    except urllib.error.HTTPError as exc:
        return int(exc.code), None
    try:
        return status, json.loads(body)
    except (ValueError, RecursionError):
        return status, None


def _model_ids(body: Any) -> tuple[str, ...]:
    """The model ids in a model list, whichever of the usual shapes it has."""
    entries = body
    if isinstance(body, dict):
        entries = body.get("data") if isinstance(body.get("data"), list) else body.get("models")
    if not isinstance(entries, list):
        return ()
    found: list[str] = []
    for entry in entries:
        name = entry.get("id") or entry.get("name") if isinstance(entry, dict) else entry
        if isinstance(name, str) and name and name not in found:
            found.append(name)
    return tuple(found[:MAX_MODELS])


def _unreachable(exc: Exception, url: str) -> str:
    host = urlparse(url).netloc or url
    reason = getattr(exc, "reason", None) or exc
    return f"{host} could not be reached ({str(reason).strip() or type(exc).__name__})"


def check(api: str, base_url: str, key: str) -> Checked:
    """Try ``key`` against the endpoint. Blocking; never raises, never names the key."""
    base = base_url.rstrip("/")
    if api == API_ANTHROPIC:
        url = f"{connections.api_root(api, base)}/v1/models?limit=1000"
        headers = {"anthropic-version": "2023-06-01"}
        if key:
            headers["x-api-key"] = key
    else:
        url = f"{base}/models"
        headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        if urlparse(base).hostname == "openrouter.ai":
            # Its model list is public: the key is what this address answers for.
            status, _ = _fetch(f"{base}/key", headers)
            if status in (401, 403):
                return Checked(False, "the provider did not accept the key")
        status, body = _fetch(url, headers)
    except (OSError, ValueError) as exc:
        return Checked(None, _unreachable(exc, url))
    if status in (401, 403):
        return Checked(False, "the provider did not accept the key")
    if 200 <= status < 300:
        return Checked(True, "", _model_ids(body))
    if 300 <= status < 400:
        return Checked(None, "the address redirects elsewhere, and the key was not sent on")
    return Checked(None, f"the endpoint answered {status} to a request for its model list")


def normal_url(text: str) -> tuple[str, str]:
    """``(url, problem)``: the address as it is stored, or why it cannot be used."""
    url = text.strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return "", "Write the address in full, for example https://gateway.example.com/v1."
    if parsed.username or parsed.password:
        return "", "Leave the key out of the address: it is asked for next."
    return url, ""


def is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def suggested_name(url: str) -> str:
    """A name for a connection to ``url``, from its host."""
    host = (urlparse(url).hostname or "").lower()
    if is_local(url):
        return "local"
    labels = [part for part in host.split(".") if part not in ("api", "www", "gateway")]
    first = re.sub(r"[^a-z0-9_-]", "", labels[0] if labels else "")
    first = first.lstrip("0123456789-_")[:32]
    if not first or connections.valid_name(first) is not None:
        return "gateway"
    if connections.provider(first) is not None:
        # A provider's own word cannot name an endpoint: proposing it would be refused.
        return f"my-{first}"[:32]
    return first


def offered_models(listed: tuple[str, ...]) -> list[str]:
    """A handful of ``listed`` to offer: one of each well-known family, then the first."""
    usable = [m for m in listed if not any(word in m.lower() for word in _NOT_CHAT)]
    chosen: list[str] = []
    for family in _FAMILIES:
        match = next((m for m in usable if family in m.lower() and m not in chosen), None)
        if match:
            chosen.append(match)
    chosen.extend(m for m in usable if m not in chosen)
    return chosen[:OFFERED_MODELS]
