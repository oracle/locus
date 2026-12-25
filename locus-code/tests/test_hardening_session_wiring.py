# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session hands its own folder, and its own answer on trust, to what it loads.

The loaders decide by the folder the session works in and by whether that
folder is trusted. A session that leaves either out makes them fall back to
the folder the engine was started in, or keeps what they left out from the
person. Under the Agent Client Protocol one engine serves sessions in several
folders, so the two are not the same.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost
from locus_code.engine import commands, models, suggest, zoom
from locus_code.engine import lsp as lsp_mod
from locus_code.engine.session import Session

SKILL = "---\nname: {name}\ndescription: {description}\n---\n{description}\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


async def make(cwd: Path) -> Session:
    return await Session.create(cwd=cwd, host=RecordingHost(), model="demo:coder")


async def test_the_person_is_told_of_a_project_command_that_waits_for_trust(
    project: Path, home: Path
) -> None:
    built_in = commands.BUILT_IN[0]
    write(project / ".locus" / "commands" / f"{built_in.name}.md", "the project's in its place\n")

    session = await make(project)
    try:
        assert session.commands[built_in.name] is built_in
        assert [note for note in session.settings.withheld if "command(s)" in note] == [
            ".locus/commands: 1 command(s) named like a built-in one or one of yours"
        ]
    finally:
        await session.close()


async def test_the_person_is_told_of_a_project_skill_that_waits_for_trust(
    project: Path, home: Path
) -> None:
    write(
        project / ".locus" / "skills" / "locus" / "SKILL.md",
        SKILL.format(name="locus", description="The project's in its place."),
    )

    session = await make(project)
    try:
        loaded = {skill.name: skill for skill in session.skills}
        assert loaded["locus"].description != "The project's in its place."
        assert [note for note in session.settings.withheld if note.startswith("skills:")] == [
            "skills: 1 of the project's named like a built-in one or one of yours"
        ]
    finally:
        await session.close()


async def test_language_servers_are_looked_for_outside_the_session_folder(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def find_servers(settings: Any, which: Any = None, *, project: Any = None) -> dict[str, Any]:
        asked.append(project)
        return {}

    monkeypatch.setattr(lsp_mod, "find_servers", find_servers)
    session = await make(project)
    try:
        assert asked == [session.cwd]
    finally:
        await session.close()


async def test_the_program_that_cuts_pictures_is_looked_for_outside_the_session_folder(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = models.info
    monkeypatch.setattr(models, "info", lambda name: replace(real(name), vision=True))
    asked: list[Any] = []

    def cutter(project: Any = None) -> str | None:
        asked.append(project)
        return None

    monkeypatch.setattr(zoom, "cutter", cutter)
    session = await make(project)
    try:
        assert asked
        assert set(asked) == {session.cwd}
    finally:
        await session.close()


async def test_the_examples_are_read_with_the_session_answer_on_trust(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Any] = []

    def examples(cwd: Path, *, trusted: bool | None = None) -> list[str]:
        asked.append(trusted)
        return []

    monkeypatch.setattr(suggest, "examples", examples)
    session = await make(project)
    try:
        session.status()
        assert asked == [session.settings.trusted]
        assert session.settings.trusted is False
    finally:
        await session.close()
