# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The slash commands page has a filter field and a button for each group.

``docs/javascripts/table-filter.js`` puts a field above the tables of a page
that asks for it with ``table_filter``. With ``table_filter: groups`` it adds
a button for each heading of the first table's level that introduces a table,
when there are three to eight of them. The script runs in the reader's
browser, so this holds what it depends on: the page asks for the buttons, the
page template passes that on, the tables come under a number of headings the
script turns into buttons, and the stylesheet styles every class the script
sets.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
SCRIPT = (DOCS / "javascripts" / "table-filter.js").read_text(encoding="utf-8")
STYLES = (DOCS / "stylesheets" / "locus.css").read_text(encoding="utf-8")
COMMANDS = DOCS / "code" / "commands.md"

_HEADING = re.compile(r"^(#{2,4}) (.+)$")
_RULE = re.compile(r"^\|[-: |]+\|$")


def _limit(name: str) -> int:
    return int(re.search(rf"const {name} = (\d+);", SCRIPT).group(1))  # type: ignore[union-attr]


def _table_headings(path: Path) -> list[tuple[int, str]]:
    """``(level, words)`` of the heading that introduces each table of a page, in order."""
    found: list[tuple[int, str]] = []
    last: tuple[int, str] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        heading = _HEADING.match(line)
        if heading:
            last = (len(heading.group(1)), heading.group(2).strip())
        elif _RULE.match(line.strip()) and last is not None:
            found.append(last)
            last = None
    return found


def test_the_slash_commands_page_asks_for_the_field_and_the_buttons() -> None:
    settings = yaml.safe_load(COMMANDS.read_text(encoding="utf-8").split("---\n", 2)[1])

    assert settings["table_filter"] == "groups"


def test_the_page_template_tells_the_script_which_of_the_two_a_page_asked_for() -> None:
    template = (ROOT / "overrides" / "main.html").read_text(encoding="utf-8")

    assert "'groups' if page.meta.table_filter == 'groups' else 'page'" in template
    assert 'asked.content === "groups"' in SCRIPT


def test_no_other_page_asks_for_buttons_it_was_not_looked_at_with() -> None:
    """Buttons leave out a table under a heading of another level; a page is checked before it asks."""
    asking = [
        path.relative_to(DOCS).as_posix()
        for path in sorted(DOCS.rglob("*.md"))
        if re.search(r"^table_filter: groups$", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]

    assert asking == ["code/commands.md"]


def test_its_tables_come_under_a_number_of_headings_the_script_turns_into_buttons() -> None:
    headings = _table_headings(COMMANDS)
    level = headings[0][0]
    groups = [words for depth, words in headings if depth == level]

    assert _limit("GROUPS_MIN") <= len(groups) <= _limit("GROUPS_MAX"), groups
    assert groups[0] == "Start in a project"
    assert len(set(groups)) == len(groups)


def test_the_stylesheet_styles_every_class_the_script_sets() -> None:
    classes = set(re.findall(r'"(locus-table-filter[\w-]*)"', SCRIPT))
    classes |= set(re.findall(r'"(locus-filter-hidden)"', SCRIPT))

    assert {"locus-table-filter--groups", "locus-table-filter__group"} <= classes
    assert sorted(name for name in classes if f".{name}" not in STYLES) == []


def test_the_button_that_is_on_is_told_apart_without_colour_alone() -> None:
    """``aria-pressed`` says it to a screen reader; the rule that draws it reads the same attribute."""
    assert 'setAttribute("aria-pressed"' in SCRIPT
    assert '.locus-table-filter__group[aria-pressed="true"]' in STYLES
