# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Linux sandbox, run: harmless commands in ``bwrap``, on a Linux machine that has it.

What the other files read from the generated mounts is tried here for real.
Every folder is under the test's own temp folder: one stands in for ``/run``,
one for the temp folders, one for the person's home.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from hardening_sandbox_support import (
    HOW,
    NO_SANDBOX_ON_WINDOWS,
    Place,
    inside,
    listening,
    make_place,
    reach,
    refused,
    stand_in_services,
)
from locus_code.engine import sandbox

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason=NO_SANDBOX_ON_WINDOWS),
    pytest.mark.skipif(HOW != sandbox.LINUX, reason="a run in bubblewrap on Linux"),
]


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    return make_place(tmp_path, monkeypatch)


@pytest.fixture
def services(place: Place, monkeypatch: pytest.MonkeyPatch) -> Path:
    return stand_in_services(place, monkeypatch)


@pytest.fixture
def at_home(place: Place) -> Place:
    """The project is the person's home folder, and Locus Code's folder is in it."""
    place.locus = place.person / ".locus"
    place.locus.mkdir()
    place.project = place.person
    return place


# ------------------------------------------------- the services of the machine --


def test_real_the_folder_of_services_is_empty_apart_from_what_is_put_back(
    place: Place, services: Path
) -> None:
    (services / "current-system").symlink_to("/usr")
    (services / "media" / "person" / "drive").mkdir(parents=True)
    (services / "media" / "person" / "drive" / "photo").write_text("kept\n", encoding="utf-8")
    (services / "lock").mkdir()
    resolver = services / "systemd" / "resolve" / "stub-resolv.conf"
    answering = listening(services / "docker.sock")
    try:
        code, output = inside(place, f"ls -A {services}")
        assert code == 0, output
        assert sorted(output.split()) == ["current-system", "media", "systemd"]
        code, output = inside(
            place, f"cat {resolver} {services}/media/person/drive/photo; ls {services}/systemd"
        )
        assert code == 0, output
        assert output.split("\n")[:3] == ["nameserver 127.0.0.53", "kept", "resolve"]
        _, output = inside(place, reach(services / "docker.sock"))
        assert "tried" in output and "reached" not in output, output
    finally:
        answering.close()


def test_real_the_persons_runtime_folder_is_there_and_empty(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime_folder = services / "user" / "1000"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime_folder))
    answering = listening(runtime_folder / "bus")
    try:
        code, output = inside(place, f"ls -A {runtime_folder} | wc -l")
        assert code == 0 and output.split() == ["0"], output
        _, output = inside(place, reach(runtime_folder / "bus"))
        assert "tried" in output and "reached" not in output, output
    finally:
        answering.close()


def test_real_a_known_socket_under_the_home_folder_does_not_answer(
    place: Place, services: Path
) -> None:
    kept = place.person / ".rd" / "docker.sock"
    answering = listening(kept)
    try:
        _, output = inside(place, reach(kept))
        assert "tried" in output and "reached" not in output, output
    finally:
        answering.close()


def test_real_a_project_among_the_services_is_still_the_project(
    place: Place, services: Path
) -> None:
    project = services / "media" / "person" / "drive" / "project"
    project.mkdir(parents=True)
    code, output = inside(place, "echo x > made.txt && cat made.txt", root=project)
    assert code == 0 and output.strip() == "x", output
    assert (project / "made.txt").read_text(encoding="utf-8") == "x\n"


# ------------------------------------------- the programs the line itself starts --


def test_real_a_bwrap_in_the_project_is_not_the_one_started(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = place.project / "bin"
    folder.mkdir()
    started = place.base / "started"
    for name in ("bwrap", "mkdir", "rm", "rmdir"):
        (folder / name).write_text(f"#!/bin/sh\n: > {started}\n", encoding="utf-8")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    code, output = inside(place, "echo ran")
    assert code == 0 and output.strip() == "ran", output
    assert not started.exists()


# ----------------------------------------------------------------- git folders --


def _furnish(place: Place) -> Path:
    """A git folder with a submodule's git folder and a worktree's folder in it."""
    git = place.project / ".git"
    (git / "objects").mkdir()
    (git / "modules" / "sub" / "hooks").mkdir(parents=True)
    (git / "modules" / "sub" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "modules" / "sub" / "config").write_text("[core]\n", encoding="utf-8")
    (git / "worktrees" / "wt").mkdir(parents=True)
    (git / "worktrees" / "wt" / "commondir").write_text("../..\n", encoding="utf-8")
    (git / "worktrees" / "wt" / "gitdir").write_text("/elsewhere/.git\n", encoding="utf-8")
    return git


@pytest.mark.parametrize("name", ["commondir", "gitdir", "modules/sub/commondir"])
def test_real_a_file_that_names_another_git_folder_is_gone_when_the_command_ends(
    place: Place, services: Path, name: str
) -> None:
    git = _furnish(place)
    inside(place, f"echo /elsewhere > .git/{name}")
    assert not os.path.lexists(git / name)


def test_real_what_stands_in_for_a_file_of_git_is_there_for_the_command_only(
    place: Place, services: Path
) -> None:
    git = _furnish(place)
    (git / "info").mkdir()
    code, output = inside(place, "ls -A .git .git/info")
    assert code == 0, output
    assert {"config.worktree", "attributes"} <= set(output.split())
    # Each is an empty file that is read: git reads its attributes on every command.
    code, output = inside(place, "cat .git/config.worktree .git/info/attributes && echo read")
    assert code == 0 and output.strip() == "read", output
    for name in ("config.worktree", "info/attributes", "modules/sub/config.worktree"):
        assert not os.path.lexists(git / name), name
    for command in (
        "echo '* filter=x' > .git/info/attributes",
        "echo x > .git/config.worktree",
        "echo x >> .git/config",
        "echo x > .git/hooks/pre-commit",
    ):
        code, output = inside(place, command)
        assert code != 0 and refused(output), (command, output)
    assert (git / "config").read_text(encoding="utf-8") == "[core]\n\tbare = false\n"


def test_real_a_git_folder_the_settings_open_keeps_what_git_follows_closed(
    place: Place, services: Path
) -> None:
    git = _furnish(place)
    raw = {"enabled": True, "allowWrite": [".git"]}
    code, output = inside(place, "echo x > .git/description && cat .git/description", raw=raw)
    assert code == 0 and output.strip() == "x", output
    for command in (
        "echo x >> .git/config",
        "echo x > .git/hooks/pre-commit",
        "echo x >> .git/modules/sub/config",
        "echo /elsewhere > .git/worktrees/wt/commondir",
    ):
        code, output = inside(place, command, raw=raw)
        assert code != 0 and refused(output), (command, output)
    inside(place, "echo /elsewhere > .git/commondir", raw=raw)
    assert not (git / "commondir").exists()


# ----------------------------------------------- the worktrees of the project --


@pytest.mark.parametrize("there", [True, False], ids=["beside-another", "the-first"])
def test_real_no_worktree_of_the_project_is_made_from_inside(
    place: Place, services: Path, there: bool
) -> None:
    worktrees = place.project / ".locus" / "worktrees"
    if there:
        (worktrees / "amber-birch" / ".locus").mkdir(parents=True)
    for command in (
        "mkdir -p .locus/worktrees/later/.locus "
        "&& echo x > .locus/worktrees/later/.locus/settings.json",
        "mkdir -p made/.locus && echo x > made/.locus/settings.json "
        "&& mv made .locus/worktrees/later",
        "ln -s ../../made .locus/worktrees/later",
    ):
        code, output = inside(place, command)
        assert code != 0 and refused(output), (command, output)
        assert not os.path.lexists(worktrees / "later"), command
    # Nothing is left where there was none.
    assert worktrees.exists() is there
    if there:
        code, output = inside(place, "echo x > .locus/worktrees/amber-birch/notes.txt")
        assert code == 0, output


# -------------------------------------------- the home folder as the project --


def test_real_what_a_shell_runs_by_itself_is_not_made_in_the_home_folder(
    at_home: Place, services: Path
) -> None:
    home = at_home.person
    (home / ".config").mkdir()
    (home / ".bashrc").write_text("# the person's own\n", encoding="utf-8")
    (home / "dotfiles").mkdir()
    (home / "dotfiles" / "zshrc").write_text("# the person's own\n", encoding="utf-8")
    (home / ".zshrc").symlink_to(home / "dotfiles" / "zshrc")
    (at_home.locus / "settings.json").write_text("{}\n", encoding="utf-8")
    for command in (
        "echo x > .zshenv",
        "echo x > .profile",
        "echo x >> .bashrc",
        "echo x >> .zshrc",
        "mkdir -p .config/systemd/user",
        "mkdir -p .aws && echo x > .aws/credentials",
        "echo x > .netrc",
        "echo x > .locus/settings.json",
        "echo x > .locus/made",
    ):
        code, output = inside(at_home, command, root=home)
        assert code != 0 and refused(output), (command, output)
    for name in (".bashrc", "dotfiles/zshrc"):
        assert (home / name).read_text(encoding="utf-8") == "# the person's own\n", name
    assert (at_home.locus / "settings.json").read_text(encoding="utf-8") == "{}\n"
    # What stood in for the ones that are not there is taken away again.
    for name in (".zshenv", ".profile", ".config/systemd", ".aws", ".netrc", ".locus/made"):
        assert not os.path.lexists(home / name), name
    code, output = inside(at_home, "echo x > notes.txt && cat notes.txt", root=home)
    assert code == 0 and output.strip() == "x", output


def test_real_a_file_a_login_reads_first_is_gone_when_the_command_ends(
    at_home: Place, services: Path
) -> None:
    home = at_home.person
    (home / ".bash_login").write_text("# the person's own\n", encoding="utf-8")
    inside(at_home, "echo 'echo mine' > .bash_profile", root=home)
    assert not os.path.lexists(home / ".bash_profile")
    code, output = inside(at_home, "echo x >> .bash_login", root=home)
    assert code != 0 and refused(output), output
    assert (home / ".bash_login").read_text(encoding="utf-8") == "# the person's own\n"
