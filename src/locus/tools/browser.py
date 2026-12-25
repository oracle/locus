# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Browser tools: open, read, click, type and submit, each an ordinary tool.

An agent that can drive a browser can also submit a form it should not. These
tools are plain :class:`~locus.tools.decorator.Tool` objects, so hooks,
``gate_tool`` and the audit trail see every action, and each carries labels a
policy can match: ``browser-read`` for opening and reading, ``browser-write`` for
clicking and typing, ``browser-submit`` for submitting::

    session = BrowserSession(allowed_domains=["shop.example.com"])
    tools = browser_toolset(session, allow_submit=True)
    submit = next(t for t in tools if t.name == "browser_submit")
    tools = [t for t in tools if t is not submit] + [
        gate_tool(
            submit,
            policy=ControlPolicy(require_human_for=frozenset({"browser-submit"})),
            action=lambda name, args: Action(
                name=name,
                asset=args["selector"],
                tags=frozenset({"browser-submit"}),
            ),
            approval=store,
            on_refusal="interrupt",
        )
    ]

A click on a control that submits a form is a submit: ``browser_click`` refuses
it, so the only tool that sends a form is the one with the ``browser-submit``
label. A control that submits through a script cannot be told apart before the
click; gate ``browser-write`` as well where that matters.

The session only opens ``http``/``https`` URLs, and only public addresses: the
address guard in :mod:`locus.tools.url_safety` refuses loopback, private,
link-local and metadata addresses unless ``block_private=False``. With
``allowed_domains`` it also refuses any other host.

Both rules are applied before the page moves. The session watches the page's
requests and stops a move to a refused address before the request is sent; the
tool then raises and the page stays where it was. A redirect is followed by the
browser's own network stack, where the session cannot stop it, so the page's
address is also checked before and after every action: a page that ended up
somewhere refused is reset to ``about:blank`` and the tool raises, and its
text is never returned.

Needs Playwright (``pip install "locus-sdk[browser]"`` then
``playwright install chromium``). Run it inside a sandbox for untrusted sites.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from locus.tools.decorator import Tool, tool
from locus.tools.url_safety import is_safe_url


if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable


READ_LABELS = frozenset({"browser", "browser-read"})
WRITE_LABELS = frozenset({"browser", "browser-write"})
SUBMIT_LABELS = frozenset({"browser", "browser-write", "browser-submit"})

_BLANK = "about:blank"

#: Every request of the page goes past the session's check.
_EVERY_REQUEST = "**/*"

#: Run in the page, on the element a selector matches: does a click on it send
#: a form? True for a submit or image control that belongs to a form, and for
#: anything inside such a control (an icon inside a button).
_SUBMITS_A_FORM = """el => {
  const control = el.closest('button, input');
  return !!control && !!control.form && (control.type === 'submit' || control.type === 'image');
}"""


def _moves_the_page(request: Any) -> bool:
    """True for a request that would change the address of the page itself.

    A resource the page loads, or a frame inside it, is not the page moving.
    A request that belongs to no frame moves no page.
    """
    try:
        return bool(request.is_navigation_request()) and request.frame.parent_frame is None
    except Exception:  # noqa: BLE001 - Playwright raises its own error for a frameless request
        return False


class BrowserError(Exception):
    """The browser refused or failed an action."""


class BrowserSession:
    """One browser page shared by the browser tools.

    Args:
        allowed_domains: Hosts the page may be on; a subdomain of a listed host
            is allowed. ``None`` allows any ``http``/``https`` host.
        browser: ``"chromium"``, ``"firefox"`` or ``"webkit"``.
        headless: Run without a window.
        timeout_ms: Default timeout for every page action.
        max_text_chars: Longest page text returned to the model.
        page_factory: An async callable returning a page object, instead of
            launching Playwright; for tests and for bringing your own browser.
        block_private: Refuse addresses that are not public — loopback,
            private, link-local and metadata addresses, and names that do not
            resolve — with the guard in :mod:`locus.tools.url_safety`. Default
            True. Set False to drive an internal site or a local server; the
            session then looks no name up and judges no address.
    """

    def __init__(
        self,
        *,
        allowed_domains: Iterable[str] | None = None,
        browser: str = "chromium",
        headless: bool = True,
        timeout_ms: int = 15_000,
        max_text_chars: int = 4_000,
        page_factory: Callable[[], Awaitable[Any]] | None = None,
        block_private: bool = True,
    ) -> None:
        self.allowed_domains = (
            None if allowed_domains is None else frozenset(d.lower() for d in allowed_domains)
        )
        self.browser = browser
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.max_text_chars = max_text_chars
        self._page_factory = page_factory
        self.block_private = block_private
        self._refused: list[str] = []
        self._page: Any = None
        self._playwright: Any = None
        self._browser: Any = None

    async def page(self) -> Any:
        """The live page, launching the browser on first use."""
        if self._page is not None:
            return self._page
        if self._page_factory is not None:
            page = await self._page_factory()
            await self._watch(page)
            self._page = page
            return self._page
        try:
            from playwright.async_api import async_playwright  # noqa: PLC0415
        except ImportError as exc:
            raise BrowserError(
                'the browser tools need Playwright: pip install "locus-sdk[browser]" '
                "and then playwright install chromium"
            ) from exc
        self._playwright = await async_playwright().start()
        launcher = getattr(self._playwright, self.browser)
        self._browser = await launcher.launch(headless=self.headless)
        page = await self._browser.new_page()
        page.set_default_timeout(self.timeout_ms)
        await self._watch(page)
        self._page = page
        return self._page

    async def _watch(self, page: Any) -> None:
        """Have every move of ``page`` checked before its request is sent.

        Nothing is installed when the session has no rule to apply, so a page
        with no restrictions keeps its own network path. A page object without
        request interception is still checked after each action.
        """
        if self.allowed_domains is None and not self.block_private:
            return
        route = getattr(page, "route", None)
        if route is not None:
            await route(_EVERY_REQUEST, self._on_request)

    async def _on_request(self, route: Any) -> None:
        """Let a request through, unless it moves the page to a refused address."""
        request = route.request
        if _moves_the_page(request):
            try:
                await self.check_address(str(request.url))
            except BrowserError as exc:
                self._refused.append(str(exc))
                # Cancelled, as when a person presses stop: the page stays on
                # the page it was on, with no error page in its place.
                await route.abort("aborted")
                return
        await route.continue_()

    def check_url(self, url: str) -> None:
        """Raise :class:`BrowserError` unless ``url`` is http(s) on an allowed domain.

        This is the part of the rule that needs no lookup. :meth:`check_address`
        applies the whole rule.
        """
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise BrowserError(f"only http and https URLs can be opened, not {url!r}")
        if self.allowed_domains is None:
            return
        host = (parsed.hostname or "").lower()
        if not any(host == d or host.endswith("." + d) for d in self.allowed_domains):
            raise BrowserError(f"{host or url!r} is not one of the allowed domains")

    async def check_address(self, url: str) -> None:
        """Raise :class:`BrowserError` unless the page may go to ``url``.

        The whole rule: http(s), an allowed domain, and — unless
        ``block_private`` is off — an address the guard accepts.
        """
        self.check_url(url)
        if not self.block_private:
            return
        # The guard resolves the name, which blocks; keep the event loop free.
        if not await asyncio.to_thread(is_safe_url, url):
            host = urlparse(url).hostname or url
            raise BrowserError(
                f"{host} is not a public address, or its name does not resolve; "
                "the browser opens public addresses only"
            )

    async def open(self, url: str) -> Any:
        """Send the page to ``url`` under the session's rules, and return the page.

        The address is checked before the page is told to go there, and where
        the page ended up is checked afterwards.
        """
        await self.check_address(url)
        page = await self.page()
        # The page is about to go where it is told: a move that was stopped
        # before this call says nothing about this one.
        self._refused.clear()
        await page.goto(url)
        await self.ensure_allowed()
        return page

    async def ensure_allowed(self) -> None:
        """Raise if the page is somewhere refused, or a move was stopped since the last check.

        Called around every action, and before the page is read. A page that
        is somewhere refused is reset to ``about:blank`` first.
        """
        page = await self.page()
        refused, self._refused = self._refused, []
        url = str(page.url)
        if url != _BLANK:
            try:
                await self.check_address(url)
            except BrowserError as exc:
                await page.goto(_BLANK)
                raise BrowserError(
                    f"the page navigated to {url}, which is not allowed: {exc}"
                ) from exc
        if refused:
            raise BrowserError(f"the page was stopped from navigating: {refused[0]}")

    async def submits_a_form(self, selector: str) -> bool:
        """Whether a click on the element matching ``selector`` sends a form.

        A page object that cannot be asked answers False.
        """
        page = await self.page()
        locator = getattr(page, "locator", None)
        if locator is None:
            return False
        return bool(await locator(selector).first.evaluate(_SUBMITS_A_FORM))

    def excerpt(self, text: str) -> str:
        """``text``, cut to ``max_text_chars`` with a note of what was dropped."""
        if len(text) <= self.max_text_chars:
            return text
        dropped = len(text) - self.max_text_chars
        return f"{text[: self.max_text_chars]}\n[... {dropped} more characters]"

    async def close(self) -> None:
        """Close the browser, if this session launched one."""
        if self._browser is not None:
            await self._browser.close()
        if self._playwright is not None:
            await self._playwright.stop()
        self._page = self._browser = self._playwright = None

    async def __aenter__(self) -> BrowserSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()


def browser_toolset(
    session: BrowserSession,
    *,
    allow_writes: bool = True,
    allow_submit: bool = False,
) -> list[Tool]:
    """The browser tools, bound to ``session``.

    Opening and reading are always included. Clicking and typing come with
    ``allow_writes``; submitting is opt-in with ``allow_submit`` and carries the
    ``browser-submit`` label, so it is the one to gate. ``browser_click``
    refuses a control that submits a form, with or without ``allow_submit``.
    """

    @tool(name="browser_open", labels=READ_LABELS, idempotent=True)
    async def browser_open(url: str) -> str:
        """Open a web page and return its title, address and text."""
        page = await session.open(url)
        text = await page.inner_text("body")
        return f"{await page.title()} ({page.url})\n\n{session.excerpt(text)}"

    @tool(name="browser_read", labels=READ_LABELS, idempotent=True)
    async def browser_read(selector: str = "body") -> str:
        """Return the visible text of the element matching a CSS selector."""
        page = await session.page()
        await session.ensure_allowed()
        return session.excerpt(await page.inner_text(selector))

    @tool(name="browser_click", labels=WRITE_LABELS)
    async def browser_click(selector: str) -> str:
        """Click the element matching a CSS selector."""
        page = await session.page()
        await session.ensure_allowed()
        if await session.submits_a_form(selector):
            if allow_submit:
                raise BrowserError(f"{selector} submits a form: use browser_submit for it")
            raise BrowserError(f"{selector} submits a form, which these tools do not do")
        await page.click(selector)
        await session.ensure_allowed()
        return f"clicked {selector}; the page is at {page.url}"

    @tool(name="browser_type", labels=WRITE_LABELS)
    async def browser_type(selector: str, text: str) -> str:
        """Type text into the input matching a CSS selector, replacing its value."""
        page = await session.page()
        await session.ensure_allowed()
        await page.fill(selector, text)
        await session.ensure_allowed()
        return f"typed into {selector}"

    @tool(name="browser_submit", labels=SUBMIT_LABELS)
    async def browser_submit(selector: str) -> str:
        """Submit a form by clicking its submit control; returns the resulting page."""
        page = await session.page()
        await session.ensure_allowed()
        await page.click(selector)
        await session.ensure_allowed()
        text = await page.inner_text("body")
        return f"submitted with {selector}; the page is at {page.url}\n\n{session.excerpt(text)}"

    tools = [browser_open, browser_read]
    if allow_writes:
        tools += [browser_click, browser_type]
    if allow_submit:
        tools.append(browser_submit)
    return tools


__all__ = [
    "READ_LABELS",
    "SUBMIT_LABELS",
    "WRITE_LABELS",
    "BrowserError",
    "BrowserSession",
    "browser_toolset",
]
