# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The sidebar of a tab and the tab's landing page tell the same story.

A reader meets the pages of a tab twice: in the sidebar, and on the landing
page the tab opens with. When the two disagree, a page is easy to find in
one and lost in the other. The rules:

* A tab is its landing page followed by named groups. No page sits loose
  between groups.
* How-to and Concepts: the landing page is written from the sidebar when the
  site is built (``hooks/section_pages.py``), so the two cannot differ. What
  is left to hold here is that the page asks for it, and that a group the
  page presents in its own words has every page linked, in the group's order.
* API reference: the sidebar's groups are the landing page's ``##``
  sections, with the same names in the same order, and each group holds the
  pages its section links, in the same order.

So a page added to a tab has to be placed in a group, and a group added to a
tab has to be given a sentence on the landing page.

A tab can also be the address of the other site built from this repository
(Locus Code); ``tests/docs/test_two_sites.py`` holds that site to the same
idea.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

#: Tabs whose landing page is written by hand, its sections the sidebar's groups one for one.
SECTIONED = {
    "API reference": "api/index.md",
}

#: Tabs whose landing page is written from the sidebar, and the layout each asks for.
GENERATED = {
    "How-to": ("how-to/index.md", "{{ locus_section }}"),
    "Concepts": ("concepts/index.md", "{{ locus_section groups }}"),
}

_LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")


def _nav() -> dict[str, list[Any]]:
    text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    # The config carries !!python/name tags; the nav below them is plain YAML.
    nav = yaml.safe_load(text[text.index("\nnav:") :])["nav"]
    # A tab that is an address, not a list of pages, leads to the other site.
    return {name: items for tab in nav for name, items in tab.items() if isinstance(items, list)}


def _pages(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [page for item in node for page in _pages(item)]
    return [page for value in node.values() for page in _pages(value)]


def _split(items: list[Any]) -> tuple[list[str], list[tuple[str, list[Any]]], list[str]]:
    """The pages before the first group, the groups, and the pages after the first group."""
    before: list[str] = []
    groups: list[tuple[str, list[Any]]] = []
    loose: list[str] = []
    for item in items:
        value = item if isinstance(item, str) else next(iter(item.values()))
        if isinstance(value, list):
            groups.append((next(iter(item)), value))
        elif groups:
            loose.append(value)
        else:
            before.append(value)
    return before, groups, loose


def _own_index(children: list[Any]) -> str | None:
    """The landing page of a group that has one: a first child given as a bare ``index.md`` path."""
    first = children[0]
    if isinstance(first, str) and posixpath.basename(first) == "index.md":
        return first
    return None


def _links(line: str, page: str) -> list[str]:
    base = posixpath.dirname(page)
    return [posixpath.normpath(posixpath.join(base, href)) for href in _LINK.findall(line)]


def _sections(page: str, within: set[str]) -> list[tuple[str, list[str]]]:
    """``(heading, pages of the tab it links, in order)`` for each ``##`` section of a landing page."""
    out: list[tuple[str, list[str]]] = []
    for line in (DOCS / page).read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            seen = out[-1][1]
            seen.extend(p for p in _links(line, page) if p in within and p not in seen)
    return out


# ------------------------------------------------------------------ every tab


@pytest.mark.parametrize("tab", sorted(_nav()))
def test_a_tab_is_a_landing_page_followed_by_groups(tab: str) -> None:
    before, groups, loose = _split(_nav()[tab])
    assert len(before) == 1, f"{tab} opens with one landing page, not {before}"
    assert groups, f"{tab} has no groups"
    assert loose == [], f"{tab}: pages outside any group: {loose}"


@pytest.mark.parametrize("tab", sorted(_nav()))
def test_a_page_is_listed_once_in_the_groups_below_start_here(tab: str) -> None:
    """``Start here`` is a reading path and may repeat a page; the groups after it may not."""
    _, groups, _ = _split(_nav()[tab])
    pages = [page for name, children in groups if name != "Start here" for page in _pages(children)]
    twice = sorted({page for page in pages if pages.count(page) > 1})
    assert twice == []


# ------------------------------------------------- API reference: one for one


@pytest.mark.parametrize("tab", sorted(SECTIONED))
def test_the_sidebar_groups_are_the_sections_of_the_landing_page(tab: str) -> None:
    landing = SECTIONED[tab]
    items = _nav()[tab]
    before, groups, _ = _split(items)
    assert before == [landing]
    within = set(_pages(items))
    sections = [(name, pages) for name, pages in _sections(landing, within) if pages]
    assert [name for name, _ in sections] == [name for name, _ in groups]
    for (name, linked), (_, children) in zip(sections, groups, strict=True):
        index = _own_index(children)
        expected = [index] if index else _pages(children)
        assert linked == expected, f"{tab} / {name}: the landing page and the sidebar differ"


# ------------------------------------- How-to and Concepts: from the sidebar


def _front_matter(page: str) -> tuple[dict[str, Any], str]:
    _, settings, body = (DOCS / page).read_text(encoding="utf-8").split("---\n", 2)
    return yaml.safe_load(settings), body


@pytest.mark.parametrize("tab", sorted(GENERATED))
def test_the_landing_page_is_written_from_the_sidebar(tab: str) -> None:
    landing, token = GENERATED[tab]
    before, _, _ = _split(_nav()[tab])
    assert before == [landing]
    _, body = _front_matter(landing)
    assert body.splitlines().count(token) == 1


@pytest.mark.parametrize("tab", sorted(GENERATED))
def test_a_group_the_page_presents_itself_has_every_page_linked_in_order(tab: str) -> None:
    """``section_skip`` leaves a group out of what is written; the page then owes its pages."""
    landing, token = GENERATED[tab]
    settings, body = _front_matter(landing)
    _, groups, _ = _split(_nav()[tab])
    by_name = dict(groups)
    above = body[: body.index(token)]
    linked = [page for line in above.splitlines() for page in _links(line, landing)]
    for name in settings.get("section_skip") or []:
        pages = _pages(by_name[name])
        assert [page for page in linked if page in pages] == pages, name


def test_concepts_presents_its_reading_path_itself() -> None:
    settings, _ = _front_matter("concepts/index.md")
    assert settings["section_skip"] == ["Start here"]
