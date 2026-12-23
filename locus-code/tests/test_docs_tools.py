# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Every tool the agent can have is on the tools reference page.

``docs/code/tools-reference.md`` lists the tools by group. A tool added to the
engine and not to that page is one a reader cannot look up, and one whose
permission behaviour nobody wrote down. The names come from three places:

* the tools a session has when it starts in a project,
* the names the engine gives a tool where it makes one (``tool(name="...")``),
  which covers the tools a session has only with a setting, a sign-in or a
  program on the machine,
* the name constants of the modules that make their tools from one.

The page is in the repository, not in a release: the test is skipped where
the documentation is not there.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from locus_code.engine import (
    browser,
    codemode,
    dropped,
    ledger,
    mcpres,
    memory,
    teams,
    workflows,
    worktree,
    zoom,
)
from locus_code.engine.background import base as background
from locus_code.engine.media import base as media
from locus_code.engine.session import Session
from locus_code.engine.wake import base as wake

ENGINE = Path(__file__).resolve().parents[1] / "src" / "locus_code" / "engine"
PAGE = Path(__file__).resolve().parents[2] / "docs" / "code" / "tools-reference.md"

_MADE = re.compile(r'\btool\(\s*name="(\w+)"')

#: Tools of an MCP server are named by the person's settings, not by the engine.
_FROM_A_SERVER = "mcp__"


def _named_where_made() -> set[str]:
    names: set[str] = set()
    for path in ENGINE.rglob("*.py"):
        names.update(_MADE.findall(path.read_text(encoding="utf-8")))
    return names


def _named_by_a_constant() -> set[str]:
    return {
        codemode.NAME,
        dropped.NAME,
        teams.NAME,
        workflows.NAME,
        zoom.NAME,
        *background.NAMES,
        *browser.NAMES,
        *ledger.NAMES,
        *mcpres.NAMES,
        *media.TOOLS,
        *memory.NAMES,
        *wake.NAMES,
        *worktree.NAMES,
    }


def _missing(names: set[str]) -> list[str]:
    page = PAGE.read_text(encoding="utf-8")
    return sorted(name for name in names if f"`{name}`" not in page)


@pytest.fixture(autouse=True)
def _the_page_is_there() -> None:
    if not PAGE.is_file():
        pytest.skip("the documentation is not part of this copy")


def test_the_engine_still_names_its_tools_where_this_test_looks() -> None:
    # A refactor that moves the names would leave the tests below with nothing to check.
    assert {"task", "web_fetch", "ask_user", "lsp"} <= _named_where_made()
    assert {"run_code", "remember", "generate_image"} <= _named_by_a_constant()


def test_every_tool_the_engine_makes_is_on_the_tools_page() -> None:
    assert _missing(_named_where_made() | _named_by_a_constant()) == []


async def test_every_tool_of_a_session_is_on_the_tools_page(session: Session) -> None:
    tools = {name for name in session.status()["tools"] if not name.startswith(_FROM_A_SERVER)}
    assert {"read", "edit", "bash", "grep"} <= tools
    assert _missing(tools) == []
