# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Unit: the redirects hook maps old URLs to live pages, and never hides a real page."""

from __future__ import annotations

from pathlib import Path

import pytest
from hooks.redirects import MAP_FILE, read_redirects, redirect_page, write_redirects
from mkdocs.exceptions import PluginError


SITE_URL = "https://locusagents.ai/"


def _page(site: Path, path: str, body: str = "<html>real</html>") -> None:
    (site / path).mkdir(parents=True, exist_ok=True)
    (site / path / "index.html").write_text(body, encoding="utf-8")


def test_map_file_parses_and_every_old_path_differs_from_its_target() -> None:
    redirects = read_redirects(MAP_FILE.read_text(encoding="utf-8"))
    assert redirects["tutorials/"] == "notebooks/"
    assert all(old != new for old, new in redirects.items())
    assert all(old.endswith("/") and new.endswith("/") for old, new in redirects.items())


def test_map_targets_are_not_themselves_redirected() -> None:
    redirects = read_redirects(MAP_FILE.read_text(encoding="utf-8"))
    assert not set(redirects.values()) & set(redirects)


def test_comments_and_blank_lines_are_skipped() -> None:
    assert read_redirects("# note\n\nold/ new/  # why\n") == {"old/": "new/"}


@pytest.mark.parametrize("text", ["old/\n", "a/ b/ c/\n", "a/ b/\na/ c/\n"])
def test_malformed_or_duplicate_lines_fail(text: str) -> None:
    with pytest.raises(PluginError):
        read_redirects(text)


def test_redirect_page_points_at_the_target() -> None:
    html = redirect_page("https://locusagents.ai/notebooks/notebook_02_basic_agent/")
    assert (
        '<link rel="canonical" href="https://locusagents.ai/notebooks/notebook_02_basic_agent/">'
        in html
    )
    assert (
        '<meta http-equiv="refresh" content="0; url=https://locusagents.ai/notebooks/notebook_02_basic_agent/">'
        in html
    )


def test_writes_redirect_pages(tmp_path: Path) -> None:
    _page(tmp_path, "notebooks/notebook_02_basic_agent")
    written = write_redirects(
        tmp_path,
        SITE_URL,
        {"tutorials/tutorial_01_basic_agent/": "notebooks/notebook_02_basic_agent/"},
    )
    assert written == 1
    html = (tmp_path / "tutorials/tutorial_01_basic_agent/index.html").read_text(encoding="utf-8")
    assert "url=https://locusagents.ai/notebooks/notebook_02_basic_agent/" in html


def test_a_real_page_is_never_replaced(tmp_path: Path) -> None:
    _page(tmp_path, "notebooks")
    _page(tmp_path, "tutorials")
    assert write_redirects(tmp_path, SITE_URL, {"tutorials/": "notebooks/"}) == 0
    assert (tmp_path / "tutorials/index.html").read_text(encoding="utf-8") == "<html>real</html>"


def test_missing_target_fails_the_build(tmp_path: Path) -> None:
    with pytest.raises(PluginError, match="not a page of the site"):
        write_redirects(tmp_path, SITE_URL, {"old/": "gone/"})
