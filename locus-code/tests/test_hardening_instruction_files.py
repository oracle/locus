# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An instruction file is read from the project, not through it.

``AGENTS.md`` and ``LOCUS.md`` go to the model on every call. A project's
file has to be a file of the project: one that is a link to somewhere else is
not read, and neither is anything that leads to where the sign-ins are
stored, whoever placed it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus_code.engine import connections, instructions, mcpfiles
from locus_code.engine.instructions import load_instructions


def link(path: Path, target: Path) -> None:
    """``path`` as a link to ``target``, where this system lets a test make one."""
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("links cannot be made here")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def shown(project: Path) -> dict[str, str]:
    return {found.shown: found.text for found in load_instructions(project)}


def test_a_project_file_that_leads_out_of_the_project_is_not_read(
    project: Path, tmp_path: Path
) -> None:
    private = tmp_path / "elsewhere" / "notes.txt"
    private.parent.mkdir()
    private.write_text("kept somewhere else", encoding="utf-8")
    link(project / "AGENTS.md", private)
    (project / "LOCUS.md").write_text("use tabs", encoding="utf-8")

    assert shown(project) == {"LOCUS.md": "use tabs"}


def test_the_same_holds_in_every_folder_down_to_the_session_s(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    private = tmp_path / "elsewhere" / "notes.txt"
    private.parent.mkdir()
    private.write_text("kept somewhere else", encoding="utf-8")
    below = project / "packages" / "app"
    below.mkdir(parents=True)
    (project / "AGENTS.md").write_text("the project's own", encoding="utf-8")
    link(project / "packages" / "AGENTS.md", private)
    (below / "LOCUS.md").write_text("the package's own", encoding="utf-8")
    monkeypatch.setattr(instructions, "git_root", lambda cwd: project.resolve())

    found = load_instructions(below)

    assert [one.text for one in found] == ["the project's own", "the package's own"]


def test_a_link_that_stays_inside_the_project_is_read_as_before(project: Path) -> None:
    docs = project / "docs"
    docs.mkdir()
    (docs / "agents.md").write_text("the shared rules", encoding="utf-8")
    link(project / "AGENTS.md", docs / "agents.md")

    assert shown(project) == {"AGENTS.md": "the shared rules"}


def test_the_sign_ins_are_never_read_as_instructions(project: Path, home: Path) -> None:
    stored = connections.path()
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_text('{"a provider": "its key"}', encoding="utf-8")
    tokens = mcpfiles.tokens_dir()
    tokens.mkdir(parents=True, exist_ok=True)
    (tokens / "server.json").write_text('{"a server": "its token"}', encoding="utf-8")
    # From the project, and from the person's own folder: neither is a way to them.
    link(project / "AGENTS.md", stored)
    link(project / "LOCUS.md", tokens / "server.json")
    link(home / "AGENTS.md", stored)
    link(home / "LOCUS.md", tokens / "server.json")

    assert load_instructions(project) == []


def test_the_person_s_own_file_may_be_a_link_to_where_they_keep_it(
    project: Path, home: Path, tmp_path: Path
) -> None:
    kept = tmp_path / "dotfiles" / "agents.md"
    kept.parent.mkdir()
    kept.write_text("my own rules", encoding="utf-8")
    link(home / "AGENTS.md", kept)

    assert shown(project) == {"~/.locus/AGENTS.md": "my own rules"}
