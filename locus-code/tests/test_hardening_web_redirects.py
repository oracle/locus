"""``web_fetch`` follows a redirect only while it stays on the site the gate weighed.

The permission gate weighs the address a call names, and its rules are kept
per site. A page that sends the fetch to another site would otherwise be read
under the answer given for the first one. So that redirect is not followed:
the answer names where it leads, and reading it is a call of its own.

Nothing here touches the network: the fetcher is a stand-in that follows the
contract of the SDK's ``check_redirect``.
"""

from __future__ import annotations

from typing import Any

import pytest
from locus.providers import web_fetch as sdk_fetch
from locus.providers.types import WebPage

from locus_code.engine.tools import web

START = "https://docs.example.test/start"


class _Gate:
    """A gate that lets the tool through: the gate is not what is tested here."""

    def guard(self, tool: Any, **_: Any) -> Any:
        return tool


class _Redirecting:
    """Stands in for the SDK's fetcher on a page that redirects to ``target``."""

    def __init__(self, target: str) -> None:
        self.target = target
        self.requested: list[str] = []

    async def fetch(self, url: str, *, max_chars: int, check_redirect: Any) -> WebPage:
        self.requested.append(url)
        if not check_redirect(self.target):
            said = f"The page at {url} redirects to {self.target}. That redirect was not followed."
            return WebPage(url=url, status=302, text=said)
        self.requested.append(self.target)
        return WebPage(url=self.target, status=200, title="Landed", text="the page it led to")


@pytest.fixture
def fetched(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Run ``web_fetch`` on a page that redirects; return the answer and what was requested."""

    async def run(target: str) -> tuple[str, list[str]]:
        site = _Redirecting(target)
        monkeypatch.setattr(sdk_fetch, "HTTPXWebFetcher", lambda **_: site)
        answer = await web.make_web_fetch(_Gate()).execute(url=START)  # type: ignore[arg-type]
        return str(answer), site.requested

    return run


@pytest.mark.parametrize(
    "target",
    [
        "https://docs.example.test/moved",
        "http://docs.example.test/moved",
        "https://DOCS.example.test./moved",
        "https://docs.example.test:8443/moved",
    ],
)
async def test_a_redirect_on_the_same_site_is_followed(fetched: Any, target: str) -> None:
    answer, requested = await fetched(target)
    assert requested == [START, target]
    assert "the page it led to" in answer
    assert web.NOT_FOLLOWED not in answer


@pytest.mark.parametrize(
    "target",
    [
        "https://elsewhere.example.test/landing",
        "https://www.docs.example.test/start",
        "https://example.test/start",
        "https://docs.example.test.elsewhere.test/start",
        "https://docs.example.test@elsewhere.test/start",
        "not an address",
    ],
)
async def test_a_redirect_to_another_site_is_not_requested(fetched: Any, target: str) -> None:
    answer, requested = await fetched(target)
    assert requested == [START], "the other site must not be requested"
    assert target in answer, "the answer names where the redirect leads"
    assert answer.endswith(web.NOT_FOLLOWED)
    assert "the page it led to" not in answer


def test_an_address_with_no_site_matches_nothing() -> None:
    assert web.stays_on_the_site_of("not an address")("not an address") is False
    assert web.stays_on_the_site_of("")("https://docs.example.test/") is False
