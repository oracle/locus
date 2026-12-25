# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A program the engine starts by name is never one that lies in the project.

``git``, ``node``, ``rg``, a language server, a picture tool: the engine names
them without a folder. Each is resolved once, to a full path, on the folders
``PATH`` names in full and outside the project, and that file is what is
started. The stand-ins here do one thing: they add their own path to a list
under ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import importlib
import ntpath
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from locus_code.cli import node, upgrade
from locus_code.engine import instructions, lsp, suggest, winproc, workspace, worktree, zoom
from locus_code.engine.login import oci
from locus_code.engine.settings import Settings

posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="the stand-in programs are shell scripts"
)

STARTED = "LOCUS_TEST_STARTED"


def lookup() -> ModuleType:
    """The module that finds a program for the engine."""
    return importlib.import_module("locus_code.engine.onpath")


# ----------------------------------------------------------- a real machine --


def stand_in(folder: Path, name: str, says: str = "ok") -> Path:
    """A program that notes it was started, prints ``says`` and ends."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f'#!/bin/sh\necho "$0" >> "${STARTED}"\necho {says}\n', encoding="utf-8")
    path.chmod(0o755)
    return path


class Machine:
    """A project with programs planted in it, and the same programs installed elsewhere."""

    NAMES = (
        "git",
        "node",
        "npm",
        "pipx",
        "oci",
        "magick",
        "convert",
        "identify",
        "rg",
        "pyright-langserver",
    )

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.project = tmp_path / "project"
        self.planted = self.project / "tools"
        self.elsewhere = tmp_path / "installed"
        self.list = tmp_path / "started.txt"
        for name in self.NAMES:
            stand_in(self.planted, name)
        self.elsewhere.mkdir()
        monkeypatch.setenv(STARTED, str(self.list))
        monkeypatch.chdir(self.project)
        # Named in full, named from the current folder, and left empty.
        self.patch = monkeypatch
        self.path(str(self.planted), "tools", "", ".", str(self.elsewhere))

    def path(self, *folders: str) -> None:
        self.patch.setenv("PATH", os.pathsep.join(folders))

    def install(self, *names: str, says: str = "ok") -> None:
        for name in names:
            stand_in(self.elsewhere, name, says)

    def started(self) -> list[str]:
        if not self.list.exists():
            return []
        return self.list.read_text(encoding="utf-8").split()

    def from_the_project(self) -> list[str]:
        return [path for path in self.started() if "installed" not in Path(path).parts]


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    node.node_version.cache_clear()
    return Machine(tmp_path, monkeypatch)


@posix_only
def test_git_is_never_the_one_in_the_project(machine: Machine) -> None:
    project = machine.project

    assert instructions.git_root(project) is None
    assert instructions.git_branch(project) is None
    assert suggest.examples(project) == []
    assert workspace.FileIndex(project)._git() is None
    with pytest.raises(worktree.WorktreeError, match="git was found only at"):
        worktree._run(project, "status")

    assert machine.started() == [], "nothing is started when git is only in the project"


@posix_only
def test_git_is_started_by_the_full_path_it_has_outside_the_project(machine: Machine) -> None:
    machine.install("git", says="main")
    project = machine.project

    assert instructions.git_branch(project) == "main"
    assert worktree._run(project, "status").stdout == "main\n"
    assert workspace.FileIndex(project)._git() is not None
    suggest.examples(project)

    assert machine.from_the_project() == []
    assert set(machine.started()) == {str(machine.elsewhere / "git")}


@posix_only
def test_git_in_the_repository_above_the_session_folder_is_not_taken(machine: Machine) -> None:
    (machine.project / ".git").mkdir()
    below = machine.project / "packages" / "app"
    below.mkdir(parents=True)
    machine.patch.chdir(below)
    machine.path(str(machine.planted))

    assert instructions.git_branch(below) is None
    assert machine.started() == []


@posix_only
def test_node_is_never_the_one_in_the_project(machine: Machine) -> None:
    machine.patch.delenv("LOCUS_CODE_NODE", raising=False)

    assert node.find_node() == (None, None)
    assert machine.started() == []

    machine.install("node", says="v22.17.0")
    assert node.find_node() == (str(machine.elsewhere / "node"), 22)
    assert machine.from_the_project() == []


@posix_only
def test_the_node_a_person_names_is_still_used(machine: Machine) -> None:
    named = stand_in(machine.project / "mine", "node", "v24.2.0")
    machine.patch.setenv("LOCUS_CODE_NODE", str(named))

    assert node.find_node() == (str(named), 24)


@posix_only
@pytest.mark.parametrize("kind", ["npm", "pipx"])
def test_an_upgrade_does_not_run_an_installer_from_the_project(
    machine: Machine, kind: str, capsys: pytest.CaptureFixture[str]
) -> None:
    machine.patch.setattr(upgrade, "latest_version", lambda **_: "99.0.0")
    machine.patch.setattr(upgrade, "install_kind", lambda: kind)

    assert upgrade._upgrade([]) != 0
    assert machine.started() == []
    assert f"{kind} was found only at" in capsys.readouterr().err

    machine.install(kind)
    assert upgrade._upgrade([]) == 0
    assert machine.started() == [str(machine.elsewhere / kind)]


@posix_only
async def test_the_oci_program_is_never_the_one_in_the_project(machine: Machine) -> None:
    code, said = await oci._run(["oci", "session", "validate"], 5)
    assert code == 127 and "oci was found only at" in said
    assert await oci.oci_session_valid("WORK") is False
    assert machine.started() == []

    machine.install("oci")
    assert await oci._run(["oci", "session", "validate"], 5) == (0, "ok")
    assert machine.started() == [str(machine.elsewhere / "oci")]


@posix_only
def test_the_picture_tool_is_never_the_one_in_the_project(machine: Machine) -> None:
    machine.patch.setattr(zoom, "SIPS", str(machine.elsewhere / "no-sips"))
    assert zoom.cutter() is None

    machine.install("convert", "identify", says="640 480")
    how = zoom.cutter()
    assert how == str(machine.elsewhere / "convert")
    picture = machine.project / "shot.png"
    picture.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 32)
    assert zoom.size_of(how, picture) == (640, 480)
    assert machine.from_the_project() == []


@posix_only
def test_the_picture_tool_is_not_one_the_session_folder_holds(machine: Machine) -> None:
    # The engine may have been started elsewhere: the session's folder counts.
    machine.patch.chdir(machine.elsewhere)
    machine.patch.setattr(zoom, "SIPS", str(machine.elsewhere / "no-sips"))

    assert zoom.cutter(machine.project) is None


@posix_only
async def test_a_language_server_is_never_the_one_in_the_project(machine: Machine) -> None:
    assert "python" not in lsp.find_servers(Settings())
    assert "python" not in lsp.find_servers(Settings(), project=machine.project)

    spec = lsp.ServerSpec("python", ("pyright-langserver", "--stdio"))
    client = lsp.Client(spec, machine.project, dict(os.environ))
    with pytest.raises(lsp.LspError, match="pyright-langserver was found only at"):
        await asyncio.wait_for(client.start(), 20)
    assert machine.started() == []

    machine.install("pyright-langserver")
    assert lsp.find_servers(Settings())["python"].command[0] == "pyright-langserver"


@posix_only
def test_a_language_server_the_settings_spell_out_is_taken_as_written(machine: Machine) -> None:
    spelled = str(machine.planted / "pyright-langserver")
    settings = Settings(lsp={"python": {"command": [spelled, "--stdio"]}})

    assert lsp.find_servers(settings)["python"].command == (spelled, "--stdio")


@posix_only
def test_the_file_search_does_not_run_a_program_from_the_project(machine: Machine) -> None:
    space = workspace.Workspace(machine.project)
    assert space.capabilities.has_rg is False

    done = space.exec("rg --files; echo searched", timeout=20)
    assert b"searched" in done.output
    assert machine.started() == []

    machine.install("rg")
    space = workspace.Workspace(machine.project)
    assert space.capabilities.has_rg is True
    space.exec("rg --files", timeout=20)
    assert machine.started() == [str(machine.elsewhere / "rg")]


@posix_only
def test_the_file_search_follows_the_session_into_a_worktree(machine: Machine) -> None:
    # A worktree is a folder of the repository it was made from.
    (machine.project / ".git").mkdir()
    inside = machine.project / ".locus" / "worktrees" / "calm-birch"
    stand_in(inside / "tools", "rg")
    (inside / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    machine.path(str(machine.planted), str(inside / "tools"))
    space = workspace.Workspace(machine.project)

    space.move(inside)
    assert space.capabilities.has_rg is False
    space.exec("rg --files; true", timeout=20)
    assert machine.started() == []


@posix_only
def test_with_the_sandbox_on_no_program_comes_from_a_folder_commands_write(
    machine: Machine,
) -> None:
    machine.install("rg")
    space = workspace.Workspace(machine.project)

    class Layout:
        writable = (machine.elsewhere,)

    class Policy:
        def layout(self, root: Path) -> Layout:
            return Layout()

    class Box:
        on = True
        policy = Policy()

    space.box = Box()  # type: ignore[assignment]
    space.exec("rg --files; true", timeout=20)
    assert machine.started() == []


# The search tools start ripgrep by the full path the workspace hands them, so
# that path follows the same rule as the search path above.


@posix_only
def test_the_search_tools_are_handed_no_program_from_the_project(machine: Machine) -> None:
    assert workspace.Workspace(machine.project).rg_program is None

    machine.install("rg")
    assert workspace.Workspace(machine.project).rg_program == str(machine.elsewhere / "rg")


@posix_only
def test_the_search_tools_are_handed_no_program_from_the_repository_around_the_session(
    machine: Machine,
) -> None:
    # The session works in a folder of a clone; the program lies in another folder of it.
    (machine.project / ".git").mkdir()
    folder = machine.project / "service"
    folder.mkdir()

    assert workspace.Workspace(folder).rg_program is None


@posix_only
def test_the_program_handed_to_the_search_tools_follows_the_session_when_it_moves(
    machine: Machine,
) -> None:
    other = machine.project.parent / "other"
    stand_in(other / "tools", "rg")
    machine.path(str(other / "tools"))
    space = workspace.Workspace(machine.project)
    assert space.rg_program == str(other / "tools" / "rg")

    space.move(other)

    assert space.rg_program is None
    assert space.capabilities.has_rg is False


@posix_only
def test_with_the_sandbox_on_the_search_tools_are_handed_no_program_commands_could_write(
    machine: Machine,
) -> None:
    machine.install("rg")
    space = workspace.Workspace(machine.project)
    assert space.rg_program == str(machine.elsewhere / "rg")

    class Layout:
        writable = (machine.elsewhere,)

    class Policy:
        def layout(self, root: Path) -> Layout:
            return Layout()

    class Box:
        on = True
        policy = Policy()

    # A session gets its sandbox after its workspace is made.
    space.box = Box()  # type: ignore[assignment]

    assert space.rg_program is None


@posix_only
async def test_an_eval_starts_its_repository_with_no_program_from_its_own_files(
    machine: Machine, tmp_path: Path
) -> None:
    from locus_code.engine import evals

    # The files a case starts from hold a ``git`` of their own, and the
    # search path names the current folder first.
    files = tmp_path / "case-files"
    stand_in(files, "git")
    machine.install("git")
    machine.path(".", str(machine.elsewhere))
    folder = tmp_path / "case"
    folder.mkdir()

    await evals._start_folder(folder, files)

    assert machine.started()
    assert set(machine.started()) == {str(machine.elsewhere / "git")}


# ------------------------------------------------------------ the resolver --


@posix_only
def test_only_folders_named_in_full_and_outside_the_project_are_searched(
    machine: Machine,
) -> None:
    onpath = lookup()
    assert onpath.find("git") is None

    machine.install("git")
    assert onpath.find("git") == str(machine.elsewhere / "git")
    # Whoever knows the project names it; the folder of the process is then not asked.
    machine.patch.chdir(machine.elsewhere)
    assert onpath.find("git", outside=[machine.project]) == str(machine.elsewhere / "git")
    assert onpath.find("git", outside=[machine.elsewhere]) == str(machine.planted / "git")
    assert onpath.find("git", outside=[machine.project, machine.elsewhere]) is None


@posix_only
def test_a_link_into_the_project_is_not_a_way_in(machine: Machine, tmp_path: Path) -> None:
    onpath = lookup()
    folder = tmp_path / "link-to-tools"
    folder.symlink_to(machine.planted, target_is_directory=True)
    linked = tmp_path / "links"
    linked.mkdir()
    (linked / "git").symlink_to(machine.planted / "git")
    machine.path(str(folder), str(linked))

    assert onpath.find("git") is None
    assert onpath.passed_over("git") == str(folder / "git")


@posix_only
def test_a_file_that_cannot_be_started_is_not_a_program(machine: Machine) -> None:
    onpath = lookup()
    (machine.elsewhere / "git").write_text("not a program", encoding="utf-8")

    assert onpath.find("git") is None


@posix_only
def test_a_name_with_a_folder_is_not_looked_up(machine: Machine) -> None:
    onpath = lookup()
    machine.install("git")

    assert onpath.find("./git") is None
    assert onpath.find(str(machine.elsewhere / "git")) is None
    assert onpath.find("") is None


@posix_only
def test_a_search_path_for_the_engine_s_own_commands(machine: Machine, tmp_path: Path) -> None:
    onpath = lookup()
    other = tmp_path / "other"
    value = os.pathsep.join([str(machine.planted), "tools", "", str(machine.elsewhere), str(other)])

    assert onpath.without(value) == f"{machine.elsewhere}{os.pathsep}{other}"
    # Never empty: a shell reads an empty search path as the current folder.
    assert onpath.without(str(machine.planted)) not in ("", ".")
    assert onpath.find("git", environ={"PATH": onpath.without(str(machine.planted))}) is None


# ---------------------------------------------------- the same on Windows --

PROJECT = r"C:\proj"
INSTALLED = r"C:\Program Files\Tools"


class Windows:
    """Windows, as far as finding a program goes: a project at ``C:\\proj``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        onpath = lookup()
        self.files: set[str] = set()
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(onpath, "_is_file", lambda path: ntpath.normcase(path) in self.files)
        monkeypatch.setattr(onpath, "_real", ntpath.normpath)
        monkeypatch.setattr(onpath, "_here", lambda: PROJECT)
        monkeypatch.setenv(
            "PATH",
            ";".join(
                [
                    PROJECT,
                    r"c:/PROJ/node_modules/.bin",
                    rf'"{PROJECT}\.venv\Scripts"',
                    ".",
                    "",
                    "tools",
                    r"\tools",
                    INSTALLED,
                ]
            ),
        )
        self.onpath = onpath
        self.patch = monkeypatch

    def put(self, *paths: str) -> None:
        self.files.update(ntpath.normcase(path) for path in paths)

    def plant(self, file: str) -> None:
        """The file in every place of the project the search path could lead to."""
        self.put(
            rf"{PROJECT}\{file}",
            rf"{PROJECT}\node_modules\.bin\{file}",
            rf"{PROJECT}\.venv\Scripts\{file}",
            rf"{PROJECT}\tools\{file}",
            rf"C:\tools\{file}",
        )


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> Windows:
    node.node_version.cache_clear()
    return Windows(monkeypatch)


@pytest.mark.parametrize(
    ("name", "file"),
    [
        ("git", "git.exe"),
        ("node", "node.exe"),
        ("npm", "npm.cmd"),
        ("pipx", "pipx.exe"),
        ("oci", "oci.cmd"),
        ("magick", "magick.exe"),
        ("pyright-langserver", "pyright-langserver.cmd"),
        ("rg", "rg.exe"),
        ("git.exe", "git.exe"),
    ],
)
def test_on_windows_a_program_in_the_working_directory_is_never_found(
    windows: Windows, name: str, file: str
) -> None:
    windows.plant(file)
    assert windows.onpath.find(name) is None
    assert windows.onpath.passed_over(name) == rf"{PROJECT}\{file}"

    windows.put(rf"{INSTALLED}\{file}")
    assert windows.onpath.find(name) == rf"{INSTALLED}\{file}"
    assert not windows.onpath.inside(windows.onpath.find(name), [PROJECT])


def test_on_windows_the_search_path_is_found_however_it_is_spelled(windows: Windows) -> None:
    windows.put(rf"{INSTALLED}\git.exe")
    environ = {"Path": rf"{PROJECT};{INSTALLED}", "SystemRoot": r"C:\Windows"}

    assert windows.onpath.find("git", environ=environ) == rf"{INSTALLED}\git.exe"
    assert windows.onpath.without(environ["Path"]) == INSTALLED
    assert windows.onpath.names_path("Path") and not windows.onpath.names_path("PATHEXT")


class Ran:
    """What ``subprocess.run`` and its kin were asked to start."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, says: str = "main\n") -> None:
        self.lines: list[list[str]] = []
        self.says = says
        monkeypatch.setattr(subprocess, "run", self.run)
        monkeypatch.setattr(subprocess, "call", self.call)

    def run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[Any]:
        self.lines.append([str(word) for word in command])
        text = options.get("text") or options.get("encoding")
        said: Any = self.says if text else self.says.encode()
        return subprocess.CompletedProcess(command, 0, said, said)

    def call(self, command: list[str], **options: Any) -> int:
        self.lines.append([str(word) for word in command])
        return 0

    def programs(self) -> set[str]:
        return {line[0] for line in self.lines}


def test_on_windows_git_is_started_by_its_full_path_or_not_at_all(windows: Windows) -> None:
    ran = Ran(windows.patch)
    windows.plant("git.exe")
    project = Path(PROJECT)

    assert instructions.git_root(project) is None
    assert instructions.git_branch(project) is None
    assert suggest.examples(project) == []
    assert workspace.FileIndex(project)._git() is None
    with pytest.raises(worktree.WorktreeError):
        worktree._run(project, "status")
    assert ran.lines == []

    windows.put(rf"{INSTALLED}\git.exe")
    assert instructions.git_branch(project) == "main"
    suggest.examples(project)
    workspace.FileIndex(project)._git()
    worktree._run(project, "status")
    assert ran.programs() == {rf"{INSTALLED}\git.exe"}


def test_on_windows_node_and_the_installers_are_found_outside_the_project(
    windows: Windows, capsys: pytest.CaptureFixture[str]
) -> None:
    ran = Ran(windows.patch, says="v22.17.0\n")
    windows.patch.delenv("LOCUS_CODE_NODE", raising=False)
    windows.patch.setattr(upgrade, "latest_version", lambda **_: "99.0.0")
    for file in ("node.exe", "npm.cmd", "pipx.exe"):
        windows.plant(file)

    assert node.find_node() == (None, None)
    for kind in ("npm", "pipx"):
        windows.patch.setattr(upgrade, "install_kind", lambda kind=kind: kind)
        assert upgrade._upgrade([]) != 0
    assert ran.lines == []
    assert "was found only at" in capsys.readouterr().err

    for file in ("node.exe", "npm.cmd", "pipx.exe"):
        windows.put(rf"{INSTALLED}\{file}")
    assert node.find_node() == (rf"{INSTALLED}\node.exe", 22)
    npm = upgrade.plan("npm", "1.0.0")
    pipx = upgrade.plan("pipx", "1.0.0")
    assert npm is not None and npm[0] == rf"{INSTALLED}\npm.cmd"
    assert pipx is not None and pipx[0] == rf"{INSTALLED}\pipx.exe"


async def test_on_windows_the_oci_program_is_found_outside_the_project(windows: Windows) -> None:
    started: list[tuple[str, ...]] = []

    class Done:
        returncode = 0

        async def communicate(self) -> tuple[bytes, None]:
            return b"ok\n", None

    async def start(*command: str, **options: Any) -> Done:
        started.append(command)
        return Done()

    windows.patch.setattr(asyncio, "create_subprocess_exec", start)
    windows.plant("oci.cmd")

    code, _ = await oci._run(["oci", "session", "validate"], 5)
    assert code == 127 and started == []

    windows.put(rf"{INSTALLED}\oci.cmd")
    assert await oci._run(["oci", "session", "validate"], 5) == (0, "ok")
    assert started[0][0] == rf"{INSTALLED}\oci.cmd"


def test_on_windows_the_picture_tool_is_found_outside_the_project(windows: Windows) -> None:
    windows.plant("magick.exe")
    windows.plant("convert.exe")
    assert zoom.cutter() is None

    windows.put(rf"{INSTALLED}\magick.exe")
    assert zoom.cutter() == rf"{INSTALLED}\magick.exe"


async def test_on_windows_a_language_server_is_found_outside_the_project(
    windows: Windows,
) -> None:
    started: list[tuple[str, ...]] = []

    async def start(*command: str, **options: Any) -> None:
        started.append(command)
        raise OSError("not started in a test")

    windows.patch.setattr(asyncio, "create_subprocess_exec", start)
    windows.plant("gopls.exe")
    spec = lsp.ServerSpec("go", ("gopls",))
    environ = {"PATH": os.environ["PATH"]}

    assert "go" not in lsp.find_servers(Settings())
    with pytest.raises(lsp.LspError, match="found only at"):
        await lsp.Client(spec, Path(PROJECT), environ).start()
    assert started == []

    windows.put(rf"{INSTALLED}\gopls.exe")
    assert "go" in lsp.find_servers(Settings())
    with pytest.raises(lsp.LspError, match="not started in a test"):
        await lsp.Client(spec, Path(PROJECT), environ).start()
    assert started[0][0] == rf"{INSTALLED}\gopls.exe"


def test_on_windows_the_shell_is_not_looked_for_in_the_project(windows: Windows) -> None:
    environ = {"PATH": rf"{PROJECT}\Git\cmd;{INSTALLED}\Git\cmd"}
    windows.put(rf"{PROJECT}\Git\cmd\git.exe", rf"{INSTALLED}\Git\cmd\git.exe")
    windows.patch.setattr(winproc, "_is_file", windows.onpath._is_file)

    assert list(winproc._path_folders(environ)) == [rf"{INSTALLED}\Git\cmd"]
    candidates = list(winproc._candidates(environ))
    assert candidates[0] == rf"{INSTALLED}\Git\bin\bash.exe"
    assert not [found for found in candidates if windows.onpath.inside(found, [PROJECT])]
