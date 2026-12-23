# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The front README stays true on GitHub and on PyPI.

``README.md`` is the first page of the repository and, through
``readme = "README.md"`` in ``pyproject.toml``, the description of the package
on PyPI. Nothing builds it, so nothing notices when it drifts. These tests
hold it to what a build would:

* PyPI shows the file away from the repository, where a relative address
  leads nowhere. Every picture and link is a full address.
* A link to the documentation site leads to a page the site is built from,
  and a link into the repository leads to a file that is there.
* An Oracle Cloud model named on the page is one Oracle lists.
* The table of notebooks names the groups of the site's sidebar, with the
  numbers each group holds.
* No paragraph is a wall of text, and the page carries no emoji.
"""

from __future__ import annotations

import ast
import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
DOCS = ROOT / "docs"
SITE = "https://locusagents.ai/"
MAX_WORDS = 90

#: Chat models on Oracle's public list of OCI Generative AI models that the
#: README names. Check a new name against that list before adding it here.
ORACLE_CLOUD_MODELS = frozenset(
    {
        "openai.gpt-oss-120b",
        "google.gemini-2.5-pro",
        "cohere.command-a-03-2025",
    }
)

_FENCE = re.compile(r"^\s*(```|~~~)")
_ADDRESS = re.compile(r"""(?:\]\(|(?:src|srcset|href)=")([^)"\s]+)""")
_OCI_MODEL = re.compile(r"\boci:([a-z]+\.[a-z0-9][a-z0-9.\-]*[a-z0-9])")
_REPO_FILE = re.compile(
    r"^https://(?:github\.com/oracle/locus/(?:blob|tree)/main|"
    r"raw\.githubusercontent\.com/oracle/locus/main)/(?P<path>[^?#]+)"
)
_NOTEBOOK_ROW = re.compile(r"^\| (\d\d)(?:–(\d\d))? \| ([^|]+?) \|$", re.MULTILINE)
_NOTEBOOK_PAGE = re.compile(r"^notebooks/notebook_(\d+)_\w+\.md$")
_NOT_PROSE = re.compile(r"^(#|\||[-*+] |\d+\. |<|→)")


def _text() -> str:
    return README.read_text(encoding="utf-8")


def _addresses() -> list[str]:
    return _ADDRESS.findall(_text())


def _site_pages() -> list[str]:
    return sorted({a.split("#")[0] for a in _addresses() if a.startswith(SITE)})


def _repository_paths() -> list[str]:
    found = (_REPO_FILE.match(address) for address in _addresses())
    return sorted({match["path"].rstrip("/") for match in found if match})


def _source_of(address: str) -> list[Path]:
    """The files a page of the site can be built from, for its address."""
    path = address.removeprefix(SITE).strip("/")
    if not path:
        return [DOCS / "index.md"]
    name = path.rsplit("/", 1)[-1]
    if path.startswith("notebooks/notebook_"):
        # A notebook's page is generated from the example of the same name.
        return [ROOT / "examples" / f"{name}.py"]
    return [DOCS / f"{path}.md", DOCS / path / "index.md"]


def test_the_readme_has_addresses_to_check() -> None:
    """A pattern that matches nothing would pass every test below."""
    assert len(_addresses()) > 50
    assert len(_site_pages()) > 30
    assert len(_repository_paths()) > 8


def test_every_picture_and_link_is_a_full_address() -> None:
    relative = [address for address in _addresses() if not address.startswith("https://")]
    assert not relative, (
        "README.md is shown on PyPI, away from the repository, so these addresses "
        f"lead nowhere there: {relative}"
    )


@pytest.mark.parametrize("address", _site_pages())
def test_a_link_to_the_site_leads_to_a_page(address: str) -> None:
    sources = _source_of(address)
    assert any(source.is_file() for source in sources), (
        f"{address} is linked from README.md, and none of "
        f"{[str(source.relative_to(ROOT)) for source in sources]} exists"
    )


@pytest.mark.parametrize("path", _repository_paths())
def test_a_link_into_the_repository_leads_to_a_file(path: str) -> None:
    assert (ROOT / path).exists(), f"README.md links {path}, which is not in the repository"


def test_an_oracle_cloud_model_on_the_page_is_one_oracle_lists() -> None:
    named = set(_OCI_MODEL.findall(_text()))
    assert named, "the README names no Oracle Cloud model"
    assert named <= ORACLE_CLOUD_MODELS, (
        f"README.md names {sorted(named - ORACLE_CLOUD_MODELS)}; an Oracle Cloud model "
        "on this page is one on Oracle's public list, recorded in ORACLE_CLOUD_MODELS"
    )


def _notebook_groups(node: Any) -> list[tuple[str, int, int]]:
    """``(name, first, last)`` of every sidebar group that holds only notebooks."""
    groups: list[tuple[str, int, int]] = []
    if isinstance(node, list):
        for item in node:
            groups += _notebook_groups(item)
    elif isinstance(node, dict):
        for name, value in node.items():
            if not isinstance(value, list):
                continue
            pages = [next(iter(i.values())) if isinstance(i, dict) else i for i in value]
            numbers = [
                int(match[1])
                for page in pages
                if isinstance(page, str) and (match := _NOTEBOOK_PAGE.match(page))
            ]
            if numbers and len(numbers) == len(pages):
                groups.append((name, min(numbers), max(numbers)))
            else:
                groups += _notebook_groups(value)
    return groups


def test_the_table_of_notebooks_is_the_sidebar_of_the_site() -> None:
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    # The config carries !!python/name tags; the nav below them is plain YAML.
    sidebar = _notebook_groups(yaml.safe_load(config[config.index("\nnav:") :])["nav"])
    table = [
        (subject, int(first), int(last or first))
        for first, last, subject in _NOTEBOOK_ROW.findall(_text())
    ]
    assert len(sidebar) > 5, "no groups of notebooks were found in mkdocs.yml"
    assert [row[1:] for row in table] == [group[1:] for group in sidebar], (
        "the table of notebooks in README.md and the Notebooks groups of mkdocs.yml "
        "hold different numbers"
    )
    # The sidebar may say more after the name ("The harness — tools, skills, …").
    renamed = [
        (subject, name)
        for (subject, *_), (name, *_) in zip(table, sidebar, strict=True)
        if not name.startswith(subject)
    ]
    assert not renamed, f"README.md and the sidebar name a group differently: {renamed}"


def _prose_paragraphs(text: str) -> list[tuple[int, int, str]]:
    """``(first_line, word_count, opening_words)`` of every paragraph of prose."""
    out: list[tuple[int, int, str]] = []
    paragraph: list[str] = []
    start = 0
    in_fence = False

    def flush() -> None:
        if paragraph and not _NOT_PROSE.match(paragraph[0].lstrip()):
            words = " ".join(line.strip() for line in paragraph).split()
            out.append((start, len(words), " ".join(words[:7])))
        paragraph.clear()

    for number, line in enumerate(text.splitlines(), start=1):
        if _FENCE.match(line):
            flush()
            in_fence = not in_fence
        elif not in_fence and not line.strip():
            flush()
        elif not in_fence:
            if not paragraph:
                start = number
            paragraph.append(line)
    flush()
    return out


def test_the_readme_has_prose_to_measure() -> None:
    assert len(_prose_paragraphs(_text())) > 15


def test_no_paragraph_is_a_wall_of_text() -> None:
    long = [
        f"line {line}: {words} words ({opening} …)"
        for line, words, opening in _prose_paragraphs(_text())
        if words > MAX_WORDS
    ]
    assert not long, (
        f"README.md has paragraphs over {MAX_WORDS} words; split each into short "
        "paragraphs, a list or a table:\n  " + "\n  ".join(long)
    )


def test_the_readme_carries_no_emoji() -> None:
    emoji = sorted(
        {
            f"{char} ({unicodedata.name(char, 'unnamed')})"
            for char in _text()
            if unicodedata.category(char) == "So" and not "\u2500" <= char <= "\u257f"
        }
    )
    assert not emoji, f"README.md carries {emoji}; the page is written without emoji"


def test_the_pipeline_on_the_readme_is_the_one_of_its_example() -> None:
    """The README shows the pipeline and links the whole program.

    The model, the three agents and the pipeline are, statement for statement,
    those of ``examples/war_room.py``: the program a reader is sent to is the
    one the page shows.
    """
    text = _text()
    block = re.search(
        r"```python\n((?:(?!```).)*?war_room = SequentialPipeline.*?)```", text, re.DOTALL
    )
    assert block is not None
    names = {"model", "diagnose", "mitigate", "brief", "war_room"}

    def assigned(source: str) -> dict[str, str]:
        found = {}
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id in names:
                    found[node.targets[0].id] = ast.dump(node)
        return found

    example = (ROOT / "examples" / "war_room.py").read_text(encoding="utf-8")
    shown = assigned(block.group(1))
    assert set(shown) == names
    assert shown == assigned(example)
    assert "(https://github.com/oracle/locus/blob/main/examples/war_room.py)" in text
