# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""mkdocs hook: a section's landing page lists the section as the ``nav`` has it.

``{{ locus_section }}`` on a line of its own, in the page that opens a section
of the ``nav`` (its ``index.md``), becomes the groups of that section in the
sidebar's order. Each group is a heading with the number of its pages, a
sentence about the group, and one card for each page: the page's name as the
``nav`` has it, linked, and a sentence that says what the page is for.

The page says the sentences, the ``nav`` says the rest::

    ---
    section_groups:
      Understand it: What happens in a turn, and how to get good results.
    section_cards:
      how-it-works.md: One turn, step by step.
    ---

``section_groups`` is keyed by a group's name. ``section_cards`` is keyed by a
page's path from the docs folder; a page it leaves out is described by its own
``description``. A key that names no group or no page of the section stops the
build, and so does a group or a page left without a sentence: a landing page
that has drifted from the sidebar is the thing this hook is here to prevent.

Pages that sit in the section outside any group come first, without a heading.

Three things a larger section needs:

* ``{{ locus_section groups }}`` writes one card for each group in place of
  one for each page: the group's name, its sentence, and its pages as a line
  of links. No page needs a sentence then.
* A group that opens on a page of its own (its first entry is an
  ``index.md``) is one wide card that leads to that page, with the group's
  other pages as a line of links below it. Only that page needs a sentence.
* ``section_skip`` names groups to leave out, for a group the page presents
  in its own words.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import Any

from mkdocs.utils import meta as mkdocs_meta


#: ``{{ locus_section }}`` or ``{{ locus_section groups }}``, alone on its line.
TOKEN = re.compile(r"^[ \t]*\{\{\s*locus_section(?:\s+(groups))?\s*\}\}[ \t]*$", re.MULTILINE)

_FIRST_HEADING = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)


class SectionPageError(RuntimeError):
    """A landing page and the ``nav`` do not agree."""


def _is_page(item: Any) -> bool:
    return bool(getattr(item, "is_page", False))


def _is_section(item: Any) -> bool:
    return bool(getattr(item, "is_section", False))


def pages_of(section: Any) -> list[Any]:
    """Every page under ``section``, in the sidebar's order, links to other sites left out."""
    found: list[Any] = []
    for child in getattr(section, "children", None) or []:
        if _is_page(child):
            found.append(child)
        elif _is_section(child):
            found.extend(pages_of(child))
    return found


def groups_of(
    section: Any, landing: Any, skip: frozenset[str] = frozenset()
) -> list[tuple[str | None, list[Any]]]:
    """The groups of ``section`` as ``(name, pages)``; ``None`` names the pages outside a group."""
    loose: list[Any] = []
    groups: list[tuple[str | None, list[Any]]] = []
    for child in getattr(section, "children", None) or []:
        if child is landing:
            continue
        if _is_page(child):
            loose.append(child)
        elif _is_section(child) and child.title not in skip:
            groups.append((child.title, pages_of(child)))
    if loose:
        groups.insert(0, (None, loose))
    return groups


def opens_on(pages: list[Any]) -> Any | None:
    """The page a group opens on, where it has one of its own: an ``index.md`` as its first entry."""
    first = pages[0] if pages else None
    if first is not None and posixpath.basename(first.file.src_uri) == "index.md":
        return first
    return None


def _front_matter(page: Any) -> tuple[str, dict[str, Any]]:
    path = Path(page.file.abs_src_path)
    body, data = mkdocs_meta.get_data(path.read_text(encoding="utf-8-sig"))
    return body, data


def title_of(page: Any) -> str:
    """A page's name: the ``nav``'s, else its ``title``, else its first heading."""
    named = getattr(page, "title", None)
    if named:
        return str(named)
    body, data = _front_matter(page)
    if data.get("title"):
        return str(data["title"])
    heading = _FIRST_HEADING.search(body)
    if heading:
        return heading.group(1)
    raise SectionPageError(f"{page.file.src_uri} has no name: no nav title, no title, no heading")


def _sentence(page: Any, cards: dict[str, str], landing: Any) -> str:
    uri = page.file.src_uri
    if uri in cards:
        return str(cards[uri]).strip()
    described = _front_matter(page)[1].get("description")
    if described:
        return str(described).strip()
    raise SectionPageError(
        f"{landing.file.src_uri}: {uri} has no sentence. Give it one under section_cards, "
        "or a description of its own."
    )


def _count(pages: list[Any]) -> str:
    return "1 page" if len(pages) == 1 else f"{len(pages)} pages"


def render(landing: Any, layout: str = "pages") -> str:
    """The Markdown that stands in for the token on ``landing``.

    ``layout`` is ``"pages"`` for a card for each page, ``"groups"`` for a card for each group.
    """
    section = getattr(landing, "parent", None)
    children = getattr(section, "children", None) or []
    if section is None or not children or children[0] is not landing:
        raise SectionPageError(
            f"{landing.file.src_uri}: {{{{ locus_section }}}} belongs on the page that opens a "
            "section of the nav"
        )
    sentences: dict[str, str] = dict(landing.meta.get("section_groups") or {})
    cards: dict[str, str] = dict(landing.meta.get("section_cards") or {})
    skip = frozenset(landing.meta.get("section_skip") or ())
    every = {child.title for child in children if _is_section(child)}
    groups = groups_of(section, landing, skip)

    names = {name for name, _ in groups if name is not None}
    listed = {page.file.src_uri for _, pages in groups for page in pages}
    for key in skip - every:
        raise SectionPageError(
            f"{landing.file.src_uri}: section_skip names {key!r}, which is not a group of "
            f"{section.title!r} in the nav"
        )
    for key in sentences:
        if key not in names:
            raise SectionPageError(
                f"{landing.file.src_uri}: section_groups names {key!r}, which is not a group of "
                f"{section.title!r} in the nav"
            )
    for key in cards:
        if key not in listed:
            raise SectionPageError(
                f"{landing.file.src_uri}: section_cards names {key!r}, which is not a page of "
                f"{section.title!r} in the nav"
            )
    for name in names - set(sentences):
        raise SectionPageError(
            f"{landing.file.src_uri}: the group {name!r} has no sentence under section_groups"
        )

    here = posixpath.dirname(landing.file.src_uri) or "."

    def link(page: Any) -> str:
        return f"[{title_of(page)}]({posixpath.relpath(page.file.src_uri, here)})"

    def page_cards(pages: list[Any], kind: str = "locus-pcards") -> list[str]:
        block = [f'<div class="{kind}" markdown>', ""]
        for page in pages:
            block += [f"- {link(page)}", "", f"    {_sentence(page, cards, landing)}", ""]
        return [*block, "</div>", ""]

    def links(pages: list[Any]) -> list[str]:
        # The dot stays with the name before it, so no line opens with one.
        return ["&nbsp;·\n".join(link(page) for page in pages), "{ .locus-plinks }", ""]

    out: list[str] = []
    if layout == "groups":
        loose = [pages for name, pages in groups if name is None]
        if loose:
            out += page_cards(loose[0])
        out += ['<div class="locus-gcards" markdown>', ""]
        for name, pages in groups:
            if name is None:
                continue
            out += [
                '<div class="locus-gcard" markdown>',
                "",
                f'### {name} {{ data-pages="{_count(pages)}" }}',
                "",
                str(sentences[name]).strip(),
                "",
                *links(pages),
                "</div>",
                "",
            ]
        out += ["</div>", ""]
        return "\n".join(out).rstrip("\n")

    for name, pages in groups:
        if name is not None:
            out += [
                f'## {name} {{ data-pages="{_count(pages)}" }}',
                "",
                str(sentences[name]).strip(),
                "{ .locus-gdesc }",
                "",
            ]
        own = opens_on(pages) if name is not None else None
        if own is None:
            out += page_cards(pages)
        else:
            out += page_cards([own], "locus-pcards locus-pcards--one")
            out += links(pages[1:]) if len(pages) > 1 else []
    return "\n".join(out).rstrip("\n")


def on_page_markdown(markdown: str, *, page: Any, **_: Any) -> str:
    if "locus_section" not in markdown or not TOKEN.search(markdown):
        return markdown
    return TOKEN.sub(lambda found: render(page, found.group(1) or "pages"), markdown)
