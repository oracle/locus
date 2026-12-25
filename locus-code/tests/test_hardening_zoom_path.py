# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``zoom_image`` reads the pictures of the project, as the other read tools read its files.

The path is followed through its links first. What it leads to has to lie in
the project, and is never where the sign-ins are stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from locus_code.engine import mcpfiles, zoom
from test_hardening_zoom_decoder import MAGICK, Started, png


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Started:
    return Started(monkeypatch)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "shot.png").write_bytes(png())
    return folder


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    (folder / "shot.png").write_bytes(png())
    return folder


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("links cannot be made here")


async def test_a_picture_outside_the_project_is_not_read(
    project: Path, elsewhere: Path, started: Started
) -> None:
    made = zoom.make_tool(lambda: project, lambda: True, MAGICK)

    for named in (
        str(elsewhere / "shot.png"),
        "../elsewhere/shot.png",
        "sub/../../elsewhere/shot.png",
    ):
        said = await made.fn(named)
        assert said.startswith(f"Error: {named} is outside the project folder"), said
    assert started.commands == []


async def test_a_path_from_the_home_folder_is_outside_too(
    project: Path, elsewhere: Path, started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(elsewhere))
    monkeypatch.setenv("USERPROFILE", str(elsewhere))
    made = zoom.make_tool(lambda: project, lambda: True, MAGICK)

    said = await made.fn("~/shot.png")

    assert said.startswith("Error: ~/shot.png is outside the project folder"), said
    assert started.commands == []


async def test_a_link_that_leads_out_of_the_project_is_not_read(
    project: Path, elsewhere: Path, started: Started
) -> None:
    link(project / "linked.png", elsewhere / "shot.png")
    made = zoom.make_tool(lambda: project, lambda: True, MAGICK)

    said = await made.fn("linked.png")

    assert said.startswith("Error: linked.png is outside the project folder"), said
    assert started.commands == []


async def test_where_the_sign_ins_are_stored_is_never_read(
    tmp_path: Path, started: Started
) -> None:
    # A project that holds the Locus Code home folder: the sign-ins are inside it.
    tokens = mcpfiles.tokens_dir()
    tokens.mkdir(parents=True)
    (tokens / "shot.png").write_bytes(png())
    assert tmp_path in tokens.parents
    made = zoom.make_tool(lambda: tmp_path, lambda: True, MAGICK)

    said = await made.fn(str(tokens / "shot.png"))

    assert "sign-ins" in said and said.startswith("Error: "), said
    assert started.commands == []


async def test_a_picture_inside_the_project_is_read_as_before(
    project: Path, started: Started
) -> None:
    (project / "sub").mkdir()
    link(project / "sub" / "linked.png", project / "shot.png")
    made = zoom.make_tool(lambda: project, lambda: True, MAGICK)

    for named in ("shot.png", "sub/../shot.png", str(project / "shot.png"), "sub/linked.png"):
        started.commands.clear()
        said = await made.fn(named)
        # The stand-in program writes nothing: getting that far is what is asked here.
        assert said == f"Error: {named}: the region was not written.", said
        assert started.commands
    assert await made.fn("nowhere.png") == "Error: there is no file at nowhere.png."


async def test_on_windows_a_name_that_opens_something_else_is_refused(
    project: Path, started: Started, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    made = zoom.make_tool(lambda: project, lambda: True, MAGICK)

    said = await made.fn("aux.png")

    assert said.startswith("Error: aux.png is a device of the system"), said
    assert started.commands == []
