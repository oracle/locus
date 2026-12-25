# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Web-fetch provider protocol + ``httpx`` implementation.

The protocol is one method: ``async fetch(url) -> WebPage``. The default
:class:`HTTPXWebFetcher` implementation uses the ``httpx`` dep that's
already in core, plus a tiny stdlib HTML→text shim so we don't pull in
``html2text`` / ``beautifulsoup`` for the common case.

The default fetcher holds three limits. A name is looked up once, and the
request goes to the address that lookup returned and the guard accepted, on
the first hop and on every redirect. The body is read up to a byte limit,
counted after decompression. One deadline covers the whole fetch.

A host that decides which addresses may be fetched can decide each redirect
too: see ``check_redirect`` on :class:`HTTPXWebFetcher`.
"""

from __future__ import annotations

import asyncio
import html
import inspect
import ipaddress
import re
import zlib
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Protocol, runtime_checkable
from urllib.parse import urlsplit

from locus.providers.types import WebPage


if TYPE_CHECKING:
    import httpx

#: Most body bytes one fetch reads, counted after decompression. A page's text
#: is a small part of its markup, so this is far above the default
#: ``max_chars`` and still a fixed amount of memory.
DEFAULT_MAX_BODY_BYTES = 5 * 1024 * 1024

#: A caller's say on one redirect. It is called with the full address a page
#: redirects to, before that address is looked up or requested, and a false
#: result ends the fetch there. A plain function or a coroutine function.
RedirectCheck = Callable[[str], bool | Awaitable[bool]]


class WebFetchError(Exception):
    """A fetch was refused or stopped — address guard, bad scheme, or a limit.

    Raised by :class:`HTTPXWebFetcher` when a URL's scheme isn't http(s), or
    when its host resolves to a private / link-local / loopback / metadata
    address. It is a *refusal*, surfaced to the model as a tool error — never a
    silent fetch of an internal target.

    Also raised when the fetch is not done within its time, and when the body
    comes in a content encoding the fetcher cannot read up to a limit.
    """


#: Extra IPv4/IPv6 ranges to refuse that Python's ``ipaddress`` category flags
#: don't already cover: CGNAT (100.64/10), IETF benchmarking (198.18/15), and
#: IPv4-mapped IPv6 (``::ffff:0:0/96`` — otherwise ``::ffff:169.254.169.254``
#: would slip past the IPv4 checks). Loopback/private/link-local/reserved/
#: multicast/unspecified are handled by the category properties below.
_EXTRA_BLOCKED_NETS = tuple(
    ipaddress.ip_network(n) for n in ("100.64.0.0/10", "198.18.0.0/15", "::ffff:0:0/96")
)


def _ip_is_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True for any address a server-side fetcher must never reach.

    Covers loopback, RFC-1918 private, link-local (incl. the cloud metadata
    endpoint 169.254.169.254 and fe80::/10), reserved, multicast, unspecified,
    plus the :data:`_EXTRA_BLOCKED_NETS`. An IPv4-mapped IPv6 address is
    unwrapped so ``::ffff:10.0.0.1`` is judged on its IPv4 value.
    """
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or any(ip in net for net in _EXTRA_BLOCKED_NETS)
    )


async def _assert_public_destination(url: str) -> tuple[str, ...]:
    """Refuse ``url`` unless it is http(s) to a host that resolves to only
    public addresses, and return those addresses.

    Called on the initial URL and again on every redirect. The fetch runs in a
    process that may hold credentials, so a URL the model wrote must not reach
    a loopback, private, link-local or metadata address.

    The caller connects to the addresses returned here and does not look the
    name up again: the address that was judged and the address that is used
    are the same one.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise WebFetchError(
            f"web_fetch: scheme {parts.scheme or '(none)'!r} is not allowed — http/https only"
        )
    host = parts.hostname
    if not host:
        raise WebFetchError("web_fetch: URL has no host")
    # A bare IP literal is judged directly (no DNS); a name is fully resolved
    # and refused if ANY address it maps to is internal.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _ip_is_blocked(literal):
            raise WebFetchError(
                f"web_fetch: destination {host} is a blocked address "
                "(private/link-local/loopback/metadata ranges are refused)"
            )
        return (host,)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port)
    except OSError as exc:
        raise WebFetchError(f"web_fetch: cannot resolve host {host!r}") from exc
    addresses: list[str] = []
    for info in infos:
        addr = str(info[4][0])
        if _ip_is_blocked(ipaddress.ip_address(addr)):
            raise WebFetchError(
                f"web_fetch: host {host!r} resolves to a blocked address ({addr}) — "
                "private/link-local/loopback/metadata ranges are refused"
            )
        if addr not in addresses:
            addresses.append(addr)
    if not addresses:
        raise WebFetchError(f"web_fetch: cannot resolve host {host!r}")
    return tuple(addresses)


def _is_address(host: str) -> bool:
    """True when ``host`` is written as an IP address, not a name."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _request_for(client: httpx.AsyncClient, url: str, address: str | None) -> httpx.Request:
    """Build the request for ``url``, addressed to ``address`` when one was validated.

    The validated address goes in the request's URL, so the HTTP client has no
    name left to look up. The page's own name stays in the ``Host`` header
    and, over TLS, in the handshake, so the certificate is still checked
    against the name.
    """
    import httpx

    target = httpx.URL(url)
    if address is None or _is_address(target.host):
        return client.build_request("GET", target)
    extensions = (
        {"sni_hostname": target.raw_host.decode("ascii")} if target.scheme == "https" else {}
    )
    return client.build_request(
        "GET",
        target.copy_with(host=address),
        headers={"Host": target.netloc.decode("ascii")},
        extensions=extensions,
    )


async def _open(client: httpx.AsyncClient, url: str, addresses: tuple[str, ...]) -> httpx.Response:
    """Send the request for ``url`` and return the response with its body unread.

    Each validated address is tried in turn until one accepts a connection.
    With no addresses (the guard is off) the request goes by name.
    """
    import httpx

    candidates: tuple[str | None, ...] = addresses or (None,)
    for address in candidates[:-1]:
        try:
            return await client.send(_request_for(client, url, address), stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            continue
    return await client.send(_request_for(client, url, candidates[-1]), stream=True)


async def _read_body(resp: httpx.Response, limit: int) -> tuple[bytes, bool]:
    """Read at most ``limit`` body bytes and say whether the body went on.

    The bytes are counted after decompression, and decompression itself stops
    at the limit, so a small compressed body cannot become a large one in
    memory. Only encodings that can be bounded this way are read.
    """
    encoding = resp.headers.get("content-encoding", "").strip().lower()
    if encoding in ("", "identity"):
        inflater = None
    elif encoding in ("gzip", "x-gzip", "deflate"):
        # 32 + MAX_WBITS: accept a gzip or a zlib header.
        inflater = zlib.decompressobj(wbits=zlib.MAX_WBITS | 32)
    else:
        raise WebFetchError(
            f"web_fetch: the page came in content encoding {encoding!r}, "
            "which this fetcher does not read"
        )
    # One byte past the limit tells a body that was cut from one that just fits.
    room = limit + 1
    body = bytearray()
    async for chunk in resp.aiter_raw():
        if inflater is None:
            body += chunk[: room - len(body)]
        else:
            pending = chunk
            try:
                while pending and len(body) < room:
                    body += inflater.decompress(pending, room - len(body))
                    pending = inflater.unconsumed_tail
            except zlib.error as exc:
                raise WebFetchError(
                    "web_fetch: the page's compressed body could not be read"
                ) from exc
        if len(body) >= room:
            break
    return bytes(body[:limit]), len(body) > limit


async def _may_follow(check: RedirectCheck, target: str) -> bool:
    """Ask the caller's check about one redirect target."""
    verdict = check(target)
    if inspect.isawaitable(verdict):
        verdict = await verdict
    return bool(verdict)


def _decode(body: bytes, charset: str | None) -> str:
    """Turn body bytes into text with the declared character set, else UTF-8."""
    if charset:
        try:
            return body.decode(charset, errors="replace")
        except LookupError:
            pass
    return body.decode("utf-8", errors="replace")


@runtime_checkable
class BaseWebFetchProvider(Protocol):
    """Protocol every web-fetch provider must implement."""

    async def fetch(
        self,
        url: str,
        *,
        max_chars: int = 50_000,
        keep_html: bool = False,
    ) -> WebPage:
        """Fetch ``url`` and return a normalized :class:`WebPage`.

        Implementations should follow redirects, time out within a
        reasonable budget, and cap the returned ``text`` at ``max_chars``
        to keep it agent-context friendly.

        A provider that follows redirects may also take a keyword-only
        ``check_redirect``, as :meth:`HTTPXWebFetcher.fetch` does, so a host
        can decide each redirect before it is followed.
        """
        ...


class _HTMLToText(HTMLParser):
    """Minimal HTML → plain-text converter.

    Skips the contents of ``<script>`` / ``<style>`` blocks, collapses
    runs of whitespace, and emits one line per block-level element. This
    is sufficient for an agent reading a page; it doesn't preserve layout
    or tables. Production users who need richer extraction should ship
    a custom :class:`BaseWebFetchProvider` that wraps ``trafilatura`` or
    ``html2text``.
    """

    _BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "br",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "section",
            "article",
            "header",
            "footer",
            "main",
            "nav",
            "blockquote",
        }
    )
    _SKIP_TAGS = frozenset({"script", "style", "noscript", "iframe"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._buf: list[str] = []
        self._title: str | None = None
        self._in_title = False
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
            return
        if tag in self._BLOCK_TAGS:
            self._buf.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag == "title":
            self._in_title = False
            return
        if tag in self._BLOCK_TAGS:
            self._buf.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self._title = (self._title or "") + data
            return
        self._buf.append(data)

    def text(self) -> str:
        joined = "".join(self._buf)
        joined = html.unescape(joined)
        joined = re.sub(r"[ \t\r\f\v]+", " ", joined)
        joined = re.sub(r"\n[ \t]+", "\n", joined)
        joined = re.sub(r"\n{3,}", "\n\n", joined)
        return joined.strip()

    def title(self) -> str:
        return (self._title or "").strip()


class HTTPXWebFetcher:
    """Default web-fetch provider using ``httpx`` + a stdlib HTML→text shim.

    Args:
        timeout_seconds: Time allowed for the whole fetch: the name lookup,
            every redirect hop and the body. A fetch that is not done by then
            raises :class:`WebFetchError`. Default 10s.
        user_agent: ``User-Agent`` header. Default ``locus-web-fetch/1.0``.
        follow_redirects: Whether to follow redirects. Default True.
        max_redirects: Redirect hops to follow (each re-validated). Default 10.
        block_private: Refuse hosts resolving to private/link-local/loopback/
            metadata addresses — the SSRF guard. Default True. A name is looked
            up once and the request goes to the address that was checked, so
            the answer cannot change between the check and the connection.
            Set False ONLY in a trusted network where fetching internal hosts
            is intended (it re-opens the SSRF class, incl. cloud-metadata
            credential theft); the request then goes by name, unchecked.
        max_body_bytes: Most body bytes to read, counted after decompression.
            A longer body is cut there and the page is marked ``truncated``.
            Default 5 MiB.
        check_redirect: The caller's say on each redirect, for every fetch
            this fetcher makes; see :meth:`fetch`. A tool built from the
            fetcher applies it. Default ``None``: redirects are followed.
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        user_agent: str = "locus-web-fetch/1.0",
        follow_redirects: bool = True,
        max_redirects: int = 10,
        block_private: bool = True,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        check_redirect: RedirectCheck | None = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._ua = user_agent
        self._follow = follow_redirects
        self._max_redirects = max_redirects
        self._block_private = block_private
        self._max_body_bytes = max_body_bytes
        self._check_redirect = check_redirect

    async def fetch(
        self,
        url: str,
        *,
        max_chars: int = 50_000,
        keep_html: bool = False,
        check_redirect: RedirectCheck | None = None,
    ) -> WebPage:
        """Fetch ``url`` and return it as a :class:`WebPage`.

        Args:
            url: The address to fetch.
            max_chars: Cap the returned ``text`` at this many characters.
            keep_html: Also return the page's markup in ``html``.
            check_redirect: The caller's say on each redirect. A function or
                coroutine function called with the full address a page
                redirects to, before that address is looked up or requested.
                A false result ends the fetch: the address is not requested,
                and the returned page has the redirect's status and a ``text``
                that names the address that was not followed. A host that
                weighs a rule on ``url`` passes the same rule here, so the
                fetch cannot move on to an address the rule would refuse.
                Default ``None``: the fetcher's own ``check_redirect`` if it
                has one, else every redirect is followed.

        Raises :class:`WebFetchError` when the address is refused or the fetch
        is not done within ``timeout_seconds``.
        """
        check = check_redirect if check_redirect is not None else self._check_redirect
        try:
            async with asyncio.timeout(self._timeout) as deadline:
                return await self._fetch(url, max_chars=max_chars, keep_html=keep_html, check=check)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise WebFetchError(
                f"web_fetch: the fetch did not finish within {self._timeout:g}s, "
                "the time allowed for the whole fetch"
            ) from exc

    async def _addresses(self, url: str) -> tuple[str, ...]:
        """The validated addresses for ``url``; none when the guard is off."""
        if not self._block_private:
            return ()
        return await _assert_public_destination(url)

    def _redirect_target(self, resp: httpx.Response, current: str) -> str | None:
        """The address ``resp`` redirects to, or ``None`` when it is the answer."""
        import httpx

        if not (self._follow and resp.is_redirect):
            return None
        location = resp.headers.get("location")
        if not location:
            return None
        return str(httpx.URL(current).join(location))

    async def _fetch(
        self, url: str, *, max_chars: int, keep_html: bool, check: RedirectCheck | None
    ) -> WebPage:
        import httpx

        addresses = await self._addresses(url)
        # The page is reported under the address as written, never under the
        # numeric address the request was sent to.
        current = str(httpx.URL(url))

        # Redirects are followed MANUALLY so every hop is re-validated — httpx's
        # own follow_redirects would jump to an internal Location without a
        # second SSRF check. Kept off; we loop and validate each target.
        #
        # A connection attempt gets half the fetch's time, so a second
        # validated address can still be tried when the first does not answer.
        # Only gzip is asked for: its decompression can be stopped at the limit.
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout, connect=self._timeout / 2),
            follow_redirects=False,
            headers={"User-Agent": self._ua, "Accept-Encoding": "gzip"},
        ) as client:
            hops = 0
            while True:
                resp = await _open(client, current, addresses)
                try:
                    target = (
                        self._redirect_target(resp, current) if hops < self._max_redirects else None
                    )
                    if target is None:
                        raw, cut = await _read_body(resp, self._max_body_bytes)
                        break
                    # The caller is asked first: an address it declines is
                    # neither looked up nor requested.
                    if check is not None and not await _may_follow(check, target):
                        return WebPage(
                            url=current,
                            status=resp.status_code,
                            text=(
                                f"The page at {current} redirects to {target}. "
                                "That redirect was not followed."
                            ),
                        )
                finally:
                    await resp.aclose()
                addresses = await self._addresses(target)
                current = target
                hops += 1

        body = _decode(raw, resp.charset_encoding)
        ctype = resp.headers.get("content-type", "")
        if "html" in ctype.lower():
            parser = _HTMLToText()
            try:
                parser.feed(body)
                parser.close()
                text = parser.text()
                title = parser.title()
            except (ValueError, TypeError, AttributeError):
                # Defensive: stdlib HTMLParser can choke on truly malformed
                # markup. Fall back to the raw body.
                text = body
                title = ""
        else:
            text = body
            title = ""

        truncated = cut
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True

        return WebPage(
            url=current,
            status=resp.status_code,
            title=title,
            text=text,
            html=body if keep_html else None,
            truncated=truncated,
        )


__all__ = [
    "DEFAULT_MAX_BODY_BYTES",
    "BaseWebFetchProvider",
    "HTTPXWebFetcher",
    "RedirectCheck",
    "WebFetchError",
]
