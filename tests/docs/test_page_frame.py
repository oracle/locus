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


def test_a_recording_that_stands_still_can_be_started() -> None:
    """Paused, or under reduced motion, a recording is a still with a Play button over it.

    A still with nothing to press reads as a recording that is broken.
    """
    script = (ROOT / "docs" / "javascripts" / "term-picture.js").read_text(encoding="utf-8")
    css = (ROOT / "docs" / "stylesheets" / "locus.css").read_text(encoding="utf-8")

    # The controls are added whatever the system asks for.
    set_up = script[script.index("function setUp(figure)") : script.index("function standStill()")]
    assert "reduced" not in set_up
    assert "if (reduced.matches) standStill();" in script
    assert 'play.className = "locus-term__play";' in script
    # Play takes the still out of the picture's choice, so the recording is what shows.
    assert 'source.media = "not all";' in script

    # The still and its button show only while the recording stands still.
    assert re.search(
        r"\.md-typeset \.locus-term__paused,\n"
        r"\.md-typeset figure\.locus-term\[data-paused\] picture \{\n  display: none;\n\}",
        css,
    )
    shown = _rules(css, ".md-typeset figure.locus-term[data-paused] .locus-term__paused")
    assert len(shown) == 1
    assert "display: block;" in shown[0]
    play = _rules(css, ".md-typeset .locus-term__play")
    assert len(play) == 1
    assert "position: absolute;" in play[0]
    # A hover is the deep red of the site, never pink.
    hover = re.search(
        r"\.md-typeset \.locus-term__play:hover,\n"
        r"\.md-typeset \.locus-term__play:focus-visible \{([^}]*)\}",
        css,
    )
    assert hover is not None
    assert "background: #C74634;" in hover.group(1)
