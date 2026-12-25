# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A browser the agent drives: the person's own Chrome, or one of its own.

``web_fetch`` reads a public page. It cannot read a page behind a sign-in, an
internal site, or a page a script draws. The browser tools can: they work a
real browser through the SDK's browser session (:mod:`locus.tools.browser`),
which needs Playwright in the Python the engine runs on. How it gets there
differs by the way Locus Code was installed, so the message names that Python
and the page that has the command for each way.

Which browser is the ``browser`` setting's to say:

- ``{"connect": "http://127.0.0.1:9222"}`` attaches to a Chrome that is
  already running with its debugging port open. The agent works in a tab of
  its own there, signed in to whatever the person is signed in to. What it
  clicks and types there, it does as the person: those calls ask first in
  every mode, auto included, until the person allows them for the session or
  with a permission rule.
- without ``connect`` the session starts a Chromium of its own, signed in to
  nothing (``python -m playwright install chromium``, run with the engine's
  Python, puts it on the machine).
  ``{"headless": false}`` shows its window.

``{"allowedDomains": [...]}`` keeps the pages to those hosts, and ``false``
turns the tools off.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import sys
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from locus.core.media import encode_image
from locus.harness import KIND_EXEC, KIND_NETWORK, KIND_READ
from locus.tools.decorator import Tool, tool

from locus_code.engine.permissions import ACTS_AS_THE_PERSON

if TYPE_CHECKING:
    from locus_code.engine.permissions import PermissionGate
    from locus_code.engine.settings import Settings

#: The tools, as the model names them. A subagent does not get them: there is
#: one page, and two agents steering it would each see the other's moves.
NAMES = (
    "browser_open",
    "browser_read",
    "browser_links",
    "browser_screenshot",
    "browser_tabs",
    "browser_click",
    "browser_type",
)
PAGE_CHARS = 12_000
MAX_LINKS = 150
ACTION_MS = 20_000
#: How often, and how far apart, a running browser is asked to answer.
CONNECT_TRIES = 3
CONNECT_PAUSE = 1.0
#: How long a page is given to finish drawing itself after it has loaded.
SETTLE_MS = 4_000
#: Where the command that adds Playwright is given for each way of installing.
BROWSER_DOCS = "https://locusagents.ai/code/tools/#browser"
NEEDS_PLAYWRIGHT = (
    f"the browser tools need Playwright in the Python the engine runs on ({sys.executable}). "
    f"The command for each way of installing Locus Code is on {BROWSER_DOCS}"
)

_LINKS_SCRIPT = """() => Array.from(document.querySelectorAll('a[href]')).map(a => [
  (a.innerText || a.getAttribute('aria-label') || a.title || '').trim().replace(/\\s+/g, ' ')
    .slice(0, 120),
  a.href,
])"""


def installed() -> bool:
    """Whether Playwright and the SDK's browser session can be imported."""
    try:
        return (
            importlib.util.find_spec("playwright") is not None
            and importlib.util.find_spec("locus.tools.browser") is not None
        )
    except (ImportError, ValueError):
        return False


def for_session(settings: Settings, problems: list[str]) -> Browser | None:
    """The browser a session's tools drive, or ``None`` when there are none."""
    config = settings.browser
    if config.get("enabled") is False:
        return None
    if not installed():
        if config:
            problems.append(f"settings: browser is set, but {NEEDS_PLAYWRIGHT}")
        return None
    return Browser(config)


class Browser:
    """One browser page for a session: opened on first use, closed with it."""

    def __init__(
        self,
        config: dict[str, Any],
        page_factory: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        from locus.tools.browser import BrowserSession

        self.connect = str(config.get("connect") or "").strip() or None
        domains = config.get("allowedDomains")
        allowed = [d for d in domains if isinstance(d, str)] if isinstance(domains, list) else None
        self.session = BrowserSession(
            allowed_domains=allowed or None,
            # The browser is the tool for a page web_fetch refuses: one on this
            # machine or on an internal site. Each address goes through the
            # permission gate, and allowedDomains narrows it further.
            block_private=False,
            headless=config.get("headless") is not False,
            timeout_ms=ACTION_MS,
            max_text_chars=PAGE_CHARS,
            page_factory=page_factory or (self._attach if self.connect else None),
        )
        #: One call at a time: there is one page.
        self.turn = asyncio.Lock()
        self._playwright: Any = None
        self._remote: Any = None
        self._tab: Any = None

    @property
    def as_the_person(self) -> bool:
        """Whether the page is in the person's own browser, signed in as them."""
        return self.connect is not None

    def describe(self) -> str:
        if self.connect:
            return (
                "the user's own Chrome, in a tab of your own, signed in to whatever they are "
                "signed in to"
            )
        return "a browser of your own, signed in to nothing"

    async def _attach(self) -> Any:
        """A new tab in the browser that answers at ``self.connect``."""
        from locus.tools.browser import BrowserError

        address = self.connect or ""
        failed: Exception | None = None
        for attempt in range(CONNECT_TRIES):
            if attempt:
                await asyncio.sleep(CONNECT_PAUSE)
            try:
                playwright, remote = await _dial(address)
                break
            except ImportError as exc:
                raise BrowserError(NEEDS_PLAYWRIGHT) from exc
            except Exception as exc:
                # A browser busy with many tabs can miss the first knock.
                failed = exc
        else:
            raise BrowserError(
                f"no browser answers at {address} ({_why(failed or Exception())}). Start "
                "Chrome with its debugging port open (--remote-debugging-port), or change the "
                "browser setting. A page that needs no sign-in can be read with web_fetch."
            ) from failed
        context = remote.contexts[0] if remote.contexts else await remote.new_context()
        tab = await context.new_page()
        tab.set_default_timeout(ACTION_MS)
        self._playwright, self._remote, self._tab = playwright, remote, tab
        return tab

    async def tabs(self) -> list[tuple[str, str]]:
        """``(title, address)`` of every open tab, the agent's own included."""
        page = await self.session.page()
        pages = (
            [p for context in self._remote.contexts for p in context.pages]
            if self._remote is not None
            else list(page.context.pages)
        )
        found = []
        for other in pages:
            try:
                found.append((str(await other.title()), str(other.url)))
            except Exception:
                continue
        return found

    async def close(self) -> None:
        """Close the agent's tab and let go of the browser. The person's stays open."""
        tab, playwright = self._tab, self._playwright
        self._tab = self._remote = self._playwright = None
        try:
            if tab is not None:
                await tab.close()
        except Exception:
            pass
        try:
            if playwright is not None:
                await playwright.stop()
            await self.session.close()
        except Exception:
            pass


async def _dial(address: str) -> tuple[Any, Any]:
    """Playwright, and the browser that answers at ``address``."""
    from playwright.async_api import async_playwright

    playwright = await async_playwright().start()
    try:
        return playwright, await playwright.chromium.connect_over_cdp(address)
    except BaseException:
        await playwright.stop()
        raise


def _why(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    return lines[0] if lines else type(exc).__name__


async def _settled(page: Any) -> None:
    """Give a page that scripts draw a moment to finish. A busy page is read as it is."""
    with contextlib.suppress(Exception):
        await page.wait_for_load_state("networkidle", timeout=SETTLE_MS)


async def _where(page: Any) -> str:
    return f"{await page.title()} ({page.url})"


async def _text(page: Any, selector: str, offset: int) -> str:
    text = str(await page.inner_text(selector))
    start = max(0, offset)
    part = text[start : start + PAGE_CHARS]
    left = len(text) - start - len(part)
    more = (
        f"\n[... {left:,} more characters: browser_read(offset={start + len(part)}) for the rest]"
        if left > 0
        else ""
    )
    return f"{await _where(page)}\n\n{part.strip() or '(no text)'}{more}"


async def _links(page: Any, contains: str) -> str:
    """The links on ``page`` whose words or address contain ``contains``, one to a line."""
    wanted = (contains or "").lower()
    seen: dict[str, str] = {}
    for words, address in await page.evaluate(_LINKS_SCRIPT):
        if not str(address).startswith(("http://", "https://")) or address in seen:
            continue
        if wanted and wanted not in f"{words} {address}".lower():
            continue
        seen[address] = words
    lines = [f"- {words or '(no words)'} — {address}" for address, words in seen.items()]
    head = f"{await _where(page)}\n{len(lines)} links"
    if len(lines) > MAX_LINKS:
        head += f", the first {MAX_LINKS} shown: narrow it with contains"
    return "\n".join([head, *lines[:MAX_LINKS]])


def make_tools(browser: Browser, gate: PermissionGate, sees: Callable[[], bool]) -> list[Tool]:
    """The browser tools, each behind the permission gate."""
    session = browser.session

    async def on_page(work: Callable[[Any], Awaitable[str]]) -> str:
        async with browser.turn:
            try:
                return await work(await session.page())
            except Exception as exc:
                return f"Error: {_why(exc)}"

    async def browser_open(url: str) -> str:
        """Open a web page in the browser and return its title, address and text.

        For a page web_fetch cannot read: one behind a sign-in, an internal
        site, a page drawn by scripts. The page stays open for the other
        browser tools. A long page is cut: browser_read has the rest.

        Args:
            url: The full address, starting with http:// or https://.
        """

        async def work(page: Any) -> str:
            session.check_url(url)
            await page.goto(url, wait_until="domcontentloaded")
            await _settled(page)
            await session.ensure_allowed()
            return await _text(page, "body", 0)

        return await on_page(work)

    async def browser_read(selector: str = "body", offset: int = 0) -> str:
        """Return the text of the open page, or of one part of it.

        Args:
            selector: A CSS selector for the part to read. The whole page by default.
            offset: Start this many characters in, to continue a long page.
        """
        return await on_page(lambda page: _text(page, selector or "body", int(offset or 0)))

    async def browser_links(contains: str = "") -> str:
        """List the links on the open page: what each says and where it leads.

        To follow a link, open its address with browser_open.

        Args:
            contains: Only links whose words or address contain this, any case.
        """
        return await on_page(lambda page: _links(page, contains))

    async def browser_screenshot() -> str:
        """Take a picture of the open page as it looks now, to see what the text does not say."""

        async def work(page: Any) -> str:
            if not sees():
                return (
                    "Error: the model in use cannot see pictures. Read the page with "
                    "browser_read instead."
                )
            shot = await page.screenshot(type="jpeg", quality=60)
            return f"{await _where(page)}{encode_image(shot, 'image/jpeg')}"

        return await on_page(work)

    async def browser_tabs() -> str:
        """List the tabs open in the browser: title and address of each."""

        async def work(page: Any) -> str:
            tabs = await browser.tabs()
            lines = [f"- {title or '(untitled)'} — {address}" for title, address in tabs]
            return "\n".join([f"{len(lines)} tabs", *lines])

        return await on_page(work)

    async def browser_click(selector: str) -> str:
        """Click something on the open page: a button, a tab, a menu.

        To follow a plain link, prefer browser_open with its address.

        Args:
            selector: A CSS selector, or text=The words on it.
        """

        async def work(page: Any) -> str:
            await page.click(selector)
            await _settled(page)
            await session.ensure_allowed()
            return f"Clicked {selector}. The page is now: {await _where(page)}"

        return await on_page(work)

    async def browser_type(selector: str, text: str, submit: bool = False) -> str:
        """Type into a field on the open page, replacing what it holds.

        Args:
            selector: A CSS selector for the field, or text=The words on it.
            text: What to type.
            submit: Press Enter afterwards, to send a search or a form.
        """

        async def work(page: Any) -> str:
            await page.fill(selector, text)
            if submit is not True:
                return f"Typed into {selector}."
            await page.press(selector, "Enter")
            await _settled(page)
            await session.ensure_allowed()
            return f"Typed into {selector} and pressed Enter. The page is now: {await _where(page)}"

        return await on_page(work)

    acts = frozenset({ACTS_AS_THE_PERSON}) if browser.as_the_person else frozenset()

    def address(arguments: dict[str, Any]) -> str:
        return str(arguments.get("url", ""))

    def target(arguments: dict[str, Any]) -> str:
        return str(arguments.get("selector", ""))

    made = [
        gate.guard(tool(name="browser_open")(browser_open), kind=KIND_NETWORK, asset=address),
        # The page is already open: reading it fetches nothing new.
        gate.guard(
            tool(name="browser_read", read_only=True)(browser_read), kind=KIND_READ, asset=target
        ),
        gate.guard(
            tool(name="browser_links", read_only=True)(browser_links),
            kind=KIND_READ,
            asset=lambda arguments: str(arguments.get("contains", "")),
        ),
        gate.guard(
            tool(name="browser_screenshot", read_only=True)(browser_screenshot),
            kind=KIND_READ,
            asset=lambda arguments: "",
        ),
        # In the person's browser this names every page they have open.
        gate.guard(
            tool(name="browser_tabs", read_only=True)(browser_tabs),
            kind=KIND_NETWORK,
            asset=lambda arguments: "",
        ),
        gate.guard(
            tool(name="browser_click")(browser_click), kind=KIND_EXEC, asset=target, tags=acts
        ),
        gate.guard(
            tool(name="browser_type")(browser_type), kind=KIND_EXEC, asset=target, tags=acts
        ),
    ]
    assert tuple(t.name for t in made) == NAMES
    return made
