# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The audit record of a patch names the files it changes.

A record says what a call acted on. For ``apply_patch`` that is every file
the patch adds, updates, deletes or moves a file to, not the word "patch".
"""

from __future__ import annotations

from pathlib import Path

from locus.harness import KIND_WRITE

from conftest import RecordingHost
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session


def patch(*lines: str) -> str:
    return "\n".join(("*** Begin Patch", *lines, "*** End Patch"))


async def test_the_record_of_a_patch_names_its_files(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    text = patch(
        "*** Add File: docs/new.md",
        "+new",
        "*** Update File: README.md",
        "*** Move to: docs/README.md",
        "@@",
        "-A sample.",
        "+A sample, moved.",
        "*** Delete File: src/calc.py",
    )
    call = Pending("apply_patch", {"input": text}, KIND_WRITE, asset="patch")

    action = session.gate._action(call, "allow")

    assert action.asset == "docs/new.md, README.md, docs/README.md, src/calc.py"
    await session.close()


async def test_the_record_of_a_patch_that_names_no_file_keeps_what_it_had(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    call = Pending("apply_patch", {"input": "not a patch"}, KIND_WRITE, asset="patch")
    assert session.gate._action(call, "allow").asset == "patch"
    other = Pending("write", {"path": "notes.txt", "content": "x"}, KIND_WRITE, asset="notes.txt")
    assert session.gate._action(other, "allow").asset == "notes.txt"
    await session.close()
