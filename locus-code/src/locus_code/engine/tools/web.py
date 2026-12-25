# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``web_fetch`` and ``web_search``."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from locus.harness import KIND_NETWORK
from locus.tools import tool

from locus_code.engine.knowledge import LocusDocs, about_locus
from locus_code.engine.permissions import PermissionGate
from locus_code.engine.tools.base import FETCH_CHARS
from locus_code.engine.websearch import SearchError, WebSearch

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

#: The HTTP status codes that send a client to another address.
_REDIRECT_FIRST = 300
_REDIRECT_LAST = 399


#: What the model is told when a page sends the fetch to another site.
NOT_FOLLOWED = (
    "\n\n[A redirect to another site is not followed. To read that page, call web_fetch "
    "with its address.]"
)


def site_of(url: str) -> str:
    """The host ``url`` names, in the one spelling two addresses are compared in."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return ""
    return (host or "").rstrip(".").lower()


def stays_on_the_site_of(url: str) -> Callable[[str], bool]:
    """Whether a redirect of the fetch of ``url`` may be followed.

    The gate weighed one address: the one the call names. Its rules are kept
    per site, so a redirect is followed only while it stays on that site. One
    that leaves is not requested: the answer names where it leads, and reading
    that page is a call of its own, weighed by the gate like any other.
    """
    asked = site_of(url)

    def stays(target: str) -> bool:
        return bool(asked) and site_of(target) == asked

    return stays


def make_web_fetch(gate: PermissionGate) -> Tool:
    """The ``web_fetch`` tool: one page as text, through the gate."""

    async def web_fetch(url: str) -> str:
        """Fetch a web page and return its text.

        For documentation, a changelog, an issue the user linked. The page is
        returned as plain text and cut when it is long. It is fetched without
        a sign-in, and addresses on a private network are refused: a page
        behind a sign-in or on an internal site is for browser_open, when
        that tool is offered. A redirect to another site is not followed: the
        answer names where it leads.

        Args:
            url: The page's full address, starting with https://.
        """
        from locus.providers.web_fetch import HTTPXWebFetcher

        try:
            page = await HTTPXWebFetcher(timeout_seconds=20, block_private=True).fetch(
                url, max_chars=FETCH_CHARS, check_redirect=stays_on_the_site_of(url)
            )
        except Exception as exc:
            return f"Error: could not fetch {url}: {exc}"
        head = f"{page.title}\n{page.url} (HTTP {page.status})\n\n" if page.title else ""
        cut = "\n\n[the page is longer; this is its beginning]" if page.truncated else ""
        # A fetch that ends on a redirect ended at one that was not followed.
        left = NOT_FOLLOWED if _REDIRECT_FIRST <= page.status <= _REDIRECT_LAST else ""
        return f"{head}{page.text}{cut}{left}"

    made = tool(name="web_fetch", read_only=True)(web_fetch)
    return gate.guard(
        made, kind=KIND_NETWORK, asset=lambda arguments: str(arguments.get("url", ""))
    )


def make_web_search(
    search: WebSearch,
    docs: LocusDocs,
    gate: PermissionGate,
    on_usage: Callable[[dict[str, int]], None] | None = None,
) -> Tool:
    """The ``web_search`` tool. A question about Locus goes to its documentation."""

    async def web_search(query: str, max_results: int = 5, everywhere: bool = False) -> str:
        """Search the web and return what was found, with the pages it came from.

        For facts that change or that you do not know: a library's current
        version, an error message, a recent change. Open a source with
        web_fetch when the summary is not enough. A question about Locus is
        answered from the official Locus documentation, not the wider web.

        Args:
            query: What to search for, in plain words.
            max_results: How many sources to list, 10 at most.
            everywhere: For a Locus question, also search the wider web.
        """
        if not isinstance(query, str) or len(query.strip()) < 2:
            return "Error: give the words to search for."
        most = max_results if isinstance(max_results, int) and 0 < max_results <= 10 else 5
        official = ""
        if about_locus(query):
            official = await docs.search(query, most)
            if not official.startswith(("No section", "Error:")) and everywhere is not True:
                return (
                    f"{official}\n\n[This is a question about Locus, so it was answered from "
                    "the Locus documentation. Call again with everywhere=true for the wider web.]"
                )
        try:
            found = await search.search(query.strip(), max_results=most)
        except SearchError as exc:
            return f"{official}\n\nError: {exc}" if official else f"Error: {exc}"
        if on_usage is not None and found.usage:
            on_usage(found.usage)
        if official:
            return f"{official}\n\nFrom the wider web:\n{found.as_text()}"
        return found.as_text()

    made = tool(name="web_search", read_only=True)(web_search)
    return gate.guard(
        made, kind=KIND_NETWORK, asset=lambda arguments: str(arguments.get("query", ""))
    )
