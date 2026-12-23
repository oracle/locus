# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""A tab named in ``extra.hidden_tabs`` is built but kept off the tab row.

The other pages do not show it and do not lead into it; a page of the tab
still shows it. The names on the list have to be tabs of the ``nav``, so a
tab that is renamed does not come back on the tab row unnoticed.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml
from hooks import hidden_tabs


ROOT = Path(__file__).resolve().parents[2]


def _tab(title: str) -> SimpleNamespace:
    return SimpleNamespace(title=title)


def _page(tab: SimpleNamespace | None, **links: Any) -> SimpleNamespace:
    return SimpleNamespace(
        ancestors=[_tab("A group"), tab] if tab else [],
        previous_page=links.get("previous"),
        next_page=links.get("next"),
    )


def _site() -> tuple[SimpleNamespace, dict[str, Any], SimpleNamespace, SimpleNamespace]:
    code, concepts = _tab("Locus Code"), _tab("Concepts")
    nav = SimpleNamespace(items=[code, concepts], homepage="home")
    config = {"extra": {"hidden_tabs": ["Locus Code"]}}
    return nav, config, code, concepts


def _titles(nav: Any) -> list[str]:
    return [item.title for item in nav.items]


def test_another_page_does_not_show_a_hidden_tab() -> None:
    nav, config, _, concepts = _site()
    context = hidden_tabs.on_page_context({"nav": nav}, _page(concepts), config, nav)
    assert _titles(context["nav"]) == ["Concepts"]
    assert context["nav"].homepage == "home"
    assert _titles(nav) == ["Locus Code", "Concepts"], "the site's own nav is left whole"


def test_the_home_page_does_not_show_a_hidden_tab() -> None:
    nav, config, _, _ = _site()
    context = hidden_tabs.on_page_context({"nav": nav}, _page(None), config, nav)
    assert _titles(context["nav"]) == ["Concepts"]


def test_a_page_of_a_hidden_tab_still_shows_it() -> None:
    nav, config, code, _ = _site()
    context = hidden_tabs.on_page_context({"nav": nav}, _page(code), config, nav)
    assert context["nav"] is nav


def test_another_page_does_not_lead_into_a_hidden_tab() -> None:
    nav, config, code, concepts = _site()
    neighbour = _page(concepts)
    page = _page(concepts, previous=_page(code), next=neighbour)
    hidden_tabs.on_page_context({"nav": nav}, page, config, nav)
    assert page.previous_page is None
    assert page.next_page is neighbour


def test_a_page_of_a_hidden_tab_leads_out_of_it() -> None:
    nav, config, code, concepts = _site()
    out = _page(concepts)
    page = _page(code, next=out)
    hidden_tabs.on_page_context({"nav": nav}, page, config, nav)
    assert page.next_page is out


def test_the_not_found_page_does_not_show_a_hidden_tab() -> None:
    nav, config, _, _ = _site()
    context = hidden_tabs.on_template_context({"nav": nav}, "404.html", config)
    assert _titles(context["nav"]) == ["Concepts"]


def test_with_nothing_hidden_every_page_shows_every_tab() -> None:
    nav, _, _, concepts = _site()
    for config in ({}, {"extra": {}}, {"extra": {"hidden_tabs": []}}):
        context = hidden_tabs.on_page_context({"nav": nav}, _page(concepts), config, nav)
        assert context["nav"] is nav
        assert hidden_tabs.on_template_context({"nav": nav}, "404.html", config)["nav"] is nav


def _config_block(name: str) -> Any:
    """One top-level block of mkdocs.yml, read apart from the tagged values around it."""
    text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    block = re.search(rf"^{name}:\n(?:(?:[ \t#-].*)?\n)*", text, flags=re.MULTILINE)
    assert block, f"mkdocs.yml has no {name} block"
    return yaml.safe_load(block.group(0))[name]


def test_the_hidden_tabs_are_tabs_of_the_nav_and_the_hook_is_on() -> None:
    tabs = {name for tab in _config_block("nav") for name in tab}
    listed = _config_block("extra").get("hidden_tabs") or []
    assert set(listed) <= tabs, f"extra.hidden_tabs names no tab of the nav: {set(listed) - tabs}"
    if listed:
        assert "hooks/hidden_tabs.py" in _config_block("hooks")
