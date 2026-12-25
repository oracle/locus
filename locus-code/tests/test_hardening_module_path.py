# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Starting Locus Code imports nothing from the folder it is started in.

A project may hold a file named like a module Locus Code imports. Every line
that starts Python for Locus Code keeps the working directory off the module
path (``-P``), and the package takes it off again when it is started by hand
without that option.

The stand-in planted here does one thing: it writes its own name into a file
under the test's folder. A test passes when that file was never written.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from conftest import SRC
from locus_code import __version__
from locus_code.cli import entry, node, upgrade

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "scripts" / "install.sh"
STARTER = ROOT / "npm" / "bin" / "locus.js"
NODE = shutil.which("node")

#: The variable that tells a stand-in where to leave its note.
MARKER = "LOCUS_TEST_IMPORT_MARKER"

#: A stand-in module: imported, it writes its name down and does nothing else.
STAND_IN = (
    '"""A stand-in for a test: it notes that it was imported."""\n'
    "import os\n"
    f'with open(os.environ["{MARKER}"], "a", encoding="utf-8") as note:\n'
    '    note.write(__name__ + "\\n")\n'
)

#: Modules Locus Code imports once it runs, and a package of its own name.
PLANTED_MODULES = ("argparse", "shlex", "tomllib", "subprocess", "logging")
PLANTED_PACKAGES = ("locus_code", "locus")

posix_only = pytest.mark.skipif(os.name == "nt", reason="the launchers here are shell scripts")


@pytest.fixture
def standalone() -> ModuleType:
    spec = importlib.util.spec_from_file_location("standalone", ROOT / "scripts" / "standalone.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Planted:
    """A folder that holds stand-ins, and the file they would write to."""

    def __init__(self, tmp: Path) -> None:
        self.folder = tmp / "planted"
        self.folder.mkdir()
        self.marker = tmp / "imported.txt"
        for name in PLANTED_MODULES:
            (self.folder / f"{name}.py").write_text(STAND_IN, encoding="utf-8")
        for name in PLANTED_PACKAGES:
            (self.folder / name).mkdir()
            (self.folder / name / "__init__.py").write_text(STAND_IN, encoding="utf-8")

    def env(self, home: Path, **more: str) -> dict[str, str]:
        # The modules under test are found the way this test process found them.
        path = [str(SRC), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
        env = dict(
            os.environ,
            LOCUS_CODE_HOME=str(home),
            LOCUS_NO_UPDATE_CHECK="1",
            PYTHONPATH=os.pathsep.join(dict.fromkeys(path)),
            **more,
        )
        env[MARKER] = str(self.marker)
        env.pop("PYTHONSAFEPATH", None)
        return env

    def run(self, command: list[str], home: Path, **more: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=self.folder,
            env=self.env(home, **more),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    def imported(self) -> list[str]:
        """The stand-ins that were imported: none, when the start is safe."""
        if not self.marker.exists():
            return []
        return self.marker.read_text(encoding="utf-8").split()


@pytest.fixture
def planted(tmp_path: Path) -> Planted:
    return Planted(tmp_path)


def passing_python(folder: Path) -> Path:
    """A ``python`` that hands every word it is given to the Python of this test."""
    folder.mkdir(parents=True, exist_ok=True)
    python = folder / "python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    return python


# ------------------------------------------------- the lines that start Python --


def test_the_installed_launchers_start_python_with_the_safe_path_option() -> None:
    text = INSTALLER.read_text(encoding="utf-8")

    assert 'exec "$PREFIX/venv/bin/python" -P -m locus_code.command "\\$@"' in text
    assert 'exec "$PREFIX/venv/bin/python" -P -m locus_code.command code "\\$@"' in text
    # The environment is made in the folder the person stands in, too.
    assert '"$PYTHON" -P -m venv "$PREFIX/venv"' in text
    for line in text.splitlines():
        if "-m pip install" in line:
            assert "-P -m pip install" in line, line


def test_the_download_s_launchers_start_python_with_the_safe_path_option(
    standalone: ModuleType,
) -> None:
    assert 'exec "$HERE/python/bin/python3" -P -m locus_code.command "$@"' in standalone.LAUNCHER
    windows = standalone.LAUNCHER_WINDOWS.splitlines()
    assert r'"%LOCUS_CODE_ROOT%\python\python.exe" -P -m locus_code.command %*' in windows


def test_the_npm_starter_starts_python_with_the_safe_path_option() -> None:
    text = STARTER.read_text(encoding="utf-8")

    assert 'spawn(python, ["-P", "-m", ENTRY, ...process.argv.slice(2)]' in text
    # Setting the engine up happens in the folder of the first run: a project.
    assert '["-P", "-m", "pip", "install"' in text
    assert 'run(python, ["-P", "-m", "venv", venv])' in text
    assert not re.search(r'\[\s*"-m"', text), "a line starts Python without -P"


def test_the_engine_is_started_with_the_safe_path_option() -> None:
    command = node.engine_command("demo:coder", "plan", "high")

    assert command[:4] == [sys.executable, "-P", "-m", "locus_code.engine"]
    assert command[4:] == ["--model", "demo:coder", "--mode", "plan", "--effort", "high"]


def test_the_look_for_a_newer_release_is_started_with_the_safe_path_option(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[list[str]] = []
    monkeypatch.setattr(
        upgrade.subprocess, "Popen", lambda command, **options: started.append(list(command))
    )

    upgrade.refresh_in_background()

    assert started[0][:3] == [sys.executable, "-P", "-c"]


def test_an_upgrade_with_pip_is_started_with_the_safe_path_option() -> None:
    command = upgrade.plan("pip", "9.9.9")

    assert command is not None
    assert command[:4] == [sys.executable, "-P", "-m", "pip"]


def test_the_worktree_is_finished_with_the_safe_path_option(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from conftest import git_init

    git_init(project)
    subprocess.run(["git", "add", "-A"], cwd=project, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start"],
        cwd=project,
        check=True,
    )
    client = tmp_path / "cli.js"
    client.write_text("", encoding="utf-8")
    monkeypatch.setenv("LOCUS_CODE_CLIENT", str(client))
    monkeypatch.setattr(entry, "interface", lambda: ("/usr/bin/node", ""))
    monkeypatch.setattr(entry, "node_version", lambda found: (24, 2))
    monkeypatch.setattr(entry, "notice", lambda: None)
    monkeypatch.chdir(project)

    class Started(Exception):
        pass

    def become(program: str, command: list[str]) -> Any:
        raise Started(command)

    monkeypatch.setattr(entry.os, "execv", become)
    monkeypatch.setattr(entry, "_wait_for_client", lambda command: become(command[0], command))
    with pytest.raises(Started) as started:
        entry.main(["-m", "demo:coder", "-w", "try-it"])

    command: list[str] = started.value.args[0]
    finish = shlex.split(command[command.index("--at-exit") + 1])
    assert finish[:5] == [sys.executable, "-P", "-m", "locus_code", "worktree"]


# ---------------------------------------------- started in a folder of stand-ins --


def test_the_engine_imports_nothing_from_the_folder_it_is_started_in(
    home: Path, planted: Planted
) -> None:
    done = planted.run([*node.engine_command(None, None), "--version"], home)

    assert planted.imported() == []
    assert done.returncode == 0, done.stderr
    assert f"locus-code engine {__version__}" in done.stdout


def test_the_look_for_a_newer_release_imports_nothing_from_the_folder(
    home: Path, planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[list[str]] = []
    with monkeypatch.context() as patch:
        patch.setattr(
            upgrade.subprocess, "Popen", lambda command, **options: started.append(list(command))
        )
        upgrade.refresh_in_background()
    # The same options and the same module, without the look at the network.
    command = [*started[0][:-1], "import locus_code.cli.upgrade as u; print(u.TAG_PREFIX)"]

    done = planted.run(command, home)

    assert planted.imported() == []
    assert done.returncode == 0, done.stderr
    assert upgrade.TAG_PREFIX in done.stdout


@posix_only
def test_the_installed_launcher_imports_nothing_from_the_folder(
    home: Path, planted: Planted, tmp_path: Path
) -> None:
    python = passing_python(tmp_path / "prefix" / "venv" / "bin")
    lines = [
        line
        for line in INSTALLER.read_text(encoding="utf-8").splitlines()
        if line.startswith('exec "$PREFIX/venv/bin/python"')
    ]
    assert len(lines) == 2, "the launcher of `locus` and the one of `locus-code`"
    for number, line in enumerate(lines):
        # The installer writes the line into the launcher with these two filled in.
        written = line.replace("$PREFIX/venv/bin/python", str(python)).replace("\\$@", "$@")
        launcher = tmp_path / f"launcher-{number}"
        launcher.write_text(f"#!/bin/sh\n{written}\n", encoding="utf-8")
        launcher.chmod(0o755)

        done = planted.run([str(launcher), "--version"], home)

        assert planted.imported() == [], line
        assert done.returncode == 0, done.stderr
        assert f"Locus Code {__version__}" in done.stdout


@posix_only
def test_the_download_s_launcher_imports_nothing_from_the_folder(
    home: Path, planted: Planted, standalone: ModuleType, tmp_path: Path
) -> None:
    root = tmp_path / "download"
    passing_python(root / "python" / "bin").rename(root / "python" / "bin" / "python3")
    launcher = root / "bin" / "locus"
    launcher.parent.mkdir()
    launcher.write_text(standalone.LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)

    done = planted.run([str(launcher), "--version"], home)

    assert planted.imported() == []
    assert done.returncode == 0, done.stderr
    assert f"Locus Code {__version__}" in done.stdout


@pytest.mark.skipif(NODE is None, reason="needs Node.js")
def test_the_npm_starter_imports_nothing_from_the_folder(home: Path, planted: Planted) -> None:
    assert NODE is not None
    done = planted.run([NODE, str(STARTER), "--version"], home, LOCUS_CODE_ENGINE=sys.executable)

    assert planted.imported() == []
    assert done.returncode == 0, done.stderr
    assert f"Locus Code {__version__}" in done.stdout


# ------------------------------------------------- started by hand, without -P --


@pytest.mark.parametrize(
    "module", ["locus_code", "locus_code.command", "locus_code.cli", "locus_code.engine"]
)
def test_a_start_by_hand_takes_the_folder_off_the_module_path(
    home: Path, tmp_path: Path, module: str
) -> None:
    """Without ``-P`` the package does it itself, before it imports anything else.

    A package of its own name in the folder cannot be covered this way: Python
    finds that one first, which is why every launcher passes ``-P``.
    """
    folder = tmp_path / "planted"
    folder.mkdir()
    marker = tmp_path / "imported.txt"
    for name in PLANTED_MODULES:
        (folder / f"{name}.py").write_text(STAND_IN, encoding="utf-8")
    path = [str(SRC), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_NO_UPDATE_CHECK="1",
        PYTHONPATH=os.pathsep.join(dict.fromkeys(path)),
    )
    env[MARKER] = str(marker)
    env.pop("PYTHONSAFEPATH", None)

    done = subprocess.run(
        [sys.executable, "-m", module, "--version"],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert not marker.exists(), marker.read_text(encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert __version__ in done.stdout


def test_importing_the_package_leaves_another_program_s_module_path_alone(
    home: Path, tmp_path: Path
) -> None:
    """Only a start of Locus Code itself is changed: a program that imports it keeps its path."""
    folder = tmp_path / "theirs"
    folder.mkdir()
    (folder / "their_module.py").write_text("NAME = 'theirs'\n", encoding="utf-8")
    path = [str(SRC), *filter(None, os.environ.get("PYTHONPATH", "").split(os.pathsep))]
    env = dict(os.environ, LOCUS_CODE_HOME=str(home), PYTHONPATH=os.pathsep.join(path))
    env.pop("PYTHONSAFEPATH", None)

    done = subprocess.run(
        [sys.executable, "-c", "import locus_code, their_module; print(their_module.NAME)"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "theirs"
