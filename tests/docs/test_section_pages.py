# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The page that opens a section lists the section as the ``nav`` has it.

``hooks/section_pages.py`` turns ``{{ locus_section }}`` into the groups and
pages of the section the page opens. The hook is run here against small
stand-ins for MkDocs' navigation objects, and the landing pages of the two
sites are read against the ``nav`` of their config.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hooks import section_pages


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


# ------------------------------------------------------------- stand-ins --


def _page(
    folder: Path, uri: str, title: str | None = None, *, text: str = "", **meta: Any
) -> SimpleNamespace:
    path = folder / uri
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return SimpleNamespace(
        is_page=True,
        is_section=False,
        title=title,
        meta=meta,
        parent=None,
        file=SimpleNamespace(src_uri=uri, abs_src_path=str(path)),
    )


def _section(title: str, *children: SimpleNamespace) -> SimpleNamespace:
    section = SimpleNamespace(is_page=False, is_section=True, title=title, children=list(children))
    for child in children:
        child.parent = section
    return section


def _link(title: str) -> SimpleNamespace:
    return SimpleNamespace(is_page=False, is_section=False, is_link=True, title=title)


def _described(text: str) -> str:
    return f'---\ndescription: "{text}"\n---\n\n# A page\n'


@pytest.fixture
def guides(tmp_path: Path) -> SimpleNamespace:
    """A tab with a landing page, one page outside a group, and two groups."""
    landing = _page(
        tmp_path,
        "guides/index.md",
        section_groups={"Understand it": "What happens in a turn.", "Work with it": "A turn."},
        section_cards={"how-it-works.md": "One turn, step by step."},
    )
    _section(
        "Guides",
        landing,
        _page(tmp_path, "tour.md", "A tour", text=_described("Ten minutes, start to end.")),
        _section(
            "Understand it",
            _page(tmp_path, "how-it-works.md", "How it works", text=_described("The long one.")),
            _page(tmp_path, "results.md", "Good results", text=_described("Check, plan, steer.")),
        ),
        _section(
            "Work with it",
            _page(tmp_path, "sessions.md", "Sessions", text=_described("Saved as it runs.")),
            _link("The other site"),
        ),
    )
    return landing


# ------------------------------------------------------------ what it writes --


def test_the_groups_come_in_the_sidebars_order_with_the_number_of_their_pages(
    guides: SimpleNamespace,
) -> None:
    lines = section_pages.render(guides).splitlines()

    headings = [line for line in lines if line.startswith("## ")]
    assert headings == [
        '## Understand it { data-pages="2 pages" }',
        '## Work with it { data-pages="1 page" }',
    ]


def test_a_group_opens_with_its_sentence(guides: SimpleNamespace) -> None:
    lines = section_pages.render(guides).splitlines()

    at = lines.index('## Understand it { data-pages="2 pages" }')
    assert lines[at + 1 : at + 4] == ["", "What happens in a turn.", "{ .locus-gdesc }"]


def test_a_page_outside_a_group_comes_first_without_a_heading(guides: SimpleNamespace) -> None:
    text = section_pages.render(guides)

    assert text.index("[A tour](../tour.md)") < text.index("## Understand it")
    assert text.startswith('<div class="locus-pcards" markdown>')


def test_a_card_links_the_page_from_the_landing_pages_folder(guides: SimpleNamespace) -> None:
    lines = section_pages.render(guides).splitlines()

    assert "- [How it works](../how-it-works.md)" in lines
    assert "- [Sessions](../sessions.md)" in lines


def test_a_card_says_the_landing_pages_sentence_or_the_pages_own_description(
    guides: SimpleNamespace,
) -> None:
    lines = section_pages.render(guides).splitlines()

    said = lines[lines.index("- [How it works](../how-it-works.md)") + 2]
    own = lines[lines.index("- [Good results](../results.md)") + 2]
    assert said == "    One turn, step by step."
    assert own == "    Check, plan, steer."


def test_a_link_to_another_site_is_no_card(guides: SimpleNamespace) -> None:
    assert "The other site" not in section_pages.render(guides)


def test_a_page_the_nav_does_not_name_takes_its_title_or_its_heading(tmp_path: Path) -> None:
    landing = _page(tmp_path, "ref/index.md")
    titled = _page(tmp_path, "a.md", text='---\ntitle: From the title\ndescription: "a"\n---\n')
    headed = _page(tmp_path, "b.md", text='---\ndescription: "b"\n---\n\n# From the heading\n')
    _section("Reference", landing, titled, headed)

    lines = section_pages.render(landing).splitlines()

    assert "- [From the title](../a.md)" in lines
    assert "- [From the heading](../b.md)" in lines


# ------------------------------------------------- a larger section --


@pytest.fixture
def concepts(tmp_path: Path) -> SimpleNamespace:
    """A tab with a reading path the page presents itself, and two groups."""
    landing = _page(
        tmp_path,
        "concepts/index.md",
        section_skip=["Start here"],
        section_groups={"Agents": "What one agent carries.", "Project": "How it is run."},
    )
    _section(
        "Concepts",
        landing,
        _section("Start here", _page(tmp_path, "concepts/agent.md", "The Agent")),
        _section(
            "Agents",
            _page(tmp_path, "concepts/state.md", "State"),
            _page(tmp_path, "concepts/hooks.md", "Hooks"),
        ),
        _section("Project", _page(tmp_path, "about.md", "About")),
    )
    return landing


def test_the_groups_layout_is_a_card_for_each_group(concepts: SimpleNamespace) -> None:
    lines = section_pages.render(concepts, "groups").splitlines()

    assert lines[0] == '<div class="locus-gcards" markdown>'
    assert [line for line in lines if line.startswith("### ")] == [
        '### Agents { data-pages="2 pages" }',
        '### Project { data-pages="1 page" }',
    ]
    assert lines.count('<div class="locus-gcard" markdown>') == 2
    assert not [line for line in lines if line.startswith("## ")]


def test_a_group_card_says_its_sentence_and_links_its_pages_in_order(
    concepts: SimpleNamespace,
) -> None:
    lines = section_pages.render(concepts, "groups").splitlines()

    at = lines.index('### Agents { data-pages="2 pages" }')
    assert lines[at + 1 : at + 7] == [
        "",
        "What one agent carries.",
        "",
        "[State](state.md)&nbsp;·",
        "[Hooks](hooks.md)",
        "{ .locus-plinks }",
    ]
    assert "[About](../about.md)" in lines


def test_a_group_card_needs_no_sentence_for_a_page(concepts: SimpleNamespace) -> None:
    """The stand-in pages have no description: a card for each of them would stop the build."""
    with pytest.raises(section_pages.SectionPageError, match="has no sentence"):
        section_pages.render(concepts)

    assert "[State](state.md)" in section_pages.render(concepts, "groups")


def test_a_skipped_group_is_left_to_the_page(concepts: SimpleNamespace) -> None:
    text = section_pages.render(concepts, "groups")

    assert "Start here" not in text
    assert "agent.md" not in text


def test_a_group_with_a_page_of_its_own_is_one_wide_card_and_a_line_of_links(
    tmp_path: Path,
) -> None:
    landing = _page(
        tmp_path,
        "how-to/index.md",
        section_groups={"Use cases": "Start from a problem."},
        section_cards={"use-cases/index.md": "The shortest code that solves it."},
    )
    _section(
        "How-to",
        landing,
        _section(
            "Use cases",
            _page(tmp_path, "use-cases/index.md", text="---\ntitle: Use cases\n---\n"),
            _page(tmp_path, "use-cases/memory.md", "Agent memory"),
            _page(tmp_path, "use-cases/deploy.md", "Deploy agents"),
        ),
    )

    lines = section_pages.render(landing).splitlines()

    assert '## Use cases { data-pages="3 pages" }' in lines
    at = lines.index('<div class="locus-pcards locus-pcards--one" markdown>')
    assert lines[at + 2 : at + 5] == [
        "- [Use cases](../use-cases/index.md)",
        "",
        "    The shortest code that solves it.",
    ]
    assert lines[-3:] == [
        "[Agent memory](../use-cases/memory.md)&nbsp;·",
        "[Deploy agents](../use-cases/deploy.md)",
        "{ .locus-plinks }",
    ]


# ------------------------------------------------ what stops the build --


def test_the_token_belongs_on_the_page_that_opens_a_section(guides: SimpleNamespace) -> None:
    second = guides.parent.children[1]
    with pytest.raises(section_pages.SectionPageError, match="opens a section"):
        section_pages.render(second)


def test_a_group_without_a_sentence_stops_the_build(guides: SimpleNamespace) -> None:
    del guides.meta["section_groups"]["Work with it"]
    with pytest.raises(section_pages.SectionPageError, match="'Work with it' has no sentence"):
        section_pages.render(guides)


def test_a_sentence_for_a_group_the_nav_does_not_have_stops_the_build(
    guides: SimpleNamespace,
) -> None:
    guides.meta["section_groups"]["Automate"] = "Without you."
    with pytest.raises(section_pages.SectionPageError, match="'Automate', which is not a group"):
        section_pages.render(guides)


def test_a_sentence_for_a_page_outside_the_section_stops_the_build(
    guides: SimpleNamespace,
) -> None:
    guides.meta["section_cards"]["settings.md"] = "Every key."
    with pytest.raises(section_pages.SectionPageError, match="'settings.md', which is not a page"):
        section_pages.render(guides)


def test_a_skipped_group_the_nav_does_not_have_stops_the_build(guides: SimpleNamespace) -> None:
    guides.meta["section_skip"] = ["Start here"]
    with pytest.raises(section_pages.SectionPageError, match="'Start here', which is not a group"):
        section_pages.render(guides)


def test_a_sentence_for_a_skipped_group_stops_the_build(guides: SimpleNamespace) -> None:
    guides.meta["section_skip"] = ["Work with it"]
    with pytest.raises(
        section_pages.SectionPageError, match="'Work with it', which is not a group"
    ):
        section_pages.render(guides)


def test_a_page_without_any_sentence_stops_the_build(
    guides: SimpleNamespace, tmp_path: Path
) -> None:
    (tmp_path / "sessions.md").write_text("# Sessions\n", encoding="utf-8")
    with pytest.raises(section_pages.SectionPageError, match=r"sessions\.md has no sentence"):
        section_pages.render(guides)


# ------------------------------------------------------------- the token --


def test_the_token_is_replaced_on_a_line_of_its_own(guides: SimpleNamespace) -> None:
    out = section_pages.on_page_markdown(
        "# Guides\n\n{{ locus_section }}\n\nThe end.\n", page=guides
    )

    assert "locus_section" not in out
    assert out.startswith("# Guides\n\n<div")
    assert out.endswith("</div>\n\nThe end.\n")


def test_the_token_can_ask_for_a_card_for_each_group(concepts: SimpleNamespace) -> None:
    out = section_pages.on_page_markdown(
        "# Concepts\n\n{{ locus_section groups }}\n", page=concepts
    )

    assert "locus_section" not in out
    assert out.startswith('# Concepts\n\n<div class="locus-gcards" markdown>')


def test_a_page_without_the_token_is_left_as_it_is(guides: SimpleNamespace) -> None:
    text = "# Guides\n\nWrite `{{ locus_section }}` on a line of its own.\n"

    assert section_pages.on_page_markdown(text, page=guides) == text


# ------------------------------------- the landing pages of the two sites --


def _nav(config: str) -> list[dict[str, Any]]:
    text = (ROOT / config).read_text(encoding="utf-8")
    start = text.index("\nnav:\n") + 1
    block = text[start:].splitlines()[1:]
    end = next(
        (i for i, line in enumerate(block) if line and not line.startswith(("-", " ", "#"))),
        len(block),
    )
    return yaml.safe_load("\n".join(["nav:", *block[:end]]))["nav"]


def _pages(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node] if node.endswith(".md") else []
    if isinstance(node, list):
        return [page for item in node for page in _pages(item)]
    return [page for value in node.values() for page in _pages(value)]


def _landing_pages() -> list[tuple[str, Path, list[Any]]]:
    """``(config, landing page, the entries of its tab)`` for every page with the token."""
    found: list[tuple[str, Path, list[Any]]] = []
    for config, folder in (("mkdocs.yml", DOCS), ("mkdocs.code.yml", DOCS / "code")):
        for tab in _nav(config):
            for entries in tab.values():
                if not isinstance(entries, list):
                    continue
                first = entries[0]
                landing = first if isinstance(first, str) else next(iter(first.values()))
                if not isinstance(landing, str) or not landing.endswith("index.md"):
                    continue
                path = folder / landing
                if section_pages.TOKEN.search(path.read_text(encoding="utf-8")):
                    found.append((config, path, entries[1:]))
    return found


LANDING = _landing_pages()


def _settings(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---\n", 2)[1])


def test_the_sdk_site_writes_two_landing_pages_from_its_sidebar() -> None:
    assert [
        path.relative_to(DOCS).as_posix() for _, path, _ in LANDING if "code" not in path.parts
    ] == [
        "concepts/index.md",
        "how-to/index.md",
    ]


def test_the_locus_code_site_has_a_landing_page_for_guides_and_for_reference() -> None:
    assert [
        path.relative_to(DOCS).as_posix() for _, path, _ in LANDING if "code" in path.parts
    ] == [
        "code/guides/index.md",
        "code/reference/index.md",
    ]


@pytest.mark.parametrize(
    ("path", "entries"),
    [(path, entries) for _, path, entries in LANDING],
    ids=[path.relative_to(DOCS).as_posix() for _, path, _ in LANDING],
)
def test_a_landing_page_describes_the_groups_and_pages_its_tab_has(
    path: Path, entries: list[Any]
) -> None:
    settings = _settings(path)
    skipped = settings.get("section_skip") or []
    groups = [
        name
        for entry in entries
        if isinstance(entry, dict)
        for name, value in entry.items()
        if isinstance(value, list) and name not in skipped
    ]

    assert list(settings.get("section_groups") or {}) == groups
    assert set(settings.get("section_cards") or {}) <= set(_pages(entries))
    # The list of headings would only repeat the groups the page shows in full.
    assert settings["hide"] == ["toc"]


@pytest.mark.parametrize(
    "path",
    [path for _, path, _ in LANDING],
    ids=[path.relative_to(DOCS).as_posix() for _, path, _ in LANDING],
)
def test_a_sentence_on_a_landing_page_is_one_short_line(path: Path) -> None:
    settings = _settings(path)
    cards = settings.get("section_cards") or {}
    for sentence in [*settings["section_groups"].values(), *cards.values()]:
        assert sentence.endswith(".")
        assert len(sentence) <= 110, sentence


_PICTURE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+\.png)\)\{([^}]*)\}")


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height of a PNG file in pixels, read from its header."""
    header = path.read_bytes()[:24]
    assert header[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG file"
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def test_the_guides_page_shows_a_picture_on_each_card_of_where_to_start() -> None:
    text = (DOCS / "code" / "guides" / "index.md").read_text(encoding="utf-8")
    opened = text.index('<div class="locus-feat locus-feat--shots"')
    start = text[opened : text.index("</div>", opened)]
    cards = [card for card in re.split(r"^- ", start, flags=re.MULTILINE)[1:] if card.strip()]
    assert len(cards) == 3
    for card in cards:
        # Title first, picture last: the order a card is read in.
        assert card.startswith("[")
        assert len(_PICTURE.findall(card)) == 1
        assert _PICTURE.search(card.strip().splitlines()[-1])


@pytest.mark.parametrize(
    "path",
    [path for _, path, _ in LANDING],
    ids=[path.relative_to(DOCS).as_posix() for _, path, _ in LANDING],
)
def test_a_picture_on_a_landing_page_is_described_and_sized_as_its_file(path: Path) -> None:
    for described, source, settings in _PICTURE.findall(path.read_text(encoding="utf-8")):
        assert len(described) > 40, source
        assert "<" not in described
        assert ">" not in described
        size = re.search(r'width="(\d+)" height="(\d+)"', settings)
        assert size is not None, source
        width, height = _png_size(path.parent / source)
        asked = int(size.group(1)) / int(size.group(2))
        assert abs(asked - width / height) < 0.01, source
        assert 'loading="lazy"' in settings, source
