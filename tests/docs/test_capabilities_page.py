# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The capabilities page links every concept page and every how-to guide.

``docs/capabilities.md`` is the one table of what the SDK ships and where each
part is documented. A page added to the Concepts or How-to tab without a row
here leaves the table short, so every such page has to be linked from it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
PAGE = "capabilities.md"
LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)\s]*)?\)")

#: Tabs whose pages describe what the SDK does.
TABS = ("Concepts", "How-to")
#: Groups that are not capabilities: the project's own pages, the research
#: write-ups and the scenario pages, which link the concept pages themselves.
SKIPPED_GROUPS = frozenset({"Research", "Project", "Use cases"})
#: Guides for readers arriving from another framework.
MIGRATION_GUIDES = "how-to/coming-from-"


def _pages(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [page for item in node for page in _pages(item)]
    if isinstance(node, dict):
        return [
            page
            for group, value in node.items()
            if group not in SKIPPED_GROUPS
            for page in _pages(value)
        ]
    return []


def _capability_pages() -> list[str]:
    text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    # The config carries !!python/name tags; the nav below them is plain YAML.
    nav = yaml.safe_load(text[text.index("\nnav:") :])["nav"]
    tabs = [tab[name] for tab in nav for name in tab if name in TABS]
    pages = dict.fromkeys(_pages(tabs))
    return [
        page
        for page in pages
        if page != PAGE and not page.endswith("index.md") and not page.startswith(MIGRATION_GUIDES)
    ]


def _linked() -> set[str]:
    text = (ROOT / "docs" / PAGE).read_text(encoding="utf-8")
    return set(LINK.findall(text))


def test_the_nav_has_the_tabs_this_test_reads() -> None:
    pages = _capability_pages()

    assert "concepts/agent.md" in pages
    assert "how-to/command-line.md" in pages
    assert len(pages) > 60


@pytest.mark.parametrize("page", _capability_pages())
def test_the_capabilities_page_links_the_page(page: str) -> None:
    assert page in _linked(), (
        f"docs/{PAGE} does not link {page}: add a row or a sentence that names what the page covers"
    )


def test_every_link_on_the_capabilities_page_names_a_page() -> None:
    missing = sorted(link for link in _linked() if not (ROOT / "docs" / link).is_file())

    assert not missing, f"docs/{PAGE} links pages that do not exist: {missing}"
