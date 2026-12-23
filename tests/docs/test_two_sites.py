# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Two sites are built from this repository, and they lead to each other.

The SDK's site is ``mkdocs.yml`` over ``docs/``. The Locus Code site is
``mkdocs.code.yml`` over ``docs/code/``, published in the ``code/`` folder of
the SDK's site so that it is also right when served from an address of its
own. What has to hold for that:

* each config says which site it builds, and both name the same two addresses;
* the tab of one site that leads to the other carries the other's address;
* a link from a page of one site to a page of the other, written as a path,
  becomes that page's address (``hooks/sister_site.py``), and a path that
  names no page stops the build;
* the SDK's build leaves ``docs/code/`` alone, and the workflow builds the
  Locus Code site into ``site/code`` after it;
* the Locus Code site stands by itself: the styles, scripts and pictures it
  uses are in its folder, as links to the SDK site's;
* its overview page lists every page its sidebars hold, group by group, in
  the same order.
"""

from __future__ import annotations

import functools
import posixpath
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hooks import sister_site
from markdown.extensions.toc import slugify


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CODE = DOCS / "code"

SDK_URL = "https://locusagents.ai/"
CODE_URL = "https://locusagents.ai/code/"

_LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")


def _block(config: str, name: str) -> Any:
    """One top-level block of a config, read apart from the tagged values around it."""
    text = (ROOT / config).read_text(encoding="utf-8")
    block = re.search(rf"^{name}:.*\n(?:[ #\-].*\n|\n)*", text, re.MULTILINE)
    assert block, f"{config} has no {name} block"
    return yaml.safe_load(block.group(0))[name]


def _code_config() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "mkdocs.code.yml").read_text(encoding="utf-8"))


def _tabs(nav: list[dict[str, Any]]) -> dict[str, Any]:
    return {name: value for tab in nav for name, value in tab.items()}


def _pages(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node] if node.endswith(".md") else []
    if isinstance(node, list):
        return [page for item in node for page in _pages(item)]
    return [page for value in node.values() for page in _pages(value)]


def _config(site: str, **extra: Any) -> dict[str, Any]:
    return {
        "docs_dir": str(DOCS if site == "sdk" else CODE),
        "extra": {"site": site, "sites": {"sdk": SDK_URL, "code": CODE_URL}, **extra},
    }


def _page(src_uri: str) -> SimpleNamespace:
    return SimpleNamespace(file=SimpleNamespace(src_uri=src_uri))


@pytest.fixture(autouse=True)
def no_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in sister_site.VARIABLES.values():
        monkeypatch.delenv(variable, raising=False)


# ------------------------------------------------------------- the configs --


def test_each_config_says_which_site_it_builds() -> None:
    assert _block("mkdocs.yml", "extra")["site"] == "sdk"
    assert _code_config()["extra"]["site"] == "code"


def test_the_locus_code_config_builds_on_the_sdk_site_s() -> None:
    code = _code_config()
    assert code["INHERIT"] == "mkdocs.yml"
    assert code["docs_dir"] == "docs/code"
    # The two addresses are named once, in the config it inherits.
    assert "sites" not in code["extra"]


def test_the_addresses_are_the_ones_each_site_is_published_at() -> None:
    sites = _block("mkdocs.yml", "extra")["sites"]
    assert sites == {"sdk": SDK_URL, "code": CODE_URL}
    assert _block("mkdocs.yml", "site_url") == sites["sdk"]
    assert _code_config()["site_url"] == sites["code"]
    assert _code_config()["extra"]["homepage"] == sites["code"]


def test_each_site_has_a_tab_that_leads_to_the_other() -> None:
    sites = _block("mkdocs.yml", "extra")["sites"]
    assert _tabs(_block("mkdocs.yml", "nav"))["Locus Code"] == sites["code"]
    assert _tabs(_code_config()["nav"])["Locus SDK"] == sites["sdk"]


def test_locus_code_is_not_the_first_tab_of_the_sdk_site() -> None:
    tabs = list(_tabs(_block("mkdocs.yml", "nav")))
    assert tabs[-1] == "Locus Code"
    assert tabs[:4] == ["Concepts", "How-to", "Notebooks", "API reference"]


def test_both_configs_run_the_hook() -> None:
    assert "hooks/sister_site.py" in _block("mkdocs.yml", "hooks")
    assert "hooks/sister_site.py" in _code_config()["hooks"]


def test_the_sdk_build_leaves_the_locus_code_pages_alone() -> None:
    excluded = _block("mkdocs.yml", "exclude_docs").split()
    assert "code/" in excluded
    assert not [page for page in _pages(_block("mkdocs.yml", "nav")) if page.startswith("code/")]


def test_the_workflow_builds_the_locus_code_site_into_the_sdk_site() -> None:
    text = (ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")
    first = text.index("run: mkdocs build --strict\n")
    second = text.index("run: mkdocs build --strict -f mkdocs.code.yml -d site/code\n")
    # The SDK's build empties site/ first, so the other one comes after it.
    assert first < second
    assert text.count('- "mkdocs.code.yml"') == 2, "a change to the config starts the workflow"


# ---------------------------------------------------------------- the hook --


@pytest.mark.parametrize(
    ("page", "fragment", "expected"),
    [
        ("quickstart.md", "", "https://x.example/quickstart/"),
        ("concepts/hooks.md", "#events", "https://x.example/concepts/hooks/#events"),
        ("index.md", "", "https://x.example/"),
        ("concepts/index.md", "", "https://x.example/concepts/"),
    ],
)
def test_the_address_of_a_page(page: str, fragment: str, expected: str) -> None:
    assert sister_site.address("https://x.example/", page, fragment) == expected
    assert sister_site.address("https://x.example", page, fragment) == expected


def test_a_page_of_the_sdk_site_links_a_locus_code_page_by_its_address() -> None:
    config = _config("sdk")
    home = sister_site.on_page_markdown("[a](code/index.md)", _page("index.md"), config, None)
    assert home == f"[a]({CODE_URL})"
    nested = sister_site.on_page_markdown(
        "[b](../code/install.md#update)", _page("how-to/quickstart.md"), config, None
    )
    assert nested == f"[b]({CODE_URL}install/#update)"


def test_a_locus_code_page_links_a_page_of_the_sdk_site_by_its_address() -> None:
    config = _config("code")
    out = sister_site.on_page_markdown(
        "[a](../concepts/hooks.md) [b](../harness.md) [c](../index.md)",
        _page("hooks.md"),
        config,
        None,
    )
    assert out == f"[a]({SDK_URL}concepts/hooks/) [b]({SDK_URL}harness/) [c]({SDK_URL})"


@pytest.mark.parametrize(
    "markdown",
    [
        "[same site](quickstart.md)",
        "[an address](https://example.com/page.md)",
        "[an anchor](#install)",
        "`](../concepts/hooks.txt)`",
    ],
)
def test_other_links_are_left_as_they_are(markdown: str) -> None:
    config = _config("code")
    assert sister_site.on_page_markdown(markdown, _page("install.md"), config, None) == markdown


@pytest.mark.parametrize(
    ("site", "page", "markdown"),
    [
        ("sdk", "index.md", "[gone](code/no-such-page.md)"),
        ("code", "hooks.md", "[gone](../concepts/no-such-page.md)"),
    ],
)
def test_a_path_that_names_no_page_stops_the_build(site: str, page: str, markdown: str) -> None:
    with pytest.raises(RuntimeError, match="does not exist"):
        sister_site.on_page_markdown(markdown, _page(page), _config(site), None)


@pytest.mark.parametrize(
    "extra",
    [
        {"site": "docs", "sites": {"sdk": SDK_URL, "code": CODE_URL}},
        {"site": "sdk", "sites": {"sdk": SDK_URL}},
        {"sites": {"sdk": SDK_URL, "code": CODE_URL}},
    ],
)
def test_a_config_that_does_not_name_its_site_stops_the_build(extra: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError, match="extra.site"):
        sister_site.sites({"extra": extra})


def _nav(url: str) -> SimpleNamespace:
    link = SimpleNamespace(url=url, is_link=True, children=None)
    page = SimpleNamespace(url="quickstart/", is_link=False, children=None)
    return SimpleNamespace(items=[SimpleNamespace(children=[page], is_link=False), link])


def test_a_preview_moves_both_sites(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCUS_SDK_SITE", "http://127.0.0.1:1/")
    monkeypatch.setenv("LOCUS_CODE_SITE", "http://127.0.0.1:2/")
    config = _config("sdk", homepage=SDK_URL)

    # The header's home link, the tab to the other site, and the links in a page.
    assert sister_site.on_config(config)["extra"]["homepage"] == "http://127.0.0.1:1/"
    nav = sister_site.on_nav(_nav(CODE_URL), config, None)
    assert nav.items[1].url == "http://127.0.0.1:2/"
    out = sister_site.on_page_markdown("[a](code/quickstart.md)", _page("index.md"), config, None)
    assert out == "[a](http://127.0.0.1:2/quickstart/)"


def test_without_a_preview_nothing_moves() -> None:
    config = _config("code", homepage=CODE_URL)
    assert sister_site.on_config(config)["extra"]["homepage"] == CODE_URL
    nav = sister_site.on_nav(_nav(SDK_URL), config, None)
    assert nav.items[1].url == SDK_URL
    assert nav.items[0].children[0].url == "quickstart/"


# ----------------------------------------------------------- the pages --


def _left_the_folder(page: Path) -> list[str]:
    targets = _LINK.findall(page.read_text(encoding="utf-8"))
    return [target for target in targets if target.startswith("../")]


@pytest.mark.parametrize("page", sorted(CODE.glob("*.md")), ids=lambda path: path.name)
def test_a_locus_code_page_links_only_pages_that_exist(page: Path) -> None:
    for target in _LINK.findall(page.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://")):
            continue
        assert (CODE / target).resolve().is_file(), f"{page.name} links {target}"


_HEADING = re.compile(r"^#{1,6} (.+)$")
_TO_A_HEADING = re.compile(r"\]\(([^)#\s]*)#([^)\s]+)\)")
_LINK_TEXT = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _prose(page: Path) -> list[str]:
    """The lines of a page that are not inside a code block."""
    out: list[str] = []
    fenced = False
    for line in page.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            out.append(line)
    return out


@functools.cache
def _headings(page: Path) -> frozenset[str]:
    """The address of each heading of a page, as the site gives it."""
    seen: dict[str, int] = {}
    out: set[str] = set()
    for line in _prose(page):
        found = _HEADING.match(line)
        if not found:
            continue
        slug = slugify(_LINK_TEXT.sub(r"\1", found.group(1)).replace("`", "").strip(), "-")
        out.add(f"{slug}_{seen[slug]}" if slug in seen else slug)
        seen[slug] = seen.get(slug, 0) + 1
    text = page.read_text(encoding="utf-8")
    if "{{ locus_section }}" in text:
        # hooks/section_pages.py writes one heading for each group the page describes.
        settings = yaml.safe_load(text.split("---\n", 2)[1])
        out.update(slugify(name, "-") for name in settings["section_groups"])
    return frozenset(out)


@pytest.mark.parametrize("page", sorted(CODE.glob("*.md")), ids=lambda path: path.name)
def test_a_locus_code_page_links_only_headings_that_exist(page: Path) -> None:
    """A section that moves to another page leaves no link behind that names it on the old one."""
    for line in _prose(page):
        for target, heading in _TO_A_HEADING.findall(line):
            if target.startswith(("http://", "https://", "../")):
                continue
            if target and not target.endswith(".md"):
                continue
            where = CODE / target if target else page
            assert heading in _headings(where), f"{page.name} links #{heading} on {where.name}"


def test_the_two_sites_do_link_each_other() -> None:
    """The links the hook exists for: without them these tests would hold nothing."""
    out = [target for page in CODE.glob("*.md") for target in _left_the_folder(page)]
    assert len(out) >= 10
    home = (DOCS / "index.md").read_text(encoding="utf-8")
    assert "](code/index.md)" in home


def _landing_pages() -> list[str]:
    """The pages that open a tab: the first entry of a tab, written without a name."""
    return [
        items[0]
        for items in _tabs(_code_config()["nav"]).values()
        if isinstance(items, list) and isinstance(items[0], str)
    ]


def test_the_locus_code_pages_sit_in_one_folder() -> None:
    """The site's addresses are one level deep, and the shared folders are beside the pages.

    The page that opens a tab is the exception in the folder and not in the
    address: the theme takes ``guides/index.md`` for the page of the Guides
    tab, and it is served at ``guides/``, one level deep like the others.
    """
    landing = _landing_pages()
    assert landing == ["guides/index.md", "reference/index.md"]
    for page in landing:
        assert not (CODE / f"{posixpath.dirname(page)}.md").exists()
    assert [
        path.relative_to(CODE).as_posix()
        for path in CODE.rglob("*.md")
        if path.parent != CODE
        and "diagrams" not in path.parts
        and path.relative_to(CODE).as_posix() not in landing
    ] == []


# --------------------------------------------- the site stands by itself --


@pytest.mark.parametrize("folder", ["stylesheets", "javascripts", "diagrams"])
def test_a_shared_folder_is_a_link_to_the_sdk_site_s(folder: str) -> None:
    link = CODE / folder
    assert link.is_symlink()
    assert link.resolve() == (DOCS / folder).resolve()


def test_the_pictures_it_uses_are_in_its_own_folder() -> None:
    pictures = CODE / "img"
    assert pictures.is_dir()
    assert not pictures.is_symlink()
    for entry in pictures.iterdir():
        assert entry.resolve().is_file(), f"{entry.name} leads nowhere"
        if entry.is_symlink():
            assert entry.resolve().parent == (DOCS / "img").resolve()
    # The header, the browser tab and a link card draw these.
    for name in ("mark.svg", "mark-dark.svg", "oci-mark.svg", "oracle-black.svg", "og-card.png"):
        assert (pictures / name).is_file(), name


def test_the_diagrams_are_drawn_into_pages_and_not_published_twice() -> None:
    assert "diagrams/" in _code_config()["exclude_docs"].split()


def test_the_footer_and_the_not_found_page_use_full_addresses() -> None:
    """Under an address of its own, a path that starts at ``/`` would stay on the Locus Code site."""
    assert 'href="/' not in _code_config()["copyright"]
    assert 'href="/' not in (ROOT / "overrides" / "404.html").read_text(encoding="utf-8")


# ------------------------------------- the sidebars and the overview page --


def _groups() -> list[tuple[str, list[str]]]:
    """The groups of the Locus Code sidebars: a tab of pages, or each group of a tab of groups."""
    out: list[tuple[str, list[str]]] = []
    for tab, entries in _tabs(_code_config()["nav"]).items():
        if not isinstance(entries, list):
            continue
        # The page that opens a tab is written without a name, and is in no group.
        items = [item for item in entries if not isinstance(item, str)]
        if all(isinstance(next(iter(item.values())), str) for item in items):
            out.append((tab, _pages(items)))
        else:
            out.extend(
                (name, _pages(children)) for item in items for name, children in item.items()
            )
    return out


def _sections(page: str) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for line in (CODE / page).read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            out.append((line[3:].strip(), []))
        elif out:
            seen = out[-1][1]
            found = [posixpath.normpath(href) for href in _LINK.findall(line)]
            seen.extend(p for p in found if not p.startswith("..") and p not in seen)
    return [(name, pages) for name, pages in out if pages]


def test_the_tabs_of_the_locus_code_site() -> None:
    assert list(_tabs(_code_config()["nav"])) == ["Get started", "Guides", "Reference", "Locus SDK"]


def test_a_page_is_in_one_sidebar_only() -> None:
    pages = [page for _, group in _groups() for page in group]
    assert sorted({page for page in pages if pages.count(page) > 1}) == []


def test_the_overview_page_lists_the_sidebars_group_by_group() -> None:
    groups = [(name, [p for p in pages if p != "overview.md"]) for name, pages in _groups()]
    sections = _sections("overview.md")
    assert [name for name, _ in sections] == [name for name, _ in groups]
    for (name, linked), (_, listed) in zip(sections, groups, strict=True):
        assert linked == listed, f"{name}: the overview page and the sidebar differ"


def test_the_landing_page_opens_each_part_of_the_documentation() -> None:
    """Each group is one press away: one of its pages, or its heading on the page that opens its tab."""
    text = (CODE / "index.md").read_text(encoding="utf-8")
    linked = set(_LINK.findall(text))
    headings = set(re.findall(r"\]\(([^)#\s]+\.md#[^)\s]+)\)", text))
    opening = {
        name: f"{landing}#{slugify(name, '-')}"
        for landing in _landing_pages()
        for name in yaml.safe_load(
            (CODE / landing).read_text(encoding="utf-8").split("---\n", 2)[1]
        )["section_groups"]
    }
    for name, pages in _groups():
        assert linked & set(pages) or opening.get(name) in headings, (
            f"the landing page links none of {pages}, nor the heading {name!r}"
        )
    assert "overview.md" in linked
    for landing in _landing_pages():
        assert landing in linked
