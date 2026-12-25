# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate weighs the path a file tool will act on, and every path a patch names.

A file tool takes a path from the project folder and gives ``~`` no meaning:
``~/notes`` is a folder named ``~`` in the project. The gate reads the path
the same way, so the file it weighs is the file the tool opens. A patch that
moves a file names two paths, and the place it moves the file to is weighed
like any other file the patch writes.

Nothing is changed here: the tests assert on the decision.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from locus.deepagent.backends.protocol import BackendError
from locus.harness import KIND_READ, KIND_WRITE

from conftest import RecordingHost
from locus_code.engine import render
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


async def make(cwd: Path, mode: str = "accept-edits") -> Session:
    session = await Session.create(cwd=cwd, host=RecordingHost(), model="demo:coder")
    session.gate.mode = mode
    return session


def decide(session: Session, tool: str, kind: str, **args: str) -> tuple[str, str]:
    decision = session.gate.decide(Pending(tool, args, kind))
    return decision.outcome, decision.by


def patch(*lines: str) -> str:
    return "\n".join(("*** Begin Patch", *lines, "*** End Patch"))


#: A path that names ``kept/notes.txt`` in the project when ``~`` is read as a
#: folder name, as the file tools read it: the step after it leads back out of
#: that folder.
SPELLED = "~/../kept/notes.txt"


async def test_a_rule_holds_for_a_path_that_starts_with_a_tilde(project: Path, home: Path) -> None:
    user_settings(home, permissions={"deny": ["Edit(kept/**)", "Read(kept/**)"]})
    session = await make(project)
    # The file tools refuse a path that starts with a tilde. The gate weighs it
    # as the folder name it would be to them, so no answer rests on that refusal.
    with pytest.raises(BackendError):
        session.backend.resolve(SPELLED)

    assert decide(session, "write", KIND_WRITE, path="kept/notes.txt", content="x") == (
        "deny",
        "rule",
    )
    assert decide(session, "write", KIND_WRITE, path=SPELLED, content="x") == ("deny", "rule")
    assert decide(session, "read", KIND_READ, path=SPELLED) == ("deny", "rule")
    added = patch(f"*** Add File: {SPELLED}", "+x")
    assert decide(session, "apply_patch", KIND_WRITE, input=added) == ("deny", "rule")
    await session.close()


async def test_a_file_that_decides_what_runs_later_is_one_under_that_spelling_too(
    project: Path,
) -> None:
    (project / ".git").mkdir()
    session = await make(project)
    assert decide(session, "write", KIND_WRITE, path="~/../.git/config", content="x") == (
        "ask",
        "guard",
    )
    await session.close()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
async def test_a_target_no_file_tool_can_handle_is_refused_under_that_spelling_too(
    project: Path,
) -> None:
    os.mkfifo(project / "pipe")
    session = await make(project)
    assert decide(session, "read", KIND_READ, path="pipe") == ("deny", "guard")
    assert decide(session, "read", KIND_READ, path="~/../pipe") == ("deny", "guard")
    await session.close()


def test_the_paths_of_a_patch_include_where_it_moves_a_file() -> None:
    moved = patch("*** Update File: README.md", "*** Move to: docs/README.md", "@@", "-a", "+b")
    assert render.patch_paths(moved) == ["README.md", "docs/README.md"]


async def test_a_rule_holds_for_the_place_a_patch_moves_a_file_to(
    project: Path, home: Path
) -> None:
    user_settings(home, permissions={"deny": ["Edit(kept/**)"]})
    session = await make(project)
    moved = patch("*** Update File: README.md", "*** Move to: kept/README.md", "@@", "-a", "+b")
    assert decide(session, "apply_patch", KIND_WRITE, input=moved) == ("deny", "rule")
    elsewhere = moved.replace("kept/", "docs/")
    assert decide(session, "apply_patch", KIND_WRITE, input=elsewhere) == ("allow", "mode")
    await session.close()


async def test_a_patch_does_not_move_a_file_onto_the_stored_sign_ins(
    tmp_path: Path, project: Path, home: Path
) -> None:
    # The folder above the project holds the Locus Code home of this test.
    (home / "credentials.json").write_text("{}", encoding="utf-8")
    session = await make(tmp_path)
    place = f"{home.name}/credentials.json"
    added = patch(f"*** Add File: {place}", "+x")
    assert decide(session, "apply_patch", KIND_WRITE, input=added) == ("deny", "guard")
    moved = patch("*** Update File: project/README.md", f"*** Move to: {place}", "@@", "-a", "+b")
    assert decide(session, "apply_patch", KIND_WRITE, input=moved) == ("deny", "guard")
    await session.close()
