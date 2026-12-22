# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""mkdocs hook: tabs that are built but kept off the tab row.

``extra.hidden_tabs`` in ``mkdocs.yml`` names tabs of the ``nav``. Their pages
are built and reached by their address, and the ``nav`` keeps them in their
groups. What changes is what the other pages show: their tab row and drawer
leave a hidden tab out, and their previous and next links do not lead into
one. A page of a hidden tab still shows its own tab and sidebar, so a reader
who is there can move around.

Taking the name off the list puts the tab back; nothing else has to change.
"""

from __future__ import annotations

import copy
from typing import Any


def hidden_tabs(config: Any) -> frozenset[str]:
    """The tab names ``extra.hidden_tabs`` lists."""
    return frozenset((config.get("extra") or {}).get("hidden_tabs") or ())


def tab_of(page: Any) -> str | None:
    """The name of the tab a page sits in, or ``None`` for a page outside the tabs."""
    ancestors = getattr(page, "ancestors", None) or []
    return ancestors[-1].title if ancestors else None


def without(nav: Any, names: frozenset[str]) -> Any:
    """A copy of ``nav`` whose top level leaves out the tabs in ``names``."""
    shown = copy.copy(nav)
    shown.items = [item for item in nav.items if getattr(item, "title", None) not in names]
    return shown


def on_page_context(context: dict[str, Any], page: Any, config: Any, nav: Any) -> dict[str, Any]:
    names = hidden_tabs(config) - {tab_of(page)}
    if not names:
        return context
    context["nav"] = without(nav, names)
    for side in ("previous_page", "next_page"):
        other = getattr(page, side, None)
        if other is not None and tab_of(other) in names:
            setattr(page, side, None)
    return context


def on_template_context(context: dict[str, Any], template_name: str, config: Any) -> dict[str, Any]:
    names = hidden_tabs(config)
    if names and context.get("nav") is not None:
        context["nav"] = without(context["nav"], names)
    return context
