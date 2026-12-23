# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Unit: the SEO hook derives descriptions, sitemap dates and safe JSON-LD."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from hooks import seo


LONG = (
    "The agent keeps conversation state in AgentState and resumes it from a checkpointer "
    "when the same thread id comes back, even after the process restarts. "
    "A second sentence adds detail that a search snippet has no room for at all."
)


def test_description_is_first_prose_paragraph() -> None:
    html = '<h1 id="x">Title</h1><p>Too short.</p><p>The SDK connects to OCI Generative AI through three transports and picks one.</p>'
    assert (
        seo.describe(html)
        == "The SDK connects to OCI Generative AI through three transports and picks one."
    )


def test_description_skips_admonitions_and_tables() -> None:
    html = (
        '<div class="admonition note"><p class="admonition-title">Note</p>'
        "<p>This aside is long enough to be picked up if asides were not skipped at all.</p></div>"
        "<table><tr><td><p>A table cell paragraph that is long enough to count as prose text.</p></td></tr></table>"
        "<p>Write a Python function, decorate it, and pass it to the agent as a tool it can call.</p>"
    )
    assert seo.describe(html).startswith("Write a Python function")


def test_long_paragraph_is_cut_at_a_sentence_end() -> None:
    out = seo.describe(f"<p>{LONG}</p>")
    assert out.endswith("restarts.")
    assert len(out) <= seo.MAX_DESCRIPTION


def test_long_sentence_is_cut_at_a_word_with_an_ellipsis() -> None:
    words = " ".join(["orchestration"] * 30)
    out = seo.describe(f"<p>{words}</p>")
    assert out.endswith("orchestration…")
    assert len(out) <= seo.MAX_DESCRIPTION


def test_description_is_safe_in_a_quoted_attribute() -> None:
    out = seo.describe(
        '<p>The <code>@tool</code> decorator reads "the docstring" &amp; the signature to build a schema.</p>'
    )
    assert '"' not in out
    assert "&amp;" not in out
    assert "<code>" not in out


def test_list_intro_colon_becomes_a_full_stop() -> None:
    out = seo.describe(
        "<p>The in-process EventBus has two subscribe shapes, each suited to a different consumer:</p>"
    )
    assert out.endswith("consumer.")


def test_no_prose_gives_no_description() -> None:
    assert seo.describe("<pre><code>pip install locus-sdk</code></pre>") == ""


def test_page_with_front_matter_description_keeps_it() -> None:
    page = SimpleNamespace(meta={"description": "Hand written."})
    seo.on_page_content(f"<p>{LONG}</p>", page=page)
    assert page.meta["description"] == "Hand written."


def test_git_dates_take_the_latest_commit_per_file(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)  # noqa: S607

    git("init", "-q")
    (tmp_path / "docs").mkdir()
    env_dates = [
        ("a.md", "2026-01-02T00:00:00"),
        ("b.md", "2026-02-03T00:00:00"),
        ("a.md", "2026-03-04T00:00:00"),
    ]
    for name, when in env_dates:
        (tmp_path / "docs" / name).write_text(when)
        git("add", ".")
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", name],  # noqa: S607
            cwd=tmp_path,
            check=True,
            env={"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when, "PATH": "/usr/bin:/bin"},
        )
    assert seo.git_dates(tmp_path, "docs") == {"a.md": "2026-03-04", "b.md": "2026-02-03"}


def test_git_dates_outside_a_repository_are_empty(tmp_path: Path) -> None:
    assert seo.git_dates(tmp_path, "docs") == {}


def _page(
    title: str, url: str, *, home: bool = False, ancestors: list | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        title=title,
        url=url,
        canonical_url=f"https://example.ai/{url}",
        is_homepage=home,
        is_index=url.endswith("/") and url.count("/") == 1,
        ancestors=ancestors or [],
        meta={},
        file=SimpleNamespace(src_uri=f"{url or 'index'}.md"),
    )


CONFIG = {
    "site_url": "https://example.ai/",
    "site_name": "locus",
    "site_description": "An agent harness.",
    "repo_url": "https://github.com/oracle/locus",
    "extra": {"sdk_version": "1.2.3"},
}


def test_home_page_is_software_source_code() -> None:
    data = seo.structured_data(_page("Home", "", home=True), CONFIG)
    assert data["@type"] == "SoftwareSourceCode"
    assert data["codeRepository"] == "https://github.com/oracle/locus"
    assert data["version"] == "1.2.3"


def test_article_breadcrumbs_include_sections_with_their_own_page() -> None:
    index = _page("How-to guides", "how-to/")
    page = _page("Quickstart", "how-to/quickstart/")
    page.ancestors = [SimpleNamespace(title="How-to", children=[index, page])]
    graph = seo.structured_data(page, CONFIG)["@graph"]
    crumbs = [item["name"] for item in graph[1]["itemListElement"]]
    assert crumbs == ["Home", "How-to", "Quickstart"]
    assert graph[0]["@type"] == "TechArticle"


@pytest.fixture
def code_site(monkeypatch: pytest.MonkeyPatch) -> None:
    """The build is the Locus Code site (mkdocs.code.yml): every page is one of its pages."""
    monkeypatch.setattr(seo, "_site", seo.CODE_SITE)


@pytest.mark.usefixtures("code_site")
def test_the_locus_code_landing_page_is_a_software_application() -> None:
    page = _page("Locus Code", "", home=True)
    page.meta = {"description": "A coding agent for the terminal."}
    graph = seo.structured_data(page, CONFIG)["@graph"]
    assert len(graph) == 1
    app = graph[0]
    assert app["@type"] == "SoftwareApplication"
    assert app["name"] == "Locus Code"
    assert app["description"] == "A coding agent for the terminal."
    assert app["applicationCategory"] == "DeveloperApplication"
    assert app["operatingSystem"] == "macOS, Linux"
    assert app["offers"] == {"@type": "Offer", "price": "0", "priceCurrency": "USD"}
    assert app["sameAs"] == "https://github.com/oracle/locus/tree/main/locus-code"


@pytest.mark.usefixtures("code_site")
def test_a_locus_code_page_stays_an_article() -> None:
    page = _page("Hooks", "hooks/")
    page.file = SimpleNamespace(src_uri="hooks.md")
    graph = seo.structured_data(page, CONFIG)["@graph"]
    assert graph[0]["@type"] == "TechArticle"
    assert graph[0]["headline"] == "Hooks · Locus Code"


def test_the_home_page_of_the_sdk_site_is_not_the_application() -> None:
    data = seo.structured_data(_page("Home", "", home=True), CONFIG)
    assert data["@type"] == "SoftwareSourceCode"


def test_the_build_says_which_site_it_is(tmp_path: Path) -> None:
    config = {
        "config_file_path": str(tmp_path / "mkdocs.yml"),
        "docs_dir": str(tmp_path / "docs"),
        "extra": {"site": "code"},
    }
    before = seo._site
    try:
        seo.on_config(config)
        assert seo._site == seo.CODE_SITE
        seo.on_config({**config, "extra": {}})
        assert seo._site == "sdk"
    finally:
        seo._site = before


@pytest.mark.parametrize("text", ["</script><script>alert(1)</script>", "a & b"])
def test_json_ld_cannot_break_out_of_its_script_element(text: str) -> None:
    out = seo._json_ld({"headline": text})
    assert "<" not in out
    assert "&" not in out
    assert json.loads(out)["headline"] == text


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("21 · Supervisor and critic loop", "Supervisor and critic loop · Python example"),
        ("01 · OCI transports — start here", "OCI transports · Python example"),
        ("The Agent", "The Agent"),
        ("Guarantees & boundaries", "Guarantees & boundaries"),
    ],
)
def test_search_title_drops_the_example_number(title: str, expected: str) -> None:
    assert seo.search_title(title) == expected


def _titled(nav_title: str, src_uri: str, /, **meta: str) -> SimpleNamespace:
    return SimpleNamespace(title=nav_title, meta=dict(meta), file=SimpleNamespace(src_uri=src_uri))


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        # The page's own title is fuller than its sidebar label.
        (
            _titled("A2A agents", "use-cases/a2a-agents.md", title="A2A agents in Python"),
            "A2A agents in Python",
        ),
        # A reference page shares its label with the guide it documents.
        (_titled("Tools", "api/tools.md"), "Tools · API reference"),
        (_titled("Overview", "api/index.md", title="API reference"), "API reference"),
        # An example keeps its topic-first form whatever its front matter says.
        (
            _titled("21 · Supervisor and critic loop", "notebooks/notebook_21.md"),
            "Supervisor and critic loop · Python example",
        ),
        (_titled("Hooks", "concepts/hooks.md", search_title="Agent hooks"), "Agent hooks"),
        (_titled("Hooks", "concepts/hooks.md"), "Hooks"),
        # A title that names the product already is left as it is.
    ],
)
def test_page_search_title_prefers_what_a_search_result_needs(
    page: SimpleNamespace, expected: str
) -> None:
    assert seo.page_search_title(page) == expected


@pytest.mark.usefixtures("code_site")
@pytest.mark.parametrize(
    ("page", "expected"),
    [
        # A Locus Code page shares its label with a page about the SDK.
        (_titled("Hooks", "hooks.md"), "Hooks · Locus Code"),
        (_titled("Install", "install.md"), "Install · Locus Code"),
        # A title that already names the product is left as it is.
        (_titled("Locus Code", "index.md", title="Locus Code"), "Locus Code"),
        (_titled("Install", "install.md", title="Install Locus Code"), "Install Locus Code"),
    ],
)
def test_a_page_of_the_locus_code_site_names_the_product(
    page: SimpleNamespace, expected: str
) -> None:
    assert seo.page_search_title(page) == expected


# --- the pages themselves -------------------------------------------------

REPO = Path(__file__).resolve().parents[2]
#: Example pages are generated from the example files and describe themselves
#: with their opening paragraph; every other page in the nav is written by hand.
_DERIVED_OK = "notebooks/notebook_"
#: The home page carries the product statement, longer than a snippet by design.
_HOME = "index.md"
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def _nav_pages(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [page for item in node for page in _nav_pages(item)]
    if isinstance(node, dict):
        return [page for value in node.values() for page in _nav_pages(value)]
    return []


def _nav_of(config: str) -> list[str]:
    text = (REPO / config).read_text(encoding="utf-8")
    # The config carries !!python/name tags; the nav below them is plain YAML.
    nav = yaml.safe_load(text[text.index("\nnav:") :])["nav"]
    # A tab can be the address of the other site: that is not a page of this one.
    return [page for page in _nav_pages(nav) if page.endswith(".md")]


def _site_pages() -> list[str]:
    """The written pages of the two sites, as paths under ``docs/``."""
    sdk = [_HOME, *_nav_of("mkdocs.yml")]
    code = [f"code/{page}" for page in ("index.md", *_nav_of("mkdocs.code.yml"))]
    pages = dict.fromkeys([*sdk, *code])
    return [page for page in pages if not page.startswith(_DERIVED_OK)]


def _description(page: str) -> str:
    match = _FRONT_MATTER.match((REPO / "docs" / page).read_text(encoding="utf-8"))
    meta = yaml.safe_load(match.group(1)) if match else {}
    return str((meta or {}).get("description") or "")


@pytest.mark.parametrize("page", _site_pages())
def test_every_written_page_has_a_snippet_length_description(page: str) -> None:
    description = _description(page)
    assert description, f"{page}: add `description:` to the front matter"
    assert len(description) >= 70, f"{page}: description says too little ({len(description)})"
    if page != _HOME:
        assert len(description) <= seo.MAX_SNIPPET, (
            f"{page}: description is {len(description)} characters; "
            f"a search result cuts it after about {seo.MAX_SNIPPET}"
        )
    # The theme writes it into a double-quoted attribute.
    assert '"' not in description
    assert "`" not in description


def test_no_two_pages_share_a_description() -> None:
    seen: dict[str, str] = {}
    for page in _site_pages():
        description = _description(page)
        assert description not in seen, f"{page} and {seen[description]} share a description"
        seen[description] = page
