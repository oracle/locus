# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
r"""A pipe in the code of a table cell is shown as a pipe.

A table row needs ``\|`` for a pipe inside a cell. Python-Markdown keeps the
backslash when the pipe is in a code span, so a command copied from the page
fails. ``hooks/table_code_pipes.py`` takes the backslash out of the built
page; this runs the hook on what Python-Markdown writes for such a row, and
holds that both sites run it.
"""

from __future__ import annotations

from pathlib import Path

import markdown
import pytest
from hooks.table_code_pipes import on_page_content, unescape_pipes


ROOT = Path(__file__).resolve().parents[2]


def _built(source: str) -> str:
    return markdown.markdown(source, extensions=["tables"])


ROW = (
    "| Command | What it does |\n"
    "|---|---|\n"
    '| `git diff \\| locus -p "review this diff"` | the diff as part of the prompt |\n'
)


def test_python_markdown_keeps_the_backslash_this_hook_is_here_for() -> None:
    assert "<code>git diff \\| locus" in _built(ROW)


def test_the_pipe_in_the_code_of_a_cell_loses_its_backslash() -> None:
    out = unescape_pipes(_built(ROW))

    assert '<code>git diff | locus -p "review this diff"</code>' in out
    assert "\\|" not in out


def test_every_pipe_of_a_cell_is_shown() -> None:
    row = '| Key | Value |\n|---|---|\n| `effort` | `"low" \\| "medium" \\| "high"` |\n'

    assert '<code>"low" | "medium" | "high"</code>' in unescape_pipes(_built(row))


def test_a_header_cell_is_a_cell() -> None:
    row = "| `/sandbox [on \\| off]` | What it does |\n|---|---|\n| a | b |\n"

    assert "<th><code>/sandbox [on | off]</code></th>" in unescape_pipes(_built(row))


def test_code_outside_a_table_is_left_as_written() -> None:
    html = _built("Basic `grep` writes alternation as `a\\|b`.\n")

    assert "<code>a\\|b</code>" in html
    assert unescape_pipes(html) == html


def test_text_of_a_cell_outside_code_is_left_alone() -> None:
    html = "<table><tr><td>a \\| b <code>x</code></td></tr></table>"

    assert unescape_pipes(html) == html


def test_code_that_already_has_break_opportunities_is_handled() -> None:
    html = "<table><tr><td><code>git diff main \\| locus -<wbr>p</code></td></tr></table>"

    assert "<code>git diff main | locus -<wbr>p</code>" in unescape_pipes(html)


def test_hook_entry_point() -> None:
    assert "\\|" not in on_page_content(_built(ROW), page=None, config=None, files=None)


@pytest.mark.parametrize("config", ["mkdocs.yml", "mkdocs.code.yml"])
def test_both_sites_run_the_hook_before_break_opportunities_are_added(config: str) -> None:
    """The second site has a hooks list of its own; a hook left out of it does not run there."""
    hooks = [
        line.strip()[2:]
        for line in (ROOT / config).read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("- hooks/")
    ]

    assert "hooks/table_code_pipes.py" in hooks
    assert hooks.index("hooks/table_code_pipes.py") < hooks.index("hooks/inline_code_breaks.py")
