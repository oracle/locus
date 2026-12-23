# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The frame of a documentation page: what the theme overrides render.

``overrides/partials/`` replaces five of Material's partials. Three of them
decide something from the page they are given, and a wrong decision shows on
every page of both sites, so they are rendered here against small stand-ins
for MkDocs' navigation objects:

* ``path.html``: the place line over a page's title;
* ``tabs-item.html``: which tab leads to the other site;
* ``page-end.html``: the previous and the next page, and the edit line.

The templates are loaded the way MkDocs loads them: the override folder
first, then Material's own templates.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jinja2
import material
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "overrides"
MATERIAL = Path(material.__file__).parent / "templates"


class _Lang:
    """Material's ``lang`` macro namespace: the two strings these partials ask for."""

    _TEXT = {"footer": "Footer", "footer.previous": "Previous", "footer.next": "Next"}

    def t(self, key: str) -> str:
        return self._TEXT.get(key, key)


def _env() -> jinja2.Environment:
    env = jinja2.Environment(  # noqa: S701 - MkDocs renders its themes without autoescape
        loader=jinja2.FileSystemLoader([str(OVERRIDES), str(MATERIAL)])
    )
    env.filters["url"] = lambda value: value if value.startswith("http") else f"/{value}"
    return env


def _page(title: str, url: str, **kwargs: Any) -> SimpleNamespace:
    values = {
        "title": title,
        "url": url,
        "children": None,
        "is_page": True,
        "is_link": False,
        "is_index": False,
        "is_homepage": False,
        "ancestors": [],
        "meta": {},
        "previous_page": None,
        "next_page": None,
        "edit_url": None,
        "active": False,
    }
    values.update(kwargs)
    return SimpleNamespace(**values)


def _section(title: str, children: list[Any]) -> SimpleNamespace:
    return SimpleNamespace(
        title=title, children=children, is_page=False, is_link=False, active=False
    )


def _config(site: str = "code") -> SimpleNamespace:
    return SimpleNamespace(
        extra=SimpleNamespace(site=site, homepage="https://example.test/"),
        repo_url="https://github.com/oracle/locus",
    )


def _render(template: str, **context: Any) -> str:
    context.setdefault("config", _config())
    context.setdefault("lang", _Lang())
    context.setdefault("features", ["navigation.footer"])
    context.setdefault("nav", SimpleNamespace(homepage=None))
    return _env().get_template(template).render(**context)


def _crumbs(html: str) -> list[tuple[str, str | None]]:
    """The place line as (text, address) pairs; the page itself has no address."""
    items = re.findall(r'<li class="md-path__item[^"]*"[^>]*>(.*?)</li>', html, re.DOTALL)
    out = []
    for item in items:
        href = re.search(r'href="([^"]*)"', item)
        text = re.sub(r"<[^>]+>", "", item).strip()
        out.append((text, href.group(1) if href else None))
    return out


def test_the_place_line_names_the_tab_the_group_and_the_page() -> None:
    first = _page("Permissions", "permissions/")
    page = _page("Permission modes", "permission-modes/")
    group = _section("Stay in control", [first, page])
    tab = _section("Guides", [_section("Understand it", [_page("How it works", "how/")]), group])
    page.ancestors = [group, tab]

    html = _render("partials/path.html", page=page)

    assert _crumbs(html) == [
        ("Guides", "/how/"),
        ("Stay in control", "/permissions/"),
        ("Permission modes", None),
    ]
    assert 'aria-current="page"' in html


def test_a_page_that_opens_a_tab_is_not_listed_under_itself() -> None:
    landing = _page("Concepts", "concepts/", is_index=True)
    tab = _section("Concepts", [landing])
    landing.ancestors = [tab]

    html = _render("partials/path.html", page=landing)

    assert _crumbs(html) == [("Home", "https://example.test/"), ("Concepts", None)]


def test_a_page_outside_every_tab_is_placed_under_home() -> None:
    html = _render("partials/path.html", page=_page("Legal notices", "legal/"))

    assert _crumbs(html) == [("Home", "https://example.test/"), ("Legal notices", None)]


def test_the_home_page_has_no_place_line() -> None:
    html = _render("partials/path.html", page=_page("Locus", "", is_homepage=True))

    assert "md-path" not in html


def test_only_the_tab_that_leaves_the_site_is_marked() -> None:
    template = _env().get_template("partials/tabs-item.html")
    context = {"features": ["navigation.tabs"]}
    inside = _section("Guides", [_page("How it works", "how/")])
    away = SimpleNamespace(
        title="Locus SDK",
        url="https://example.test/",
        children=None,
        is_page=False,
        is_link=True,
        active=False,
    )

    module = template.make_module(context)

    assert "md-tabs__item--away" not in str(module.render(inside))
    assert "md-tabs__item--away" in str(module.render(away))


def test_the_page_end_links_the_previous_and_the_next_page() -> None:
    page = _page(
        "Permission modes",
        "permission-modes/",
        previous_page=_page("Permissions", "permissions/"),
        next_page=_page("Automatic mode", "auto-mode/"),
        edit_url="https://github.com/oracle/locus/edit/main/docs/code/permission-modes.md",
    )

    html = _render("partials/page-end.html", page=page)

    assert re.search(
        r'locus-pn__link--prev" href="/permissions/">.*?<b>Permissions</b>', html, re.DOTALL
    )
    assert re.search(
        r'locus-pn__link--next" href="/auto-mode/">.*?<b>Automatic mode</b>', html, re.DOTALL
    )
    assert 'href="https://github.com/oracle/locus/edit/main/docs/code/permission-modes.md"' in html
    assert "issues/new?title=Docs%3A%20Permission%20modes" in html
    assert "Locus Code documentation" in html


def test_the_first_page_keeps_the_next_card_on_the_right() -> None:
    page = _page("Overview", "overview/", next_page=_page("Quickstart", "quickstart/"))

    html = _render("partials/page-end.html", page=page, config=_config("sdk"))

    assert "locus-pn__link--prev" not in html
    assert "locus-pn__link--next" in html
    assert "Locus SDK documentation" in html


@pytest.mark.parametrize(
    "page",
    [
        _page("Locus", "", is_homepage=True, next_page=_page("Quickstart", "quickstart/")),
        _page("Legal", "legal/", meta={"hide": ["footer"]}, next_page=_page("About", "about/")),
    ],
    ids=["home page", "a page that hides its footer"],
)
def test_no_page_end_where_a_page_asks_for_none(page: SimpleNamespace) -> None:
    assert "locus-page-end" not in _render("partials/page-end.html", page=page)


def _rules(css: str, selector: str) -> list[str]:
    """The declarations of every rule in the stylesheet with exactly this selector."""
    return re.findall(rf"(?m)^\s*{re.escape(selector)} \{{([^}}]*)\}}", css)


def test_header_row_narrows_the_search_field_and_never_a_tab() -> None:
    """The row holds more than fits beside the SDK site's five tabs.

    A tab that is allowed to shrink keeps its text and runs under the search
    field, so the tabs keep their width and the field is the part that narrows.
    """
    css = (ROOT / "docs" / "stylesheets" / "locus.css").read_text(encoding="utf-8")

    tabs = [rule for rule in _rules(css, ".locus-header .md-tabs") if "flex:" in rule]
    field = [rule for rule in _rules(css, ".locus-search") if "flex:" in rule]

    assert len(tabs) == 1
    assert "flex: none;" in tabs[0]
    assert len(field) == 1
    assert "flex: 0 1 12.5rem;" in field[0]
    assert "min-width:" in field[0]


def test_header_brand_has_no_tooltip_over_the_product_name() -> None:
    header = (OVERRIDES / "partials" / "header.html").read_text(encoding="utf-8")
    brand = re.search(r"<a [^>]*locus-brand[^>]*>", header)
    assert brand is not None
    assert "title=" not in brand.group(0)
    assert "aria-label=" in brand.group(0)


@pytest.mark.parametrize("tag", ["h2", "h3"])
def test_a_phone_size_of_a_heading_follows_the_size_it_replaces(tag: str) -> None:
    """Two rules of the same weight: the later one wins.

    A size for a phone that stands before the size for every width changes
    nothing, and a section heading is then as large as the page's title.
    """
    css = (ROOT / "docs" / "stylesheets" / "locus.css").read_text(encoding="utf-8")
    selector = f".md-typeset {tag} {{"

    every_width = css.index(f"\n{selector}\n")
    phone = [
        block.start()
        for block in re.finditer(r"@media \(max-width: 48em\) \{.*?\n\}", css, re.DOTALL)
        if re.search(rf"^\s+{re.escape(selector)} font-size:", block.group(0), re.MULTILINE)
    ]

    assert len(phone) == 1
    assert phone[0] > every_width


def _palette() -> list[dict[str, Any]]:
    """The colour schemes of both sites: the Locus Code config inherits this block."""
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    theme = re.search(r"^theme:.*\n(?:[ #\-].*\n|\n)*", config, re.MULTILINE)
    assert theme is not None
    palette: list[dict[str, Any]] = yaml.safe_load(theme.group(0))["theme"]["palette"]
    return palette


def test_a_first_visit_opens_in_the_dark_scheme() -> None:
    """Material opens on the first scheme, unless a media query hands the choice to the system."""
    palette = _palette()

    assert [option["scheme"] for option in palette] == ["slate", "default"]
    assert not any("media" in option for option in palette)
    code = yaml.safe_load((ROOT / "mkdocs.code.yml").read_text(encoding="utf-8"))
    assert "palette" not in code.get("theme", {})


def test_the_toggle_says_what_a_press_does() -> None:
    names = {option["scheme"]: option["toggle"]["name"] for option in _palette()}
    assert names == {"slate": "Switch to light mode", "default": "Switch to dark mode"}


def test_a_stored_choice_is_read_before_it_is_applied() -> None:
    """A choice stored under the three-way toggle names a media query no position has.

    Material's script looks that position up and fails on a visitor who has
    one stored, so the header rewrites the stored choice ahead of it.
    """
    header = (OVERRIDES / "partials" / "header.html").read_text(encoding="utf-8")

    rewrite = header.index('__md_set("__palette"')
    apply = header.index('{% include "partials/javascripts/palette.html" %}')

    assert rewrite < apply
    assert '"(prefers-color-scheme: light)" ? "default" : "slate"' in header


def test_the_browser_bar_opens_on_the_dark_page_and_follows_the_scheme() -> None:
    """A browser takes the first theme-color tag, so the page writes one and keeps it right.

    Material adds a tag of its own from the header's background, and the
    header of this frame has none: its tag would name a transparent colour.
    """
    main = (OVERRIDES / "main.html").read_text(encoding="utf-8")
    header = (OVERRIDES / "partials" / "header.html").read_text(encoding="utf-8")
    css = (ROOT / "docs" / "stylesheets" / "locus.css").read_text(encoding="utf-8")

    tags = re.findall(r'<meta name="theme-color"[^>]*>', main)
    dark = re.search(r"--md-default-bg-color:\s+(#[0-9A-Fa-f]{6});", css)

    assert dark is not None
    assert tags == [f'<meta name="theme-color" content="{dark.group(1)}">']
    assert 'document.querySelector("meta[name=theme-color]")' in header
    assert 'attributeFilter: ["data-md-color-scheme"]' in header


def _recording_script() -> str:
    return (ROOT / "docs" / "javascripts" / "term-picture.js").read_text(encoding="utf-8")


def _frame_css() -> str:
    return (ROOT / "docs" / "stylesheets" / "locus.css").read_text(encoding="utf-8")


def test_a_recording_that_stands_still_can_be_started() -> None:
    """Paused, at its end or under reduced motion, a recording has a button over it.

    A recording that does not move, with nothing to press, reads as one that is broken.
    """
    script = _recording_script()
    css = _frame_css()

    # The controls are added whatever the system asks for.
    set_up = script[script.index("function setUp(figure)") : script.index("function state()")]
    assert "reduced.matches) return" not in set_up
    assert "if (reduced.matches) standStill();\n    else run();" in script
    assert 'play.className = "locus-term__play";' in script
    # Play takes the still out of the picture's choice, so the recording is what shows.
    assert 'source.media = "not all";' in script

    # Paused, the first screen takes the picture's place.
    stand = script[script.index("function standStill()") : script.index("function run()")]
    assert "show(still(first));" in stand
    assert 'const first = image.getAttribute("src");' in script
    # The button over the frame is not there while the recording plays.
    assert "\n  display: none;\n" in _rules(css, ".md-typeset .locus-term__play")
    # The button over the frame is there in both states in which nothing moves.
    still = 'figure.locus-term:is([data-state="paused"], [data-state="ended"])'
    play = _rules(css, f".md-typeset {still} .locus-term__play")
    assert len(play) == 1
    assert "position: absolute;" in play[0]
    assert "display: inline-flex;" in play[0]


def test_a_recording_plays_once_and_is_then_offered_again() -> None:
    """The file stops by itself; the script knows its length and changes the words.

    A browser does not say when an animated image has ended.
    """
    script = _recording_script()

    assert 'const WORDS = { playing: "Pause", paused: "Play", ended: "Play again" };' in script
    assert "const length = Number(figure.dataset.seconds) * 1000 || 0;" in script
    assert "timer = window.setTimeout(end, length + SLACK);" in script
    assert 'function end() {\n      set("ended");' in script
    # A figure that does not say how long it runs is never given an end.
    assert 'if (!length || !seen || state() !== "playing") return;' in script
    # Each start is asked for with an address of its own: a browser starts an
    # animated image again only when its address is new.
    assert 'moving.srcset = address + "#play-" + LOAD + "-" + starts;' in script
    assert script.count("starts += 1;") == 1


def test_a_recording_plays_on_every_load_of_its_page() -> None:
    """A browser may keep an animated image where it left it.

    One that has played to its end then shows its last frame, standing still,
    on the next page that names the same address: a reload, the page come back
    to, or the other site's home page. So the address a page is written with
    is never the one shown: the first start asks for an address of its own too.
    """
    script = _recording_script()
    set_up = script.index("function setUp(figure)")

    # The first start is a start like any other, with a new address.
    assert "if (reduced.matches) standStill();\n    else run();" in script
    run = script[script.index("function run()") : script.index("function look()")]
    assert "starts += 1;" in run
    assert "if (" not in run
    # The mark is new on every page load, and its count goes on over the page
    # changes that keep the document: an address is never asked for twice.
    assert "const LOAD = Date.now().toString(36);" in script[:set_up]
    assert "let starts = 0;" in script[:set_up]
    assert "starts = 0" not in script[set_up:]


def test_a_recording_back_in_view_before_its_end_is_started_again() -> None:
    """Out of view one browser goes on with an animated image and another holds it.

    Started again when it comes back, the recording ends at the same time in each,
    so the button that offers it again never stands over a picture that still moves.
    """
    script = _recording_script()
    look = script[script.index("function look()") : script.index('toggle.addEventListener("click"')]

    assert "const now = inView && !document.hidden;" in look
    assert "away = true;" in look
    assert "if (image.complete && unseen) run();" in look
    assert 'document.addEventListener("visibilitychange", look);' in script
    # A recording at its end, or paused, stays as it is.
    assert 'if (!length || state() !== "playing") return;' in look


def test_the_buttons_of_a_recording_are_the_red_of_the_first_button() -> None:
    """A press is what the page asks for there, so the button is the one colour that says so.

    The hover is the deep red of the site, never pink.
    """
    css = _frame_css()
    home = (ROOT / "docs" / "stylesheets" / "home.css").read_text(encoding="utf-8")

    first = re.search(r"\.md-typeset \.lh a\.lh-btn--primary \{([^}]*)\}", home)
    assert first is not None
    fill = re.search(r"background: (#[0-9A-F]{6});", first.group(1))
    edge = re.search(r"border-color: (#[0-9A-F]{6});", first.group(1))
    assert fill is not None
    assert edge is not None

    buttons = re.search(
        r"\.md-typeset \.locus-term__toggle,\n\.md-typeset \.locus-term__play \{([^}]*)\}", css
    )
    assert buttons is not None
    pause = _rules(home, ".lh-pause")
    assert len(pause) == 1
    for rule in (buttons.group(1), pause[0]):
        assert f"background: {fill.group(1)};" in rule
        assert f"border: 1px solid {edge.group(1)};" in rule
        assert "color: #FFFFFF;" in rule

    hovers = [
        re.search(
            r"\.md-typeset \.locus-term__toggle:hover,\n"
            r"\.md-typeset \.locus-term__toggle:focus-visible,\n"
            r"\.md-typeset \.locus-term__play:hover,\n"
            r"\.md-typeset \.locus-term__play:focus-visible \{([^}]*)\}",
            css,
        ),
        re.search(r"\.lh-pause:hover,\n\.lh-pause:focus-visible \{([^}]*)\}", home),
    ]
    for hover in hovers:
        assert hover is not None
        assert f"background: {edge.group(1)};" in hover.group(1)
    # No rule of a page paints a recording's button another colour.
    assert not re.search(r"locus-term__(toggle|play)[^{]*\{", home)


def test_a_recording_at_its_end_stands_on_a_still_of_its_last_frame() -> None:
    """A browser may play an animated image slower than it was made.

    The button that offers the recording again would then stand over a picture
    that still moves, so at the end a still takes the picture's place.
    """
    script = _recording_script()
    end = script[script.index("function end()") : script.index("// The recording's one play")]

    assert 'const last = figure.dataset.end || "";' in script
    assert "const frame = still(last);" in end
    assert "show(frame);" in end
    # A figure that names no still keeps its picture, which stands on its own last frame.
    assert "if (!last) return;" in end
    # The still is asked for before the end, so that it is there when the end comes.
    assert "Math.max(length - AHEAD, 0)" in script


def test_a_recording_started_again_starts_at_its_first_frame() -> None:
    """A browser starts an animated image again only while the image is laid out.

    So the picture is never taken out of the page: what is not shown is unseen,
    in the same cell as what is. Taken out, a recording that was paused goes on
    from where it was, and one at its end does not start at all.
    """
    script = _recording_script()
    css = _frame_css()

    assert 'one.classList.toggle("locus-term__off", one !== screen);' in script
    assert (
        "hidden" not in script[script.index("function show(") : script.index("function uncover()")]
    )
    off = _rules(css, ".md-typeset .locus-term__off")
    assert off == ["\n  visibility: hidden;\n"]
    cell = re.search(
        r"\.md-typeset \.locus-term__stage > picture,\n"
        r"\.md-typeset \.locus-term__stage > \.locus-term__still \{\n  grid-area: 1 / 1;\n\}",
        css,
    )
    assert cell is not None
    assert not re.search(r"locus-term[^{]*picture[^{]*\{[^}]*display: none", css)
    # The picture is shown again when it has been loaded anew, so that no frame
    # of the play before is seen between the still and the first frame.
    run = script[script.index("function run()") : script.index("function look()")]
    assert "uncovering = window.setTimeout(uncover, UNCOVER);" in run
    assert "show(picture)" not in run
    assert "if (uncovering) uncover();" in script


_FIGURE = re.compile(
    r'<figure class="locus-term"(?P<attributes>[^>]*)>(?P<body>.*?)</figure>', re.DOTALL
)
_RECORDING = re.compile(r'srcset="(?P<folder>[^"]*?)(?P<name>[\w-]+)-animated\.avif"')
_IMAGES = ROOT / "docs" / "code" / "img"


def _picture_size(picture: Path) -> tuple[int, int]:
    """The width and height an AVIF file states for its picture (its ``ispe`` box)."""
    data = picture.read_bytes()
    start = data.index(b"ispe") + 8  # the box's name, then its version and flags
    width, height = struct.unpack(">II", data[start : start + 8])
    return width, height


def _recordings() -> list[tuple[str, str, str, str]]:
    """Each recording on a page: the page, its name, its folder as written, the figure's attributes."""
    found = []
    for page in sorted((ROOT / "docs").rglob("*.md")):
        for figure in _FIGURE.finditer(page.read_text(encoding="utf-8")):
            recording = _RECORDING.search(figure["body"])
            if recording:
                where = page.relative_to(ROOT).as_posix()
                found.append((where, recording["name"], recording["folder"], figure["attributes"]))
    return found


def test_every_recording_on_a_page_says_how_long_it_runs_and_names_its_last_frame() -> None:
    """Without its length a recording is never offered again; without the still it may still move."""
    recordings = _recordings()
    assert recordings

    for where, name, folder, attributes in recordings:
        assert re.search(r'data-seconds="\d+(\.\d)?"', attributes), where
        # The still is named beside the recording, in the same folder as the page writes it.
        assert f'data-end="{folder}{name}-end.avif"' in attributes, where
        still = _IMAGES / f"{name}-end.avif"
        assert still.is_file(), where
        assert _picture_size(still) == _picture_size(_IMAGES / f"{name}-animated.avif"), where


def test_no_still_of_a_last_frame_is_left_without_its_recording() -> None:
    stills = {still.name.removesuffix("-end.avif") for still in _IMAGES.glob("*-end.avif")}
    recordings = {
        one.name.removesuffix("-animated.avif") for one in _IMAGES.glob("*-animated.avif")
    }

    assert stills == recordings
