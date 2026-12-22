# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""What an installer says when the command's folder is not on the PATH.

Each shell reads a startup file of its own. The line the installer prints has
to be one the person's shell reads: zsh, the default on macOS, never reads
``~/.profile``, so advice that names it leaves ``locus`` not found.
"""

from __future__ import annotations

import importlib.util
import platform
import re
import subprocess
import sys
from pathlib import Path

import pytest

# The installers tried here are shell scripts for macOS and Linux; Windows has
# install.ps1, which puts the folder on the PATH itself.
pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the shell installers are for macOS and Linux"
)

MACOS = platform.system() == "Darwin"
ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "scripts" / "standalone-install.sh"
PLAIN = ROOT / "scripts" / "install.sh"
BARE_PATH = "/usr/bin:/bin"
ADVICE = re.compile(r"^path_advice\(\) \{\n.*?^\}\n", re.MULTILINE | re.DOTALL)


def _launcher() -> str:
    spec = importlib.util.spec_from_file_location("standalone", ROOT / "scripts" / "standalone.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return str(module.LAUNCHER)


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _here() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}[platform.system()]
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    return f"{system}-{machine[platform.machine().lower()]}"


@pytest.fixture
def download(tmp_path: Path) -> Path:
    """An unpacked download, with made-up programs in the place of Python and Node.js."""
    root = tmp_path / "download" / "locus-code-0.1.0-test"
    _program(root / "bin" / "locus", _launcher())
    _program(root / "python" / "bin" / "python3", "#!/bin/sh\necho started\n")
    _program(root / "node" / "bin" / "node", "#!/bin/sh\necho v24.0.0\n")
    (root / "licenses").mkdir()
    (root / "licenses" / "LICENSE.txt").write_text("license\n", encoding="utf-8")
    (root / "PLATFORM").write_text(f"{_here()}\n", encoding="utf-8")
    (root / "install.sh").write_bytes(STANDALONE.read_bytes())
    return root


def _install(download: Path, tmp: Path, **more: str) -> str:
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    done = subprocess.run(
        ["/bin/sh", str(download / "install.sh")],
        env={
            "HOME": str(home),
            "PATH": BARE_PATH,
            "LOCUS_CODE_PREFIX": str(tmp / "app"),
            "LOCUS_CODE_BIN": str(home / ".local" / "bin"),
            **more,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def _advice(said: str) -> str:
    """The line under "is not on your PATH", without its indent."""
    lines = said.splitlines()
    at = next(i for i, line in enumerate(lines) if "is not on your PATH" in line)
    assert lines[at].endswith("Add it, then open a new terminal:")
    return lines[at + 1].strip()


@pytest.mark.parametrize(
    ("shell", "startup"),
    [
        ("/bin/zsh", "~/.zshrc"),
        ("/opt/homebrew/bin/zsh", "~/.zshrc"),
        ("/bin/dash", "~/.profile"),
        ("/bin/sh", "~/.profile"),
    ],
)
def test_the_line_names_the_file_the_shell_reads(
    download: Path, tmp_path: Path, shell: str, startup: str
) -> None:
    said = _install(download, tmp_path, SHELL=shell)

    folder = tmp_path / "home" / ".local" / "bin"
    assert _advice(said) == f"echo 'export PATH=\"{folder}:$PATH\"' >> {startup}"


def test_bash_gets_the_file_its_terminal_reads(download: Path, tmp_path: Path) -> None:
    """A terminal on Linux starts bash with ~/.bashrc; on macOS it is a login shell."""
    said = _install(download, tmp_path, SHELL="/bin/bash")

    expected = "~/.profile" if MACOS else "~/.bashrc"
    assert _advice(said).endswith(f">> {expected}")


@pytest.mark.skipif(not MACOS, reason="the login-shell files of macOS")
def test_bash_on_macos_keeps_to_a_bash_profile_that_exists(download: Path, tmp_path: Path) -> None:
    """bash reads ~/.bash_profile when there is one, and then never ~/.profile."""
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / ".bash_profile").write_text("", encoding="utf-8")

    said = _install(download, tmp_path, SHELL="/bin/bash")

    assert _advice(said).endswith(">> ~/.bash_profile")


def test_fish_gets_its_own_command(download: Path, tmp_path: Path) -> None:
    said = _install(download, tmp_path, SHELL="/usr/local/bin/fish")

    folder = tmp_path / "home" / ".local" / "bin"
    assert _advice(said) == f'fish_add_path "{folder}"'


def test_the_line_puts_the_command_on_the_path(download: Path, tmp_path: Path) -> None:
    """Run as printed, the line makes a new shell that reads the file find ``locus``."""
    said = _install(download, tmp_path, SHELL="/bin/zsh")
    home = tmp_path / "home"
    env = {"HOME": str(home), "PATH": BARE_PATH}

    subprocess.run(["/bin/sh", "-c", _advice(said)], env=env, check=True, timeout=30)
    found = subprocess.run(
        ["/bin/sh", "-c", ". ~/.zshrc && command -v locus"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    assert found.stdout.strip() == str(home / ".local" / "bin" / "locus")


def test_nothing_is_said_when_the_folder_is_on_the_path(download: Path, tmp_path: Path) -> None:
    folder = tmp_path / "home" / ".local" / "bin"

    said = _install(download, tmp_path, PATH=f"{folder}:{BARE_PATH}", SHELL="/bin/zsh")

    assert "is not on your PATH" not in said
    assert ".zshrc" not in said


def test_the_two_installers_give_the_same_advice() -> None:
    """The plain installer and the one in the download say it in the same words."""
    standalone = ADVICE.search(STANDALONE.read_text(encoding="utf-8"))
    plain = ADVICE.search(PLAIN.read_text(encoding="utf-8"))

    assert standalone is not None
    assert plain is not None
    assert standalone.group(0) == plain.group(0)
    assert "is not on your PATH. Add it, then open a new terminal:" in PLAIN.read_text(
        encoding="utf-8"
    )
