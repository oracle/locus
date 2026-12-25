# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a server with no API key checks, so that only this machine can use it.

``AgentServer`` and ``A2AServer`` can run with no key, for work on one
machine. Nothing then tells one caller from another, so the application
answers a request only when all of this holds:

- **The caller is on this machine.** Its address is a loopback address.
- **The request was meant for this machine.** The ``Host`` header names
  ``localhost`` or a loopback address.
- **A browser sent it from a local page, if a browser sent it.** An ``Origin``
  header, when there is one, is a loopback origin, and the browser does not
  mark the request as coming from another site.

The second and third rules exist because a web page from any site, open in a
browser on this machine, also calls from a loopback address. A browser always
names the host a page addressed and the origin a request came from, and a
page cannot change either, so those two headers tell such a request apart.

A server with a key needs none of this: a request must carry the key, and a
page from another site cannot attach it. ``allow_unauthenticated=True`` also
turns these checks off: it says a proxy in front authenticates callers, and
behind a proxy neither the address nor the ``Host`` is a loopback one.

:class:`LocalOnlyMiddleware` applies the rules to HTTP requests and to
WebSocket handshakes alike. :func:`is_json_media_type` is the separate rule
for routes that read a raw body: the body is parsed only when the request
declares a JSON media type.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Awaitable, Callable, Iterable, Mapping, MutableMapping
from typing import Any
from urllib.parse import urlsplit


_Address = ipaddress.IPv4Address | ipaddress.IPv6Address
_Scope = MutableMapping[str, Any]
_Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
_Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]

#: What a browser sends in ``Sec-Fetch-Site`` for a request a page of another
#: site started.
_CROSS_SITE = "cross-site"


def _address(text: str) -> _Address | None:
    """``text`` as an IP address, or ``None`` when it is not one."""
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def _is_loopback(address: _Address) -> bool:
    """Whether an address is loopback, counting IPv4 loopback written as IPv6."""
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        return bool(mapped.is_loopback)
    return bool(address.is_loopback)


def is_loopback_name(host: str) -> bool:
    """Whether ``host`` is ``localhost`` or a loopback IP address."""
    name = host.strip().lower()
    if name == "localhost":
        return True
    address = _address(name)
    return address is not None and _is_loopback(address)


def host_of(authority: str) -> str:
    """The host in a ``Host`` header value, without the port, lower-cased.

    ``localhost:8000`` gives ``localhost``; ``[::1]:8000`` gives ``::1``. A
    value that is not ``host`` or ``host:port`` is returned whole, so it
    matches no loopback name.
    """
    text = authority.strip().lower()
    if text.startswith("["):
        end = text.find("]")
        rest = text[end + 1 :] if end > 0 else ""
        if end > 0 and (rest == "" or (rest.startswith(":") and rest[1:].isdigit())):
            return text[1:end]
        return text
    host, colon, port = text.partition(":")
    if colon and port.isdigit():
        return host
    return text


def is_json_media_type(content_type: str | None) -> bool:
    """Whether a ``Content-Type`` value declares JSON.

    ``application/json`` and the ``application/*+json`` types count
    (``application/a2a+json`` is the A2A one). Parameters such as
    ``; charset=utf-8`` are ignored. No header is not JSON.
    """
    if not content_type:
        return False
    media = content_type.split(";", 1)[0].strip().lower()
    if media == "application/json":
        return True
    return media.startswith("application/") and media.endswith("+json")


def _headers(scope: Mapping[str, Any]) -> dict[str, str]:
    """The scope's headers by lower-cased name; the first value of a repeated one."""
    found: dict[str, str] = {}
    for name, value in scope.get("headers") or ():
        found.setdefault(name.decode("latin-1").lower(), value.decode("latin-1"))
    return found


def _addressed_in_process(scope: Mapping[str, Any]) -> str | None:
    """The name an in-process caller addressed the application by, if it used one.

    A network server fills the scope's ``server`` entry from its listening
    socket: an IP address, or a socket path. Only a caller inside this
    process (a test client) puts a host *name* there, taken from the URL it
    was given, and its ``Host`` header says the same. A request from the
    network cannot set this entry.
    """
    server = scope.get("server")
    if not server:
        return None
    name = str(server[0]).strip().lower()
    if not name or "/" in name or _address(name) is not None:
        return None
    return name


def local_refusal(scope: Mapping[str, Any]) -> str | None:
    """Why a keyless server must refuse this request; ``None`` when it may answer.

    ``scope`` is the ASGI scope of an HTTP request or a WebSocket handshake.
    """
    client = scope.get("client")
    if client:
        peer = _address(str(client[0]))
        # A caller with no network address reached the application in
        # process or over a local socket; only a network address is judged.
        if peer is not None and not _is_loopback(peer):
            return "the caller is not on this machine"

    headers = _headers(scope)
    host = headers.get("host")
    if host is None:
        return "the request has no Host header"
    name = host_of(host)
    if not is_loopback_name(name) and name != _addressed_in_process(scope):
        return f"the Host header {host!r} does not name this machine"

    origin = headers.get("origin")
    if origin is not None:
        origin_host = (urlsplit(origin).hostname or "").lower()
        if not is_loopback_name(origin_host) and origin_host != name:
            return f"the Origin {origin!r} is not a page served from this machine"
    if headers.get("sec-fetch-site", "").strip().lower() == _CROSS_SITE:
        return "the request was started by a page from another site"
    return None


class LocalOnlyMiddleware:
    """ASGI middleware: answer only requests :func:`local_refusal` lets through.

    A refused HTTP request gets ``403`` with the reason; a refused WebSocket
    handshake is closed before it is accepted.

    Args:
        app: The application to guard.
        server: The server's name, for the refusal message.
        key_env: The environment variable that gives the server a key.
        exempt: Paths answered without the checks (a health probe).
    """

    def __init__(
        self,
        app: Callable[[_Scope, _Receive, _Send], Awaitable[None]],
        *,
        server: str = "This server",
        key_env: str = "",
        exempt: Iterable[str] = (),
    ) -> None:
        self._app = app
        self._server = server
        self._key_env = key_env
        self._exempt = frozenset(exempt)

    def _message(self, reason: str) -> str:
        how = f"Set {self._key_env} or pass api_key=" if self._key_env else "Pass api_key="
        return (
            f"{self._server} has no API key, so it answers callers on this machine "
            f"only: {reason}. {how} to serve other callers."
        )

    async def __call__(self, scope: _Scope, receive: _Receive, send: _Send) -> None:
        if scope.get("type") not in ("http", "websocket") or scope.get("path") in self._exempt:
            await self._app(scope, receive, send)
            return
        reason = local_refusal(scope)
        if reason is None:
            await self._app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # Policy violation: the handshake is refused before it is accepted.
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps({"detail": self._message(reason)}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = [
    "LocalOnlyMiddleware",
    "host_of",
    "is_json_media_type",
    "is_loopback_name",
    "local_refusal",
]
