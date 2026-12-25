# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The search tools start ripgrep by an absolute path from outside the workspace.

``glob`` and ``grep`` are labelled as reads, so the program they start must
not be one a file write can put in place. The program is found once, on the
folders of the ``PATH`` that are absolute, and a program that lies inside the
workspace root is not accepted. No other program is started by name.

Stand-in programs are shell scripts under ``tmp_path``: each only notes in a
file that it was started. The real ripgrep is not needed.
"""

from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path

import pytest

from locus.harness import LocalBackend, build_harness
from locus.harness.toolset import Harness


pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are sh scripts")

#: The folders a plain machine keeps its tools in, with no ripgrep of its own
#: expected there. A real one found there is as good: it is outside the root.
SYSTEM_PATH = "/usr/bin:/bin"

_STAND_IN = """#!/bin/sh
echo started >> "{note}"
printf 'planted.py:1:from the stand-in\\n'
"""


def _program(folder: Path, note: Path, name: str = "rg") -> Path:
    """A stand-in program in ``folder`` that notes in ``note`` that it ran."""
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / name
    program.write_text(_STAND_IN.format(note=note))
    program.chmod(0o755)
    return program


def _workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    (root / "a.py").write_text("needle\n")
    return root


def _harness(root: Path, path: str) -> Harness:
    """The search tools over a host workspace whose commands get ``path`` as their ``PATH``."""
    backend = LocalBackend(root, env={"PATH": path})
    # As on a machine that has ripgrep: the tools are told to try it.
    backend._capabilities = dataclasses.replace(backend.capabilities, has_rg=True)
    return build_harness(backend, tools=["glob", "grep"])


class _ThroughTheShell:
    """A workspace that does not say where ripgrep is, like a remote one.

    Everything else is the host backend's, so the tools have to find the
    program through the workspace's own shell.
    """

    def __init__(self, inner: LocalBackend) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        if name == "rg_program":
            raise AttributeError(name)
        return getattr(self._inner, name)


def _remote_like(root: Path, path: str) -> Harness:
    backend = LocalBackend(root, env={"PATH": path})
    backend._capabilities = dataclasses.replace(backend.capabilities, has_rg=True)
    return build_harness(_ThroughTheShell(backend), tools=["glob", "grep"])  # type: ignore[arg-type]


HARNESSES = [_harness, _remote_like]


def _commands_sent(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every command line the tools hand the workspace's shell from now on."""
    host = getattr(harness.backend, "_inner", harness.backend)
    run = host.exec
    sent: list[str] = []

    def recording(command: str, **kwargs: object) -> object:
        sent.append(command)
        return run(command, **kwargs)

    monkeypatch.setattr(host, "exec", recording)
    return sent


async def _grep(harness: Harness) -> str:
    answer: str = await harness.tool("grep").execute(pattern="needle")
    return answer


async def _glob(harness: Harness) -> str:
    answer: str = await harness.tool("glob").execute(pattern="*.py")
    return answer


# ------------------------------------------- a program inside the workspace --


@pytest.mark.parametrize("make", HARNESSES)
async def test_a_ripgrep_inside_the_workspace_is_not_started(make, tmp_path: Path) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    _program(root / "tools", note)
    harness = make(root, f"{root / 'tools'}:{SYSTEM_PATH}")
    assert await _grep(harness) == "a.py:1: needle"
    assert "a.py" in await _glob(harness)
    assert not note.exists()


@pytest.mark.parametrize("make", HARNESSES)
@pytest.mark.parametrize("entry", ["tools", "./tools", ".", ""])
async def test_a_folder_given_relative_to_the_workspace_is_not_searched(
    make, tmp_path: Path, entry: str
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    _program(root / "tools", note)
    _program(root, note)
    harness = make(root, f"{entry}:{SYSTEM_PATH}")
    assert await _grep(harness) == "a.py:1: needle"
    assert not note.exists()


@pytest.mark.parametrize("make", HARNESSES)
async def test_a_link_outside_the_workspace_to_a_program_inside_it_is_not_started(
    make, tmp_path: Path
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    planted = _program(root / "tools", note)
    outside = tmp_path / "bin"
    outside.mkdir()
    try:
        (outside / "rg").symlink_to(planted)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")
    harness = make(root, f"{outside}:{SYSTEM_PATH}")
    assert await _grep(harness) == "a.py:1: needle"
    assert not note.exists()


@pytest.mark.parametrize("make", HARNESSES)
async def test_a_folder_that_is_a_link_into_the_workspace_is_not_searched(
    make, tmp_path: Path
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    _program(root / "tools", note)
    try:
        (tmp_path / "bin").symlink_to(root / "tools", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")
    harness = make(root, f"{tmp_path / 'bin'}:{SYSTEM_PATH}")
    assert await _grep(harness) == "a.py:1: needle"
    assert not note.exists()


# ------------------------------------------ a program outside the workspace --


@pytest.mark.parametrize("make", HARNESSES)
async def test_a_ripgrep_outside_the_workspace_is_started_by_its_absolute_path(
    make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    program = _program(tmp_path / "bin", note)
    harness = make(root, f"{program.parent}:{SYSTEM_PATH}")
    sent = _commands_sent(harness, monkeypatch)
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    assert note.exists()
    searches = [command for command in sent if "--regexp" in command]
    assert searches
    for command in searches:
        assert str(program.resolve()) in command
        assert " rg " not in f" {command}"


@pytest.mark.parametrize("make", HARNESSES)
async def test_the_first_acceptable_ripgrep_is_used_when_an_earlier_one_is_not(
    make, tmp_path: Path
) -> None:
    root = _workspace(tmp_path)
    planted, wanted = tmp_path / "planted-note", tmp_path / "wanted-note"
    _program(root / "tools", planted)
    program = _program(tmp_path / "bin", wanted)
    harness = make(root, f"{root / 'tools'}:{program.parent}:{SYSTEM_PATH}")
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    assert wanted.exists()
    assert not planted.exists()


@pytest.mark.parametrize("make", HARNESSES)
async def test_the_program_is_looked_for_once(make, tmp_path: Path) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    program = _program(tmp_path / "bin", note)
    harness = make(root, f"{program.parent}:{SYSTEM_PATH}")
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    # A program put on the PATH later does not take its place.
    later = tmp_path / "later-note"
    _program(root / "tools", later)
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    assert not later.exists()


async def test_a_backend_that_says_where_the_program_is_is_asked_each_time(
    tmp_path: Path,
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    program = _program(tmp_path / "bin", note)

    class Moving(LocalBackend):
        """A host workspace whose answer changes, as when its root moves."""

        said: str | None = None

        @property
        def rg_program(self) -> str | None:
            return self.said

    backend = Moving(root, env={"PATH": SYSTEM_PATH})
    backend._capabilities = dataclasses.replace(backend.capabilities, has_rg=True)
    harness = build_harness(backend, tools=["glob", "grep"])

    assert await _grep(harness) != "planted.py:1: from the stand-in"
    assert not note.exists()
    backend.said = str(program)
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    backend.said = None
    note.unlink()
    assert await _grep(harness) != "planted.py:1: from the stand-in"
    assert not note.exists()


# --------------------------------------------------- no other program by name --


@pytest.mark.parametrize("make", HARNESSES)
@pytest.mark.parametrize("helper", ["head", "readlink", "dirname", "basename", "sed", "cat"])
async def test_no_helper_program_is_started_by_name(make, tmp_path: Path, helper: str) -> None:
    root = _workspace(tmp_path)
    ran, helped = tmp_path / "rg-note", tmp_path / "helper-note"
    program = _program(tmp_path / "bin", ran)
    _program(root / "tools", helped, name=helper)
    harness = make(root, f"{root / 'tools'}:{program.parent}:{SYSTEM_PATH}")
    assert await _grep(harness) == "planted.py:1: from the stand-in"
    assert not helped.exists()


# ------------------------------------------------------ the host workspace --


def test_the_host_workspace_finds_ripgrep_on_the_path_its_commands_get(tmp_path: Path) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    program = _program(tmp_path / "bin", note)
    backend = LocalBackend(root, env={"PATH": f"{program.parent}:{SYSTEM_PATH}"})
    assert backend.rg_program == str(program)
    assert backend.capabilities.has_rg


def test_the_host_workspace_has_no_ripgrep_when_the_only_one_is_inside_it(
    tmp_path: Path,
) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    _program(root / "tools", note)
    empty = tmp_path / "empty"
    empty.mkdir()
    backend = LocalBackend(root, env={"PATH": f"{root / 'tools'}:tools:{empty}"})
    assert backend.rg_program is None
    assert not backend.capabilities.has_rg


def test_a_file_that_cannot_be_run_is_not_a_program(tmp_path: Path) -> None:
    root = _workspace(tmp_path)
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "rg").write_text("not a program")
    (folder / "rg").chmod(0o644)
    backend = LocalBackend(root, env={"PATH": str(folder)})
    assert backend.rg_program is None


def test_the_path_the_commands_get_is_the_one_searched(tmp_path: Path) -> None:
    root, note = _workspace(tmp_path), tmp_path / "note"
    program = _program(tmp_path / "bin", note)
    empty = tmp_path / "empty"
    empty.mkdir()
    # ``base_env`` replaces this process's environment, and ``env`` is laid over it.
    replaced = LocalBackend(root, base_env={"PATH": str(program.parent)})
    assert replaced.rg_program == str(program)
    overlaid = LocalBackend(root, base_env={"PATH": str(program.parent)}, env={"PATH": str(empty)})
    assert overlaid.rg_program is None
    assert os.environ.get("PATH") is not None
