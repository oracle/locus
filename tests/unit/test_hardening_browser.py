# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: the browser tools decide before the page moves, and a submit is a submit.

Three rules are pinned here, each against a fake page (no browser is started
and nothing touches the network):

* a click on a control that submits a form goes through ``browser_submit``,
  the one tool that carries the ``browser-submit`` label;
* a move to an address the session does not allow is stopped before the
  request is sent, and the page is checked again after every action;
* the address guard applies to what the browser opens.
"""

from __future__ import annotations

import socket
from types import SimpleNamespace
from typing import Any

import pytest

from locus.core.media import images
from locus.tools.browser import BrowserError, BrowserSession, browser_toolset
from locus.tools.computer import computer_tool


_PUBLIC = "93.184.216.34"
_ORDERS = "https://shop.example.com/orders"
_DONE = "https://shop.example.com/done"
_ELSEWHERE = "https://elsewhere.example.net/landing"
_INSIDE = "http://intranet.example.test/admin"

#: What the name-service stand-in answers. A name that is not listed here does
#: not resolve; an address written as a literal answers with itself.
_ADDRESSES = {
    "shop.example.com": _PUBLIC,
    "elsewhere.example.net": _PUBLIC,
    "intranet.example.test": "10.0.0.7",
}


@pytest.fixture(autouse=True)
def name_service(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    def lookup(host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        asked.append(host)
        address = _ADDRESSES.get(host)
        if address is None:
            try:
                socket.inet_aton(host)
            except OSError as exc:
                raise socket.gaierror(f"no such name: {host}") from exc
            address = host
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return asked


class _Request:
    def __init__(self, url: str, *, moves_page: bool = True, top_frame: bool = True) -> None:
        self.url = url
        self.method = "GET"
        self._moves_page = moves_page
        self.frame = SimpleNamespace(parent_frame=None if top_frame else object())

    def is_navigation_request(self) -> bool:
        return self._moves_page


class _Route:
    def __init__(self, request: _Request) -> None:
        self.request = request
        self.outcome = ""

    async def continue_(self) -> None:
        self.outcome = "continued"

    async def abort(self, error_code: str = "failed") -> None:
        self.outcome = "aborted"


class _Locator:
    def __init__(self, page: _Page, selector: str) -> None:
        self._page = page
        self._selector = selector

    @property
    def first(self) -> _Locator:
        return self

    async def evaluate(self, expression: str) -> bool:
        self._page.asked_about.append(self._selector)
        return self._selector in self._page.here().get("submits", ())


class _Keyboard:
    def __init__(self, page: _Page) -> None:
        self._page = page

    async def type(self, text: str) -> None:
        if "\n" in text:
            await self._page.follow("enter")

    async def press(self, combo: str) -> None:
        if combo == "Enter":
            await self._page.follow("enter")

    async def down(self, key: str) -> None:
        if key == "Enter":
            await self._page.follow("enter")

    async def up(self, key: str) -> None:
        return None


class _Mouse:
    def __init__(self, page: _Page) -> None:
        self._page = page

    async def move(self, x: int, y: int) -> None:
        return None

    async def click(self, x: int, y: int, **kwargs: Any) -> None:
        await self._page.follow((x, y))

    async def wheel(self, dx: int, dy: int) -> None:
        return None


class _Page:
    """A page with a network between it and its site.

    A move to another address is a request. A session that watches the page's
    requests sees it first and may stop it; ``sent`` lists the requests that
    went out. A site entry's ``redirect`` is followed by the network itself,
    without a new request the session could see.
    """

    def __init__(self, site: dict[str, dict[str, Any]], *, watchable: bool = True) -> None:
        self.site = site
        self.url = "about:blank"
        self.sent: list[str] = []
        self.clicks: list[str] = []
        self.filled: dict[str, str] = {}
        self.asked_about: list[str] = []
        self.shots = 0
        self._handlers: list[Any] = []
        self.keyboard = _Keyboard(self)
        self.mouse = _Mouse(self)
        if watchable:
            self.route = self._route

    async def _route(self, pattern: str, handler: Any) -> None:
        self._handlers.append(handler)

    @property
    def watched(self) -> bool:
        return bool(self._handlers)

    def here(self) -> dict[str, Any]:
        return self.site.get(self.url, {})

    async def request(self, url: str, **kind: Any) -> bool:
        """Ask for ``url``; True when the request went out."""
        for handler in self._handlers:
            route = _Route(_Request(url, **kind))
            await handler(route)
            if route.outcome != "continued":
                return False
        self.sent.append(url)
        return True

    async def move_to(self, url: str) -> bool:
        if url == "about:blank":
            self.url = url
            return True
        if not await self.request(url):
            return False
        self.url = self.site.get(url, {}).get("redirect", url)
        return True

    async def follow(self, what: Any) -> None:
        target = self.here().get("links", {}).get(what)
        if target:
            await self.move_to(target)

    async def goto(self, url: str) -> None:
        if not await self.move_to(url):
            raise RuntimeError("net::ERR_BLOCKED_BY_CLIENT")

    async def title(self) -> str:
        return str(self.here().get("title", ""))

    async def inner_text(self, selector: str) -> str:
        return str(self.here().get("text", ""))

    async def fill(self, selector: str, text: str) -> None:
        self.filled[selector] = text

    async def click(self, selector: str) -> None:
        self.clicks.append(selector)
        await self.follow(selector)

    def locator(self, selector: str) -> _Locator:
        return _Locator(self, selector)

    async def screenshot(self, **kwargs: Any) -> bytes:
        self.shots += 1
        return b"\x89PNG\r\n\x1a\npicture"


def _site() -> dict[str, dict[str, Any]]:
    return {
        _ORDERS: {
            "title": "Orders",
            "text": "Order 4821",
            "links": {
                "#refund": _DONE,
                "#details": "https://shop.example.com/details",
                "#away": _ELSEWHERE,
                "#inside": _INSIDE,
                "#moved": "https://shop.example.com/moved",
                "enter": _ELSEWHERE,
                (9, 9): _ELSEWHERE,
            },
            "submits": ("#refund",),
        },
        _DONE: {"title": "Done", "text": "Refund issued"},
        "https://shop.example.com/details": {"title": "Details", "text": "Two items"},
        "https://shop.example.com/moved": {"redirect": _ELSEWHERE},
        _ELSEWHERE: {"title": "Elsewhere", "text": "another site"},
        _INSIDE: {"title": "Admin", "text": "internal page"},
    }


def _session(*, watchable: bool = True, **options: Any) -> tuple[BrowserSession, _Page]:
    page = _Page(_site(), watchable=watchable)

    async def factory() -> _Page:
        return page

    options.setdefault("allowed_domains", ["shop.example.com"])
    return BrowserSession(page_factory=factory, **options), page


def _tools(session: BrowserSession, **options: Any) -> dict[str, Any]:
    return {t.name: t for t in browser_toolset(session, **options)}


class TestAClickThatSubmitsIsASubmit:
    async def test_a_click_on_a_submit_control_is_refused_when_submitting_is_off(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match="submits a form"):
            await tools["browser_click"].fn(selector="#refund")

        assert page.clicks == [], "the control must not be clicked"
        assert page.url == _ORDERS

    async def test_with_submitting_on_the_click_is_sent_to_the_submit_tool(self) -> None:
        session, page = _session()
        tools = _tools(session, allow_submit=True)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match="browser_submit"):
            await tools["browser_click"].fn(selector="#refund")
        assert page.clicks == []

        answer = await tools["browser_submit"].fn(selector="#refund")

        assert page.clicks == ["#refund"]
        assert "Refund issued" in answer

    async def test_a_click_on_anything_else_is_still_a_click(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        answer = await tools["browser_click"].fn(selector="#details")

        assert page.clicks == ["#details"]
        assert page.asked_about == ["#details"]
        assert "https://shop.example.com/details" in answer


class TestAMoveIsDecidedBeforeTheRequest:
    async def test_the_session_watches_the_requests_of_its_page(self) -> None:
        session, page = _session()

        await session.page()

        assert page.watched

    async def test_a_click_to_another_host_is_stopped_before_the_request(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match=r"elsewhere\.example\.net"):
            await tools["browser_click"].fn(selector="#away")

        assert _ELSEWHERE not in page.sent, "the request must not be sent"
        assert page.url == _ORDERS, "the page stays where it was allowed to be"

    async def test_a_stopped_move_is_reported_once(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)
        with pytest.raises(BrowserError):
            await tools["browser_click"].fn(selector="#away")

        answer = await tools["browser_click"].fn(selector="#details")

        assert "https://shop.example.com/details" in answer

    async def test_resources_and_inner_frames_of_an_allowed_page_are_left_alone(self) -> None:
        session, page = _session()
        await session.page()

        assert await page.request("https://cdn.example.net/app.js", moves_page=False)
        assert await page.request("https://pay.example.net/frame", top_frame=False)
        await session.ensure_allowed()

    async def test_a_redirect_the_network_follows_is_undone_after_the_action(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match=r"elsewhere\.example\.net"):
            await tools["browser_click"].fn(selector="#moved")

        assert page.url == "about:blank"

    async def test_a_page_that_cannot_be_watched_is_checked_after_the_action(self) -> None:
        session, page = _session(watchable=False)
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match=r"elsewhere\.example\.net"):
            await tools["browser_click"].fn(selector="#away")

        assert page.url == "about:blank"

    async def test_with_nothing_to_enforce_the_page_is_not_watched(self) -> None:
        session, page = _session(allowed_domains=None, block_private=False)

        await session.page()

        assert not page.watched


class TestThePageIsCheckedBeforeItIsUsed:
    """A page can move by itself between two calls: a script, a timer, a redirect."""

    async def _moved_away(self, **options: Any) -> tuple[dict[str, Any], _Page]:
        session, page = _session(watchable=False)
        tools = _tools(session, **options)
        await tools["browser_open"].fn(url=_ORDERS)
        page.url = _ELSEWHERE
        return tools, page

    async def test_its_text_is_not_read(self) -> None:
        tools, page = await self._moved_away()

        with pytest.raises(BrowserError, match=r"elsewhere\.example\.net"):
            await tools["browser_read"].fn()

        assert page.url == "about:blank"

    async def test_nothing_is_typed_into_it(self) -> None:
        tools, page = await self._moved_away()

        with pytest.raises(BrowserError, match="not allowed"):
            await tools["browser_type"].fn(selector="#reason", text="a secret")

        assert page.filled == {}

    async def test_nothing_is_clicked_or_submitted_on_it(self) -> None:
        tools, page = await self._moved_away(allow_submit=True)

        with pytest.raises(BrowserError, match="not allowed"):
            await tools["browser_click"].fn(selector="#details")
        page.url = _ELSEWHERE
        with pytest.raises(BrowserError, match="not allowed"):
            await tools["browser_submit"].fn(selector="#refund")

        assert page.clicks == []

    async def test_a_move_stopped_between_two_calls_does_not_fail_the_next_open(self) -> None:
        session, page = _session()
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)
        assert not await page.move_to(_ELSEWHERE)  # the page's own script tried, and was stopped

        answer = await tools["browser_open"].fn(url=_DONE)

        assert answer.startswith("Done")


class TestTheAddressGuardAppliesToTheBrowser:
    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1:8080/",
            "http://169.254.169.254/latest/",
            _INSIDE,
            "http://unknown.example.test/",
        ],
    )
    async def test_open_refuses_an_address_that_is_not_public(self, url: str) -> None:
        session, page = _session(allowed_domains=None)

        with pytest.raises(BrowserError, match="public address"):
            await _tools(session)["browser_open"].fn(url=url)

        assert page.sent == []
        assert page.url == "about:blank"

    async def test_open_still_opens_a_public_page(self, name_service: list[str]) -> None:
        session, page = _session(allowed_domains=None)

        answer = await _tools(session)["browser_open"].fn(url=_ORDERS)

        assert answer.startswith("Orders")
        assert "shop.example.com" in name_service

    async def test_a_click_to_an_inside_address_is_stopped_before_the_request(self) -> None:
        session, page = _session(allowed_domains=None)
        tools = _tools(session)
        await tools["browser_open"].fn(url=_ORDERS)

        with pytest.raises(BrowserError, match="public address"):
            await tools["browser_click"].fn(selector="#inside")

        assert _INSIDE not in page.sent
        assert page.url == _ORDERS

    async def test_the_developer_can_open_inside_addresses(self, name_service: list[str]) -> None:
        session, page = _session(allowed_domains=None, block_private=False)

        answer = await _tools(session)["browser_open"].fn(url=_INSIDE)

        assert answer.startswith("Admin")
        assert name_service == [], "with the guard off no name is looked up"

    async def test_a_listed_domain_does_not_switch_the_guard_off(self) -> None:
        session, page = _session(allowed_domains=["intranet.example.test"])

        with pytest.raises(BrowserError, match="public address"):
            await _tools(session)["browser_open"].fn(url=_INSIDE)

        assert page.sent == []

    async def test_the_computer_tools_start_page_is_guarded_too(self) -> None:
        session, page = _session(allowed_domains=None)
        computer = computer_tool(session, start_url=_INSIDE)

        with pytest.raises(BrowserError, match="public address"):
            await computer.execute(action="screenshot")

        assert page.sent == []
        assert page.shots == 0


class TestTheComputerToolChecksWhereThePageIs:
    def _computer(self, **options: Any) -> tuple[Any, _Page]:
        session, page = _session(**options)
        return computer_tool(session, start_url=_ORDERS), page

    async def test_typing_a_line_break_that_moves_the_page_away_is_stopped(self) -> None:
        computer, page = self._computer()

        with pytest.raises(BrowserError, match=r"elsewhere\.example\.net"):
            await computer.execute(action="type", text="4821\n")

        assert _ELSEWHERE not in page.sent
        assert page.shots == 0, "no picture of the page is returned"

    async def test_typing_is_checked_on_a_page_that_cannot_be_watched(self) -> None:
        computer, page = self._computer(watchable=False)

        with pytest.raises(BrowserError, match="not allowed"):
            await computer.execute(action="type", text="4821\n")

        assert page.url == "about:blank"
        assert page.shots == 0

    async def test_holding_a_key_is_checked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        async def no_wait(seconds: float) -> None:
            return None

        monkeypatch.setattr("locus.tools.computer.asyncio.sleep", no_wait)
        computer, page = self._computer(watchable=False)

        with pytest.raises(BrowserError, match="not allowed"):
            await computer.execute(action="hold_key", text="Return", duration=1)

        assert page.url == "about:blank"
        assert page.shots == 0

    async def test_a_page_that_moved_by_itself_is_not_pictured(self) -> None:
        computer, page = self._computer(watchable=False)
        await computer.execute(action="screenshot")
        page.url = _ELSEWHERE  # the page's own script moved it between two calls

        with pytest.raises(BrowserError, match="not allowed"):
            await computer.execute(action="screenshot")

        assert page.shots == 1, "only the first, allowed page was pictured"

    async def test_a_later_step_of_one_call_does_not_run_on_a_page_that_left(self) -> None:
        computer, page = self._computer(watchable=False)
        typed: list[str] = []
        first_type = page.keyboard.type

        async def record(text: str) -> None:
            typed.append(text)
            await first_type(text)

        page.keyboard.type = record  # type: ignore[method-assign]

        with pytest.raises(BrowserError, match="not allowed"):
            await computer.execute(
                actions=[{"type": "type", "text": "4821\n"}, {"type": "type", "text": "a secret"}]
            )

        assert typed == ["4821\n"]

    async def test_an_allowed_action_still_returns_its_picture(self) -> None:
        computer, page = self._computer()

        answer = await computer.execute(action="type", text="4821")

        assert f"the page is at {_ORDERS}" in answer
        assert images(answer)
