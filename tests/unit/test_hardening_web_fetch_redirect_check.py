# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: a host can decide each redirect of a web fetch.

A host that weighs a rule on the address it was asked to fetch has to weigh
the same rule on every address the fetch moves on to. ``check_redirect`` is
that hook: it is called with each redirect target before the target is looked
up or requested, and a false result ends the fetch there.

Nothing here touches the network: names are answered by a stand-in and every
request stops at ``respx``.
"""

from __future__ import annotations

import inspect
import socket
from typing import Any

import httpx
import pytest
import respx

from locus.providers.tools import make_web_fetch_tool
from locus.providers.web_fetch import HTTPXWebFetcher


# Public literals. No request reaches them: respx answers every one.
_START = "93.184.216.34"
_ELSEWHERE = "8.8.8.8"

_START_URL = f"http://{_START}/start"
_TARGET_URL = "http://elsewhere.example.test/landing"


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Answer every name with one public address; return the names asked for."""
    asked: list[str] = []

    def lookup(host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        asked.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (_ELSEWHERE, port))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return asked


class _Site:
    """Answers the start page with a redirect and anything else with a page."""

    def __init__(self, location: str = _TARGET_URL, status: int = 302) -> None:
        self._location = location
        self._status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == _START and request.url.path == "/start":
            return httpx.Response(self._status, headers={"location": self._location})
        return httpx.Response(200, headers={"content-type": "text/plain"}, text="landed")

    @property
    def hosts(self) -> list[str]:
        return [request.url.host for request in self.requests]


class TestTheHostDecidesEachRedirect:
    @respx.mock
    async def test_a_refused_redirect_is_not_looked_up_and_not_requested(
        self, lookups: list[str]
    ) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        page = await HTTPXWebFetcher().fetch(_START_URL, check_redirect=lambda target: False)

        assert site.hosts == [_START], "the refused address must not be requested"
        assert lookups == [], "the refused address must not be looked up"
        assert _TARGET_URL in page.text, "the answer must name the address that was not followed"
        assert page.url == _START_URL
        assert page.status == 302
        assert "landed" not in page.text

    @respx.mock
    async def test_the_check_is_called_with_the_target_before_it_is_followed(
        self, lookups: list[str]
    ) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)
        asked: list[tuple[str, int]] = []

        def check(target: str) -> bool:
            asked.append((target, len(site.requests)))
            return True

        page = await HTTPXWebFetcher().fetch(_START_URL, check_redirect=check)

        assert asked == [(_TARGET_URL, 1)], "one call, made before the second request"
        assert site.hosts == [_START, _ELSEWHERE]
        assert page.url == _TARGET_URL
        assert page.text == "landed"

    @respx.mock
    async def test_an_async_check_is_awaited(self, lookups: list[str]) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        async def check(target: str) -> bool:
            return False

        page = await HTTPXWebFetcher().fetch(_START_URL, check_redirect=check)

        assert site.hosts == [_START]
        assert _TARGET_URL in page.text

    @respx.mock
    async def test_a_relative_location_reaches_the_check_as_a_full_address(
        self, lookups: list[str]
    ) -> None:
        site = _Site(location="/moved?to=here")
        respx.route().mock(side_effect=site)
        asked: list[str] = []

        await HTTPXWebFetcher().fetch(_START_URL, check_redirect=lambda t: asked.append(t) or True)

        assert asked == [f"http://{_START}/moved?to=here"]

    @respx.mock
    async def test_every_hop_of_a_chain_is_asked_about(self, lookups: list[str]) -> None:
        def chain(request: httpx.Request) -> httpx.Response:
            step = int(request.url.path.strip("/"))
            if step < 3:
                return httpx.Response(307, headers={"location": f"/{step + 1}"})
            return httpx.Response(200, headers={"content-type": "text/plain"}, text="end")

        respx.route().mock(side_effect=chain)
        asked: list[str] = []

        def check(target: str) -> bool:
            asked.append(target)
            return not target.endswith("/3")

        page = await HTTPXWebFetcher().fetch(f"http://{_START}/0", check_redirect=check)

        assert asked == [f"http://{_START}/{step}" for step in (1, 2, 3)]
        assert page.url == f"http://{_START}/2"
        assert f"http://{_START}/3" in page.text

    @respx.mock
    async def test_a_check_that_raises_stops_the_fetch(self, lookups: list[str]) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        def check(target: str) -> bool:
            raise PermissionError("the host could not decide")

        with pytest.raises(PermissionError):
            await HTTPXWebFetcher().fetch(_START_URL, check_redirect=check)

        assert site.hosts == [_START]

    @respx.mock
    async def test_with_no_check_a_redirect_is_followed_as_before(self, lookups: list[str]) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        page = await HTTPXWebFetcher().fetch(_START_URL)

        assert site.hosts == [_START, _ELSEWHERE]
        assert page.text == "landed"

    @respx.mock
    async def test_the_check_also_applies_with_the_address_guard_off(
        self, lookups: list[str]
    ) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        page = await HTTPXWebFetcher(block_private=False).fetch(
            _START_URL, check_redirect=lambda target: False
        )

        assert site.hosts == [_START]
        assert _TARGET_URL in page.text

    def test_the_parameter_is_keyword_only_and_off_by_default(self) -> None:
        parameter = inspect.signature(HTTPXWebFetcher.fetch).parameters["check_redirect"]

        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default is None


class TestTheFetcherCarriesTheCheckToItsTool:
    @respx.mock
    async def test_a_check_given_to_the_fetcher_applies_to_every_fetch(
        self, lookups: list[str]
    ) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)

        page = await HTTPXWebFetcher(check_redirect=lambda target: False).fetch(_START_URL)

        assert site.hosts == [_START]
        assert _TARGET_URL in page.text

    @respx.mock
    async def test_a_check_given_to_one_call_is_the_one_used(self, lookups: list[str]) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)
        fetcher = HTTPXWebFetcher(check_redirect=lambda target: False)

        page = await fetcher.fetch(_START_URL, check_redirect=lambda target: True)

        assert site.hosts == [_START, _ELSEWHERE]
        assert page.text == "landed"

    @respx.mock
    async def test_the_tool_built_from_the_fetcher_stops_at_a_refused_redirect(
        self, lookups: list[str]
    ) -> None:
        site = _Site()
        respx.route().mock(side_effect=site)
        tool = make_web_fetch_tool(HTTPXWebFetcher(check_redirect=lambda target: False))

        answer = await tool.execute(url=_START_URL)

        assert site.hosts == [_START]
        assert _TARGET_URL in answer
