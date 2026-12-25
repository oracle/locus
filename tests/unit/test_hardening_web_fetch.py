# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: the web fetch connects where it checked, within a size and a time.

Three rules are pinned here. The address the guard validated is the address
the request goes to, on the first hop and on every redirect. The body is read
up to a byte limit, counted after decompression. One deadline covers the whole
fetch.

Nothing here touches the network: names are answered by a stand-in for the
name service, and every request stops at ``respx``.
"""

from __future__ import annotations

import asyncio
import gzip
import socket
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from locus.providers.web_fetch import HTTPXWebFetcher, WebFetchError


# Public literals. No request reaches them: respx answers every one.
_FIRST = "93.184.216.34"
_SECOND = "8.8.8.8"
_INSIDE = "127.0.0.1"

_MIB = 1024 * 1024


class _Names:
    """A stand-in for the name service.

    Each name has a list of answers. One answer is handed out per lookup and
    the last one repeats, so a test can give a name whose answer changes
    between two lookups.
    """

    def __init__(self, answers: dict[str, list[list[str]]]) -> None:
        self._answers = {name: list(rounds) for name, rounds in answers.items()}
        self.asked: list[str] = []

    def __call__(self, host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        self.asked.append(host)
        rounds = self._answers.get(host)
        if not rounds:
            raise socket.gaierror(f"no such name: {host}")
        addresses = rounds.pop(0) if len(rounds) > 1 else rounds[0]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port)) for addr in addresses]


@pytest.fixture
def names(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Install a name-service stand-in; the test says which names exist."""

    def install(answers: dict[str, list[list[str]]]) -> _Names:
        service = _Names(answers)
        monkeypatch.setattr(socket, "getaddrinfo", service)
        return service

    return install


class _Seen:
    """Records where each request went, then answers it."""

    def __init__(self, answer: Any) -> None:
        self._answer = answer
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._answer(request)

    @property
    def hosts(self) -> list[str]:
        return [request.url.host for request in self.requests]


def _page(text: str = "hello") -> Any:
    return lambda request: httpx.Response(200, headers={"content-type": "text/plain"}, text=text)


class TestTheRequestGoesWhereTheGuardLooked:
    @respx.mock
    async def test_a_name_is_looked_up_once_and_its_checked_address_is_used(
        self, names: Any
    ) -> None:
        # The name answers with a public address first and an inside address
        # afterwards. A fetch that looks the name up a second time, to connect,
        # would be handed the inside address.
        service = names({"docs.example.test": [[_FIRST], [_INSIDE]]})
        seen = _Seen(_page())
        respx.route().mock(side_effect=seen)

        page = await HTTPXWebFetcher().fetch("http://docs.example.test/guide")

        assert seen.hosts == [_FIRST], "the request must go to the address that was checked"
        assert service.asked == ["docs.example.test"]
        assert seen.requests[0].headers["host"] == "docs.example.test"
        assert page.status == 200

    @respx.mock
    async def test_over_tls_the_certificate_is_still_checked_against_the_name(
        self, names: Any
    ) -> None:
        names({"docs.example.test": [[_FIRST]]})
        seen = _Seen(_page())
        respx.route().mock(side_effect=seen)

        await HTTPXWebFetcher().fetch("https://docs.example.test/guide")

        request = seen.requests[0]
        assert request.url.host == _FIRST
        assert request.extensions.get("sni_hostname") == "docs.example.test"
        assert request.headers["host"] == "docs.example.test"

    @respx.mock
    async def test_a_port_in_the_address_stays_in_the_host_header(self, names: Any) -> None:
        names({"docs.example.test": [[_FIRST]]})
        seen = _Seen(_page())
        respx.route().mock(side_effect=seen)

        await HTTPXWebFetcher().fetch("http://docs.example.test:8080/guide")

        assert str(seen.requests[0].url) == f"http://{_FIRST}:8080/guide"
        assert seen.requests[0].headers["host"] == "docs.example.test:8080"

    @respx.mock
    async def test_the_page_reports_the_name_it_was_asked_for(self, names: Any) -> None:
        names({"docs.example.test": [[_FIRST]]})
        respx.route().mock(side_effect=_Seen(_page()))

        page = await HTTPXWebFetcher().fetch("https://docs.example.test/guide?section=2")

        assert page.url == "https://docs.example.test/guide?section=2"

    @respx.mock
    async def test_a_redirect_hop_is_also_sent_to_its_checked_address(self, names: Any) -> None:
        service = names({"next.example.test": [[_SECOND], [_INSIDE]]})

        def answer(request: httpx.Request) -> httpx.Response:
            if request.url.host == _FIRST:
                return httpx.Response(302, headers={"location": "http://next.example.test/landing"})
            return httpx.Response(200, headers={"content-type": "text/plain"}, text="landed")

        seen = _Seen(answer)
        respx.route().mock(side_effect=seen)

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/start")

        assert seen.hosts == [_FIRST, _SECOND], "the hop must go to the address that was checked"
        assert service.asked == ["next.example.test"]
        assert seen.requests[1].headers["host"] == "next.example.test"
        assert page.url == "http://next.example.test/landing"
        assert "landed" in page.text

    @respx.mock
    async def test_a_relative_redirect_stays_on_the_name(self, names: Any) -> None:
        names({"docs.example.test": [[_FIRST]]})

        def answer(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/old":
                return httpx.Response(301, headers={"location": "/new"})
            return httpx.Response(200, headers={"content-type": "text/plain"}, text="moved here")

        seen = _Seen(answer)
        respx.route().mock(side_effect=seen)

        page = await HTTPXWebFetcher().fetch("https://docs.example.test/old")

        assert [request.url.path for request in seen.requests] == ["/old", "/new"]
        assert seen.hosts == [_FIRST, _FIRST]
        assert page.url == "https://docs.example.test/new"

    @respx.mock
    async def test_the_next_checked_address_is_tried_when_one_does_not_connect(
        self, names: Any
    ) -> None:
        names({"docs.example.test": [[_FIRST, _SECOND]]})

        def answer(request: httpx.Request) -> httpx.Response:
            if request.url.host == _FIRST:
                raise httpx.ConnectError("no route", request=request)
            return httpx.Response(200, headers={"content-type": "text/plain"}, text="second")

        seen = _Seen(answer)
        respx.route().mock(side_effect=seen)

        page = await HTTPXWebFetcher().fetch("http://docs.example.test/")

        assert seen.hosts == [_FIRST, _SECOND]
        assert page.text == "second"

    @respx.mock
    async def test_a_name_with_one_inside_address_is_refused_before_any_request(
        self, names: Any
    ) -> None:
        names({"docs.example.test": [[_FIRST, _INSIDE]]})
        seen = _Seen(_page())
        respx.route().mock(side_effect=seen)

        with pytest.raises(WebFetchError, match="blocked address"):
            await HTTPXWebFetcher().fetch("http://docs.example.test/")

        assert seen.requests == []

    @respx.mock
    async def test_with_the_guard_off_the_request_goes_by_name(self, names: Any) -> None:
        service = names({})
        seen = _Seen(_page("inside"))
        respx.route().mock(side_effect=seen)

        page = await HTTPXWebFetcher(block_private=False).fetch("http://wiki.example.test/")

        assert seen.hosts == ["wiki.example.test"]
        assert service.asked == []
        assert page.text == "inside"


class _Offered(httpx.AsyncByteStream):
    """A body handed out chunk by chunk, counting how much was taken."""

    def __init__(self, chunk: bytes, chunks: int, pause: float = 0.0) -> None:
        self._chunk = chunk
        self._chunks = chunks
        self._pause = pause
        self.taken = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._chunks):
            if self._pause:
                await asyncio.sleep(self._pause)
            self.taken += 1
            yield self._chunk

    async def aclose(self) -> None:
        return None


class TestTheBodyIsReadUpToALimit:
    @respx.mock
    async def test_reading_stops_long_before_a_very_large_body_ends(self) -> None:
        body = _Offered(b"x" * _MIB, chunks=48)
        respx.route().mock(
            return_value=httpx.Response(200, headers={"content-type": "text/plain"}, stream=body)
        )

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/big", max_chars=100)

        assert body.taken <= 8, f"{body.taken} MiB were read for a 100-character answer"
        assert page.truncated is True
        assert len(page.text) == 100

    @respx.mock
    async def test_a_compressed_body_is_counted_after_decompression(self) -> None:
        packed = gzip.compress(b"a" * (32 * _MIB))
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/plain", "content-encoding": "gzip"},
                content=packed,
            )
        )

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/packed", keep_html=True)

        assert page.html is not None
        assert len(page.html) <= 8 * _MIB, f"{len(page.html) // _MIB} MiB were unpacked"
        assert page.truncated is True

    @respx.mock
    async def test_the_limit_is_the_developers_to_set(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200, headers={"content-type": "text/plain"}, text="y" * 5000
            )
        )

        page = await HTTPXWebFetcher(max_body_bytes=1000).fetch(f"http://{_FIRST}/")

        assert page.text == "y" * 1000
        assert page.truncated is True

    @respx.mock
    async def test_a_body_that_fits_is_not_marked_as_cut(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200, headers={"content-type": "text/plain"}, text="y" * 1000
            )
        )

        page = await HTTPXWebFetcher(max_body_bytes=1000).fetch(f"http://{_FIRST}/")

        assert page.text == "y" * 1000
        assert page.truncated is False

    @respx.mock
    async def test_a_small_compressed_page_reads_as_before(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/html", "content-encoding": "gzip"},
                content=gzip.compress(b"<title>Packed</title><p>small page</p>"),
            )
        )

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

        assert page.title == "Packed"
        assert page.text == "small page"
        assert page.truncated is False

    @respx.mock
    async def test_the_declared_character_set_is_used(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/plain; charset=iso-8859-1"},
                content="café".encode("latin-1"),
            )
        )

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

        assert page.text == "café"

    @respx.mock
    async def test_an_unknown_character_set_falls_back_to_utf8(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/plain; charset=not-a-charset"},
                content="café".encode(),
            )
        )

        page = await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

        assert page.text == "café"

    @respx.mock
    async def test_an_encoding_the_fetcher_cannot_bound_is_refused(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/plain", "content-encoding": "made-up"},
                content=b"opaque",
            )
        )

        with pytest.raises(WebFetchError, match="content encoding"):
            await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

    @respx.mock
    async def test_a_broken_compressed_body_is_an_error_not_a_crash(self) -> None:
        respx.route().mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/plain", "content-encoding": "gzip"},
                stream=_Offered(b"this is not gzip", chunks=1),
            )
        )

        with pytest.raises(WebFetchError, match="could not be read"):
            await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

    @respx.mock
    async def test_the_request_asks_only_for_an_encoding_it_can_bound(self) -> None:
        seen = _Seen(_page())
        respx.route().mock(side_effect=seen)

        await HTTPXWebFetcher().fetch(f"http://{_FIRST}/")

        assert seen.requests[0].headers["accept-encoding"] == "gzip"


class TestOneDeadlineCoversTheWholeFetch:
    @respx.mock
    async def test_a_body_that_never_stops_arriving_ends_at_the_deadline(self) -> None:
        # A byte every few hundredths of a second: no single wait is long, so
        # a limit on each wait never ends the fetch.
        body = _Offered(b"x", chunks=400, pause=0.03)
        respx.route().mock(
            return_value=httpx.Response(200, headers={"content-type": "text/plain"}, stream=body)
        )

        started = time.monotonic()
        with pytest.raises(WebFetchError, match="did not finish"):
            await asyncio.wait_for(
                HTTPXWebFetcher(timeout_seconds=0.4).fetch(f"http://{_FIRST}/slow"), timeout=6.0
            )
        assert time.monotonic() - started < 3.0

    @respx.mock
    async def test_redirect_hops_share_the_deadline(self) -> None:
        async def answer(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.15)
            step = int(request.url.path.strip("/") or 0)
            return httpx.Response(302, headers={"location": f"/{step + 1}"})

        respx.route().mock(side_effect=answer)

        with pytest.raises(WebFetchError, match="did not finish"):
            await HTTPXWebFetcher(timeout_seconds=0.4).fetch(f"http://{_FIRST}/0")

    @respx.mock
    async def test_a_fetch_inside_the_deadline_is_untouched(self) -> None:
        respx.route().mock(side_effect=_page("quick"))

        page = await HTTPXWebFetcher(timeout_seconds=5).fetch(f"http://{_FIRST}/")

        assert page.text == "quick"


class TestWhatIsNotTheDeadlineIsNotReportedAsIt:
    async def test_a_name_with_no_address_is_refused(self, names: Any) -> None:
        names({"nowhere.example": [[]]})

        with pytest.raises(WebFetchError, match="cannot resolve host"):
            await HTTPXWebFetcher().fetch("http://nowhere.example/")

    @respx.mock
    async def test_a_timeout_of_another_kind_keeps_its_own_name(self) -> None:
        respx.route().mock(side_effect=TimeoutError("the socket gave up"))

        with pytest.raises(TimeoutError, match="the socket gave up") as raised:
            await HTTPXWebFetcher(timeout_seconds=5).fetch(f"http://{_FIRST}/")

        assert not isinstance(raised.value, WebFetchError)
