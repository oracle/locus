# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The archive of tool outputs is the session's own, and only the person turns it on.

It holds what tools returned, as plain text: file contents, command output.
It is kept where the conversation is kept, readable by its owner alone, and
is reached by ids, never by a path the agent names.
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost
from locus_code.engine.session import Session, observing
from locus_code.engine.settings import load_settings
from test_observation import ID, Reader, big_files, read_them_all, turned


def test_a_project_nobody_trusted_does_not_turn_it_on(project: Path) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"observationPack": True}), encoding="utf-8"
    )

    settings = load_settings(project, trusted=False)

    assert settings.observation_pack == {}
    assert any("archiving large tool outputs" in held for held in settings.withheld)


async def test_the_administrator_can_hold_it_off(
    project: Path, home: Path, administrator: Callable[[Any], Path]
) -> None:
    turned(home, True)
    administrator({"observationPack": False})

    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert session.status()["observationPack"] == ""
    assert "obs_recall" not in session.status()["tools"]
    await session.close()


@pytest.mark.skipif(sys.platform == "win32", reason="modes are POSIX")
async def test_the_archive_is_in_the_sessions_folder_and_its_owners_alone(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    Reader(monkeypatch)
    session = await read_them_all(project)

    archive = observing.archive_of(session.store.dir, session.id)
    kept = [path for path in archive.rglob("*") if path.is_file()]
    assert kept, "something was archived"
    for path in kept:
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0, f"{path.name} is open to others"
    assert stat.S_IMODE(archive.stat().st_mode) & 0o077 == 0
    assert home in archive.parents, "with the session, not in a temp folder others can write"
    await session.close()


async def test_only_an_id_reads_the_archive_and_never_a_path(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    reader = Reader(monkeypatch)
    session = await read_them_all(project)
    assert ID.search(reader.sent[-1][0])
    secret = home / "outside.txt"
    secret.write_text("not an archived output\n", encoding="utf-8")
    recall = session._recall_tool()

    for named in (str(secret), "../../../outside.txt", "obs_../../outside", "", "obs_" + "0" * 24):
        with pytest.raises(ValueError, match="observation id"):
            await recall.execute(id=named)
    await session.close()
