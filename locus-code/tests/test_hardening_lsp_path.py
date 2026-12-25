# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``lsp`` tool is asked about the files of the project.

The file it is given is read and handed to a language server. As with the
other read tools, the path is followed through its links first and has to
lie in the project, and it is never where the sign-ins are stored.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus_code.engine import lsp, mcpfiles


class Servers:
    """Language servers that note which was asked for, and start none."""

    languages = ("python",)

    def __init__(self) -> None:
        self.asked: list[str] = []

    def language_for(self, path: str) -> str | None:
        return "python" if path.endswith(".py") else None

    async def client(self, language: str) -> lsp.Client:
        self.asked.append(language)
        raise lsp.LspError("no server is started in this test")


@pytest.fixture
def servers() -> Servers:
    return Servers()


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "notes.py").write_text("kept = 'somewhere else'\n", encoding="utf-8")
    return folder


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("links cannot be made here")


async def test_a_file_outside_the_project_is_not_handed_to_a_server(
    project: Path, elsewhere: Path, servers: Servers
) -> None:
    ask = lsp.make_tool(servers, project).fn  # type: ignore[arg-type]

    for named in (str(elsewhere / "notes.py"), "../elsewhere/notes.py"):
        for operation in ("symbols", "diagnostics", "hover", "workspace_symbols"):
            said = await ask(operation=operation, path=named, line=1)
            assert said.startswith(f"Error: {named} is outside the project folder"), said
    assert servers.asked == []


async def test_a_link_that_leads_out_of_the_project_is_not_followed(
    project: Path, elsewhere: Path, servers: Servers
) -> None:
    link(project / "src" / "linked.py", elsewhere / "notes.py")
    ask = lsp.make_tool(servers, project).fn  # type: ignore[arg-type]

    said = await ask(operation="symbols", path="src/linked.py")

    assert said.startswith("Error: src/linked.py is outside the project folder"), said
    assert servers.asked == []


async def test_where_the_sign_ins_are_stored_is_not_handed_to_a_server(
    tmp_path: Path, servers: Servers
) -> None:
    # A project that holds the Locus Code home folder: the sign-ins are inside it.
    tokens = mcpfiles.tokens_dir()
    tokens.mkdir(parents=True)
    (tokens / "server.py").write_text("token = 'a stand-in'\n", encoding="utf-8")
    ask = lsp.make_tool(servers, tmp_path).fn  # type: ignore[arg-type]

    said = await ask(operation="symbols", path=str(tokens / "server.py"))

    assert said.startswith("Error: ") and "sign-ins" in said, said
    assert servers.asked == []


async def test_a_file_of_the_project_is_asked_about_as_before(
    project: Path, servers: Servers
) -> None:
    ask = lsp.make_tool(servers, project).fn  # type: ignore[arg-type]

    for named in ("src/calc.py", "src/../src/calc.py", str(project / "src" / "calc.py")):
        said = await ask(operation="symbols", path=named)
        assert said == "Error: no server is started in this test"
    assert servers.asked == ["python"] * 3
    assert await ask(operation="symbols", path="src/missing.py") == (
        "Error: src/missing.py is not a file."
    )


def test_a_line_is_not_shown_from_where_the_sign_ins_are_stored(tmp_path: Path) -> None:
    # A server names the files its answers point at: one line of each is shown.
    tokens = mcpfiles.tokens_dir()
    tokens.mkdir(parents=True)
    (tokens / "server.py").write_text("token = 'a stand-in'\n", encoding="utf-8")
    plain = tmp_path / "plain.py"
    plain.write_text("value = 1\n", encoding="utf-8")

    assert lsp._line_of(str(plain), 0, {}) == "value = 1"
    assert lsp._line_of(str(tokens / "server.py"), 0, {}) == ""
