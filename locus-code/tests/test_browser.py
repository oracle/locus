# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The browser tools, on a page that is not a real browser."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from locus.harness import KIND_EXEC, KIND_NETWORK, KIND_READ

from conftest import RecordingHost
from locus_code.engine import browser as browser_mod
from locus_code.engine import pictures
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.permissions import ACTS_AS_THE_PERSON, Pending
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings

JPEG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffd9")
OWN_CHROME = {"browser": {"connect": "http://127.0.0.1:9"}}


class Page:
    """What the tools ask of a Playwright page, and a record of what they did."""

    def __init__(self, text: str = "Hello.") -> None:
        self.url = "about:blank"
        self.text = text
        self.links = [
            ["Blog guidelines", "https://wiki.example.com/blog/guidelines"],
            ["Blog guidelines", "https://wiki.example.com/blog/guidelines"],
            ["Home", "https://wiki.example.com/"],
            ["Mail us", "mailto:someone@example.com"],
        ]
        self.did: list[tuple[str, ...]] = []
        self.context = self
        self.pages = [self]

    def set_default_timeout(self, _: int) -> None:
        return None

    async def new_page(self) -> Page:
        return self

    async def close(self) -> None:
        self.did.append(("close",))

    async def goto(self, url: str, **_: Any) -> None:
        self.url = url
        self.did.append(("goto", url))

    async def wait_for_load_state(self, *_: Any, **__: Any) -> None:
        return None

    async def title(self) -> str:
        return "Wiki"

    async def inner_text(self, selector: str) -> str:
        return self.text if selector == "body" else f"part {selector}"

    async def evaluate(self, script: str) -> Any:
        return self.links

    async def click(self, selector: str) -> None:
        self.did.append(("click", selector))

    async def fill(self, selector: str, text: str) -> None:
        self.did.append(("fill", selector, text))

    async def press(self, selector: str, key: str) -> None:
        self.did.append(("press", selector, key))

    async def screenshot(self, **_: Any) -> bytes:
        return JPEG


class AllowAll:
    def guard(self, tool: Any, **_: Any) -> Any:
        return tool


def tools_on(page: Page, config: dict[str, Any] | None = None, *, sees: bool = True) -> Any:
    async def factory() -> Page:
        return page

    browser = browser_mod.Browser(config or {}, page_factory=factory)
    made = browser_mod.make_tools(browser, AllowAll(), lambda: sees)  # type: ignore[arg-type]
    return {tool.name: tool.fn for tool in made}


async def test_a_page_is_opened_read_to_its_end_and_its_links_listed() -> None:
    page = Page("word " * 3_000)
    tools = tools_on(page)

    opened = await tools["browser_open"]("https://wiki.example.com/blog")
    assert opened.startswith("Wiki (https://wiki.example.com/blog)")
    assert "3,000 more characters: browser_read(offset=12000)" in opened

    rest = await tools["browser_read"](offset=12_000)
    assert rest.count("word") == 600 and "more characters" not in rest
    assert await tools["browser_read"](selector="#main") == (
        "Wiki (https://wiki.example.com/blog)\n\npart #main"
    )

    links = await tools["browser_links"]()
    assert "2 links" in links, "each address once, and only pages"
    assert "- Blog guidelines — https://wiki.example.com/blog/guidelines" in links
    assert "mailto:" not in links
    assert "1 links" in await tools["browser_links"](contains="GUIDE")


async def test_clicking_and_typing_say_where_the_page_went() -> None:
    page = Page()
    tools = tools_on(page)
    await tools["browser_open"]("https://wiki.example.com/")

    assert "Clicked text=Next. The page is now: Wiki" in await tools["browser_click"]("text=Next")
    assert await tools["browser_type"]("#q", "blog") == "Typed into #q."
    assert "pressed Enter" in await tools["browser_type"]("#q", "blog", submit=True)
    assert page.did[1:] == [
        ("click", "text=Next"),
        ("fill", "#q", "blog"),
        ("fill", "#q", "blog"),
        ("press", "#q", "Enter"),
    ]


async def test_a_page_that_may_not_be_opened_is_refused_in_words() -> None:
    page = Page()
    tools = tools_on(page, {"allowedDomains": ["example.com"]})

    assert "Wiki" in await tools["browser_open"]("https://wiki.example.com/")
    elsewhere = await tools["browser_open"]("https://other.test/")
    assert elsewhere.startswith("Error:") and "allowed domains" in elsewhere
    assert (await tools["browser_open"]("file:///etc/passwd")).startswith("Error: only http")
    assert page.did == [("goto", "https://wiki.example.com/")], "nothing else was opened"


async def test_a_screenshot_is_a_picture_only_for_a_model_that_sees() -> None:
    shot = await tools_on(Page())["browser_screenshot"]()
    assert pictures.count(shot) == 1 and shot.startswith("Wiki (about:blank)")

    blind = await tools_on(Page(), sees=False)["browser_screenshot"]()
    assert blind.startswith("Error:") and "browser_read" in blind and pictures.count(blind) == 0


async def test_the_tabs_of_the_browser_are_listed() -> None:
    assert await tools_on(Page())["browser_tabs"]() == "1 tabs\n- Wiki — about:blank"


class Remote:
    """A running browser, as Playwright hands it over once it answers."""

    def __init__(self, page: Page) -> None:
        self.contexts = [page]

    async def stop(self) -> None:
        return None


async def test_a_running_browser_that_misses_the_first_knock_is_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page, knocks = Page(), []

    async def dial(address: str) -> tuple[Any, Any]:
        knocks.append(address)
        if len(knocks) == 1:
            raise TimeoutError("the browser did not answer in time")
        return Remote(page), Remote(page)

    monkeypatch.setattr(browser_mod, "_dial", dial)
    monkeypatch.setattr(browser_mod, "CONNECT_PAUSE", 0)
    browser = browser_mod.Browser(OWN_CHROME["browser"])
    made = browser_mod.make_tools(browser, AllowAll(), lambda: True)  # type: ignore[arg-type]
    tools = {tool.name: tool.fn for tool in made}

    assert "Wiki" in await tools["browser_open"]("https://wiki.example.com/")
    assert knocks == ["http://127.0.0.1:9"] * 2
    await browser.close()
    assert page.did[-1] == ("close",), "its own tab is closed, the browser is left running"


async def test_a_browser_that_never_answers_is_an_error_that_says_what_to_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def dial(address: str) -> tuple[Any, Any]:
        raise ConnectionRefusedError("connect ECONNREFUSED 127.0.0.1:9")

    monkeypatch.setattr(browser_mod, "_dial", dial)
    monkeypatch.setattr(browser_mod, "CONNECT_PAUSE", 0)
    browser = browser_mod.Browser(OWN_CHROME["browser"])
    made = browser_mod.make_tools(browser, AllowAll(), lambda: True)  # type: ignore[arg-type]
    (opened,) = [tool.fn for tool in made if tool.name == "browser_open"]

    said = await opened("https://wiki.example.com/")
    assert said.startswith("Error: no browser answers at http://127.0.0.1:9 (connect ECONNREFUSED")
    assert "--remote-debugging-port" in said and "web_fetch" in said


async def start(project: Path, home: Path, settings: dict[str, Any], mode: str) -> Session:
    (home / "settings.json").write_text(json.dumps(settings))
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.set_mode(mode)
    return session


async def test_in_the_persons_own_browser_acting_asks_whatever_the_mode(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod, "installed", lambda: True)
    session = await start(project, home, OWN_CHROME, "auto")
    assert set(browser_mod.NAMES) <= set(session.status()["tools"])
    assert session.browser is not None and session.browser.as_the_person
    assert "the user's own Chrome" in session.system_prompt
    assert "Never send, post, submit" in session.system_prompt

    acts = frozenset({ACTS_AS_THE_PERSON})
    click = Pending(tool="browser_click", arguments={"selector": "x"}, kind=KIND_EXEC, tags=acts)
    opened = Pending(tool="browser_open", arguments={"url": "https://a.test/"}, kind=KIND_NETWORK)
    read = Pending(tool="browser_read", arguments={}, kind=KIND_READ)

    asked = session.gate.decide(click)
    assert asked.outcome == "ask" and "signed in as you" in asked.reason, "auto mode included"
    assert session.gate.decide(opened).outcome == "allow"
    session.gate.allow_for_session("browser_click")
    assert session.gate.decide(click).outcome == "allow", "the person said so for the session"

    await session.set_mode("plan")
    assert session.gate.decide(opened).outcome == "ask", "research goes on in plan mode"
    assert session.gate.decide(read).outcome == "allow"
    type_ = Pending(tool="browser_type", arguments={"selector": "x"}, kind=KIND_EXEC, tags=acts)
    assert session.gate.decide(type_).outcome == "deny", "acting waits for the plan"
    await session.close()


async def test_in_a_browser_of_its_own_the_mode_decides(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod, "installed", lambda: True)
    session = await start(project, home, {}, "auto")
    assert session.browser is not None and not session.browser.as_the_person
    assert "signed in to nothing" in session.system_prompt
    assert "Never send, post, submit" not in session.system_prompt

    click = Pending(tool="browser_click", arguments={"selector": "x"}, kind=KIND_EXEC)
    assert session.gate.decide(click).outcome == "allow"
    await session.close()


async def test_without_playwright_there_are_no_browser_tools(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod, "installed", lambda: False)
    plain = await start(project, home, {}, "default")
    assert not set(browser_mod.NAMES) & set(plain.status()["tools"])
    assert not any("Playwright" in problem for problem in plain.problems), "nobody asked for one"
    assert "# Browser" not in plain.system_prompt
    await plain.close()

    asked = await start(project, home, OWN_CHROME, "default")
    assert any("browser is set" in p and "Playwright" in p for p in asked.problems)
    await asked.close()


def test_the_message_names_the_engines_python_and_no_command_that_cannot_work() -> None:
    """Locus Code is not installed with pip from an index, so no pip line is given."""
    said = browser_mod.NEEDS_PLAYWRIGHT
    assert sys.executable in said
    assert browser_mod.BROWSER_DOCS in said
    assert "pip install" not in said


async def test_the_settings_can_turn_the_browser_off(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod, "installed", lambda: True)
    session = await start(project, home, {"browser": False}, "default")
    assert session.browser is None
    assert not set(browser_mod.NAMES) & set(session.status()["tools"])
    await session.close()


def test_an_untrusted_folder_cannot_point_the_browser_anywhere(project: Path) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(json.dumps(OWN_CHROME))

    held = load_settings(project, trusted=False)
    assert held.browser == {} and "browser settings" in " ".join(held.withheld)
    assert load_settings(project, trusted=True).browser == OWN_CHROME["browser"]


def test_the_note_on_the_browser_says_whose_it_is() -> None:
    assert prompt_mod.browser_note(None) == ""
    own = browser_mod.Browser({})
    assert "a browser of your own" in prompt_mod.browser_note(own)
