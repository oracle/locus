# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A path that starts with a tilde gets one answer from every workspace.

No workspace expands ``~`` to a home folder. Read as a folder name, a path
such as ``~/../notes.txt`` stays inside the root, so a containment check
alone lets it through, while whoever weighs the call beforehand may read the
same text as a place under the home folder. Each backend refuses the
spelling, and the file tools say why, so the model names the file another
way.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from locus.deepagent.backends.protocol import BackendError
from locus.deepagent.backends.state import StateBackend
from locus.deepagent.tools.filesystem import make_filesystem_tools
from locus.harness.session import SessionBackend
from locus.harness.tools.common import outside
from tests.unit.harness.conftest import FILE_BACKENDS, make_backend


SPELLINGS = ["~", "~/notes.txt", "./~/notes.txt", "~/../notes.txt", "~other/notes.txt"]


@pytest.mark.parametrize("kind", FILE_BACKENDS)
@pytest.mark.parametrize("path", SPELLINGS)
def test_every_backend_refuses_a_path_that_starts_with_a_tilde(
    kind: str, path: str, root: Path
) -> None:
    backend = make_backend(kind, root)

    with pytest.raises(BackendError) as refused:
        backend.resolve(path)

    assert refused.value.code == "invalid_path"


@pytest.mark.parametrize("kind", FILE_BACKENDS)
@pytest.mark.parametrize("path", ["notes~.txt", "src/~backup/notes.txt", "a/~"])
def test_a_tilde_anywhere_else_is_part_of_a_name(kind: str, path: str, root: Path) -> None:
    backend = make_backend(kind, root)

    assert backend.resolve(path).endswith(path)


@pytest.mark.parametrize("path", SPELLINGS)
def test_a_workspace_on_another_machine_refuses_it_before_anything_is_run(path: str) -> None:
    # Deciding takes no command: the stand-in for the sandbox can do nothing.
    backend = SessionBackend(object(), root="/workspace")  # type: ignore[arg-type]

    with pytest.raises(BackendError) as refused:
        backend.resolve(path)

    assert refused.value.code == "invalid_path"
    assert backend.resolve("src/~backup/notes.txt") == "/workspace/src/~backup/notes.txt"


def test_the_refusal_says_the_tilde_is_not_a_home_folder() -> None:
    said = str(outside("~/notes.txt", "/workspace"))

    assert "'~'" in said
    assert "home folder" in said
    assert "escapes the workspace" not in said


def test_the_refusal_for_a_path_outside_the_workspace_reads_as_before() -> None:
    assert str(outside("../notes.txt", "/workspace")) == (
        "path escapes the workspace (/workspace): ../notes.txt"
    )


# ------------------------------------------------- the deep agent's search --


def _grep(backend: StateBackend, **arguments: object) -> str:
    tools = {tool.name: tool for tool in make_filesystem_tools(backend)}
    return str(tools["grep"].fn(**arguments))


def test_a_pattern_that_does_not_compile_is_an_answer_not_an_exception() -> None:
    backend = StateBackend()
    backend.write("/a.txt", "hello")

    assert _grep(backend, pattern="(", path="/").startswith("invalid_pattern: ")
    assert _grep(backend, pattern="a" * 30_000, path="/").startswith("invalid_pattern: ")


def test_a_pattern_that_compiles_still_searches() -> None:
    backend = StateBackend()
    backend.write("/a.txt", "hello")

    found = json.loads(_grep(backend, pattern="hel+o", path="/"))

    assert [match["path"] for match in found] == ["/a.txt"]
