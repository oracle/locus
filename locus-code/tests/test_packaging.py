# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What Locus Code is installed from: the wheel, the npm package and the installer.

The npm starter and the installer are run for real, against a made-up ``uv``
and a made-up Python, so that no test downloads anything. The real artifacts
are built and tried by ``scripts/release.py --check``.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
STARTER = ROOT / "npm" / "bin" / "locus.js"
INSTALLER = ROOT / "scripts" / "install.sh"
NODE = shutil.which("node")

# A Python that says what it was started with. A version question (-c) is yes.
FAKE_PYTHON = """#!/bin/sh
if [ "$1" = "-c" ]; then exit 0; fi
printf 'args=%s\\n' "$*"
printf 'node=%s\\n' "${LOCUS_CODE_NODE:-}"
exit "${FAKE_STATUS:-0}"
"""

# A uv that writes down what it was asked, and makes the environment's Python.
FAKE_UV = """#!/bin/sh
echo "uv $*" >> "$FAKE_LOG"
case "$1" in
  venv)
    for last; do :; done
    mkdir -p "$last/bin"
    cp "$FAKE_PYTHON" "$last/bin/python"
    chmod 755 "$last/bin/python"
    ;;
  pip)
    if [ -n "${FAKE_UV_FAILS:-}" ]; then echo "no network" >&2; exit 1; fi
    # A machine for which the newest version of a dependency ships no built package.
    case " $* " in
      *" --only-binary "*)
        if [ -n "${FAKE_UV_NOTHING_BUILT:-}" ]; then echo "no built package" >&2; exit 1; fi ;;
    esac
    ;;
esac
exit 0
"""

FAKE_NODE = """#!/bin/sh
echo "${FAKE_NODE_MAJOR:-24}"
"""


def script(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def release() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Machine:
    """A home folder with a made-up uv and Python, and nothing of the person's."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp / "machine"
        self.home = self.tmp / "home"
        self.home.mkdir(parents=True)
        self.tools = self.tmp / "tools"
        self.log = self.tmp / "uv.log"
        self.python = script(self.tmp / "fake-python", FAKE_PYTHON)
        script(self.tools / "uv", FAKE_UV)
        self.path = f"{self.tools}:/usr/bin:/bin"

    def env(self, **more: str) -> dict[str, str]:
        return {
            "HOME": str(self.home),
            "PATH": self.path,
            "FAKE_LOG": str(self.log),
            "FAKE_PYTHON": str(self.python),
            **more,
        }

    def asked(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    if os.name == "nt":
        pytest.skip("the made-up uv and Python are shell scripts, for macOS and Linux")
    return Machine(tmp_path)


# ---------------------------------------------------------------- versions --


def test_every_part_names_the_same_version(release: ModuleType) -> None:
    said = release.versions()

    assert set(said) == {
        "install.sh",
        "install.ps1",
        "src/locus_code/__init__.py",
        "pyproject.toml",
        "client/package.json",
        "npm/package.json",
    }
    assert len(set(said.values())) == 1, said
    assert release.version() == next(iter(said.values()))


def test_parts_that_disagree_on_the_version_stop_the_build(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        release, "versions", lambda: {"pyproject.toml": "0.1.0", "npm/package.json": "0.2.0"}
    )

    with pytest.raises(release.Stop, match="do not agree"):
        release.version()


def test_the_version_is_printed_alone_for_a_release_to_compare_with_its_tag(
    release: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert release.main(["--version"]) == 0
    assert capsys.readouterr().out == f"{release.version()}\n", "the number and nothing else"

    # Parts that disagree are said, and the release's first job stops on the exit status.
    monkeypatch.setattr(
        release, "versions", lambda: {"pyproject.toml": "0.1.0", "npm/package.json": "0.2.0"}
    )
    assert release.main(["--version"]) == 1
    said = capsys.readouterr()
    assert said.out == "" and "do not agree" in said.err


def test_the_npm_package_installs_locus_and_is_not_published_by_accident() -> None:
    package = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))

    assert package["bin"] == {"locus": "bin/locus.js", "locus-code": "bin/locus-code.js"}
    assert package["private"] is True
    assert package["engines"]["node"] == ">=22"
    assert "engine/*.whl" in package["files"]
    assert "os" not in package, "it installs on Windows too"
    assert os.access(STARTER, os.X_OK)


def wheel(path: Path, names: list[str], scripts: str) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "")
        archive.writestr("locus_code-0.1.0.dist-info/entry_points.txt", scripts)
    return path


def test_the_wheel_is_the_whole_product_or_the_build_stops(
    release: ModuleType, tmp_path: Path
) -> None:
    both = "[console_scripts]\n" + "".join(
        f"{name} = {target}\n" for name, target in release.SCRIPTS.items()
    )
    whole = list(release.IN_THE_WHEEL)

    release.check_wheel(wheel(tmp_path / "whole.whl", whole, both))

    no_client = [name for name in whole if "_client/cli.js" not in name]
    with pytest.raises(release.Stop, match="lacks"):
        release.check_wheel(wheel(tmp_path / "no-client.whl", no_client, both))
    with pytest.raises(release.Stop, match="the command locus"):
        release.check_wheel(
            wheel(tmp_path / "one.whl", whole, "[console_scripts]\nlocus-code = x:y\n")
        )
    with pytest.raises(release.Stop, match="should not"):
        release.check_wheel(wheel(tmp_path / "tests.whl", [*whole, "tests/test_cli.py"], both))


# ------------------------------------------------------------- npm starter --

needs_node = pytest.mark.skipif(NODE is None, reason="the npm starter is a Node.js program")


def package(tmp: Path, version: str = "0.1.0", wheel_bytes: bytes | None = b"wheel") -> Path:
    """The npm package as it is installed: the starter, its manifest, the wheel."""
    root = tmp / f"package-{version}"
    (root / "bin").mkdir(parents=True)
    shutil.copy2(STARTER, root / "bin" / "locus.js")
    shutil.copy2(STARTER.with_name("locus-code.js"), root / "bin" / "locus-code.js")
    manifest = json.loads((ROOT / "npm" / "package.json").read_text(encoding="utf-8"))
    manifest["version"] = version
    (root / "package.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "engine").mkdir()
    if wheel_bytes is not None:
        (root / "engine" / f"locus_code-{version}-py3-none-any.whl").write_bytes(wheel_bytes)
    return root


def start(
    root: Path, machine: Machine, *args: str, starter: str = "locus.js", **more: str
) -> subprocess.CompletedProcess:
    assert NODE is not None
    return subprocess.run(
        [NODE, str(root / "bin" / starter), *args],
        env=machine.env(**more),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@needs_node
def test_the_first_run_sets_the_engine_up_and_the_second_does_not(
    machine: Machine, tmp_path: Path
) -> None:
    root = package(tmp_path)

    first = start(root, machine, "--version")

    assert first.returncode == 0, first.stderr
    assert "Setting up Locus Code" in first.stderr
    engine = machine.home / ".locus" / "engine" / "0.1.0"
    assert json.loads((engine / "installed.json").read_text())["version"] == "0.1.0"
    assert not (machine.home / ".locus" / "engine" / "0.1.0.lock").exists()
    asked = machine.asked()
    assert [line.split()[1] for line in asked] == ["venv", "pip"]
    assert asked[1].endswith("locus_code-0.1.0-py3-none-any.whl")

    second = start(root, machine, "--version")

    assert second.returncode == 0
    assert "Setting up" not in second.stderr
    assert machine.asked() == asked


@needs_node
def test_the_arguments_and_the_exit_status_pass_through(machine: Machine, tmp_path: Path) -> None:
    root = package(tmp_path)

    done = start(root, machine, "-p", "two words", "--model", "demo:coder", FAKE_STATUS="7")

    assert done.returncode == 7
    assert "args=-P -m locus_code.command -p two words --model demo:coder" in done.stdout
    # The interface runs on the Node.js that ran the starter, whatever PATH holds.
    assert f"node={NODE}" in done.stdout or "node=/" in done.stdout


@needs_node
def test_the_npm_package_has_locus_code_under_its_own_name(
    machine: Machine, tmp_path: Path
) -> None:
    root = package(tmp_path)

    # The name the Locus SDK's `locus` starts Locus Code through: `locus code ...`.
    done = start(root, machine, "-p", "two words", starter="locus-code.js", FAKE_STATUS="7")

    assert done.returncode == 7
    assert "args=-P -m locus_code.command code -p two words" in done.stdout


@needs_node
def test_a_new_version_sets_its_engine_up_and_removes_the_old_one(
    machine: Machine, tmp_path: Path
) -> None:
    assert start(package(tmp_path), machine).returncode == 0
    engines = machine.home / ".locus" / "engine"
    assert (engines / "0.1.0").is_dir()

    newer = start(package(tmp_path, "0.2.0"), machine)

    assert newer.returncode == 0
    assert "Setting up Locus Code" in newer.stderr
    assert sorted(path.name for path in engines.iterdir()) == ["0.2.0"]


@needs_node
def test_another_wheel_of_the_same_version_is_set_up_again(
    machine: Machine, tmp_path: Path
) -> None:
    root = package(tmp_path)
    assert start(root, machine).returncode == 0
    (root / "engine" / "locus_code-0.1.0-py3-none-any.whl").write_bytes(b"rebuilt")

    again = start(root, machine)

    assert "Setting up Locus Code" in again.stderr
    assert len(machine.asked()) == 4


@needs_node
def test_an_engine_of_ones_own_is_used_as_it_is(machine: Machine, tmp_path: Path) -> None:
    root = package(tmp_path, wheel_bytes=None)

    done = start(root, machine, "doctor", LOCUS_CODE_ENGINE=str(machine.python))

    assert done.returncode == 0
    assert "args=-P -m locus_code.command doctor" in done.stdout
    assert machine.asked() == []
    assert not (machine.home / ".locus").exists()


@needs_node
def test_without_python_it_says_what_to_install(machine: Machine, tmp_path: Path) -> None:
    root = package(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()

    done = start(root, machine, PATH=str(empty))

    assert done.returncode == 2
    assert "needs Python 3.11 or newer" in done.stderr
    assert "python.org" in done.stderr
    assert not (machine.home / ".locus" / "engine" / "0.1.0").exists()
    assert not (machine.home / ".locus" / "engine" / "0.1.0.lock").exists()


@needs_node
def test_a_set_up_that_fails_leaves_nothing_behind_and_can_be_retried(
    machine: Machine, tmp_path: Path
) -> None:
    root = package(tmp_path)

    failed = start(root, machine, FAKE_UV_FAILS="1")

    assert failed.returncode == 1
    assert "could not be set up" in failed.stderr
    assert "args=" not in failed.stdout
    assert list((machine.home / ".locus" / "engine").iterdir()) == []

    retried = start(root, machine)

    assert retried.returncode == 0
    assert "args=-P -m locus_code.command" in retried.stdout


@needs_node
def test_a_package_without_its_wheel_says_the_install_is_incomplete(
    machine: Machine, tmp_path: Path
) -> None:
    done = start(package(tmp_path, wheel_bytes=None), machine)

    assert done.returncode == 2
    assert "this install is incomplete" in done.stderr


@needs_node
def test_the_engine_is_set_up_from_built_packages_first(machine: Machine, tmp_path: Path) -> None:
    """Nothing is compiled on the machine when a version that ships built will do."""
    first = start(package(tmp_path), machine, "--version")

    assert first.returncode == 0, first.stderr
    assert "--only-binary :all:" in machine.asked()[1]


@needs_node
def test_the_engine_is_set_up_the_plain_way_when_nothing_ships_built(
    machine: Machine, tmp_path: Path
) -> None:
    done = start(package(tmp_path), machine, "--version", FAKE_UV_NOTHING_BUILT="1")

    assert done.returncode == 0, done.stderr
    asked = machine.asked()
    assert [line.split()[1] for line in asked] == ["venv", "pip", "pip"]
    assert "--only-binary" in asked[1]
    assert "--only-binary" not in asked[2]
    assert "no built package" not in done.stderr


# --------------------------------------------------------------- installer --


def install(machine: Machine, *args: str, **more: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["/bin/sh", str(INSTALLER), *args],
        env=machine.env(
            LOCUS_CODE_PREFIX=str(machine.tmp / "app"),
            LOCUS_CODE_BIN=str(machine.tmp / "bin"),
            **more,
        ),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture
def a_wheel(tmp_path: Path) -> Path:
    path = tmp_path / "download" / "locus_code-0.1.0-py3-none-any.whl"
    path.parent.mkdir()
    path.write_bytes(b"wheel")
    return path


def test_the_installer_writes_a_locus_that_runs_the_module(machine: Machine, a_wheel: Path) -> None:
    script(machine.tools / "node", FAKE_NODE)

    done = install(machine, "--wheel", str(a_wheel))

    assert done.returncode == 0, done.stderr
    command = machine.tmp / "bin" / "locus"
    assert os.access(command, os.X_OK)
    assert [line.split()[1] for line in machine.asked()] == ["venv", "pip"]
    assert machine.asked()[1].endswith(a_wheel.name)
    # It runs the module: the Locus SDK puts a script called locus in the environment too.
    assert "-m locus_code.command" in command.read_text(encoding="utf-8")
    assert "args=-P -m locus_code.command --version" in done.stdout
    assert "Node.js" not in done.stdout
    assert "is not on your PATH" in done.stdout

    ran = subprocess.run(
        [str(command), "-p", "hello there"],
        env=machine.env(FAKE_STATUS="3"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 3
    assert "args=-P -m locus_code.command -p hello there" in ran.stdout

    # The same program under the name that is only its own: `locus code ...`.
    also = machine.tmp / "bin" / "locus-code"
    assert os.access(also, os.X_OK)
    ran = subprocess.run(
        [str(also), "-p", "hello there"],
        env=machine.env(FAKE_STATUS="3"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 3
    assert "args=-P -m locus_code.command code -p hello there" in ran.stdout


def test_the_installer_finds_the_wheel_that_lies_next_to_it(
    machine: Machine, a_wheel: Path
) -> None:
    beside = shutil.copy2(INSTALLER, a_wheel.parent / "install.sh")

    done = subprocess.run(
        ["/bin/sh", str(beside)],
        env=machine.env(
            LOCUS_CODE_PREFIX=str(machine.tmp / "app"), LOCUS_CODE_BIN=str(machine.tmp / "bin")
        ),
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert machine.asked()[1].endswith(a_wheel.name)


def test_the_installer_leaves_a_locus_it_did_not_write(machine: Machine, a_wheel: Path) -> None:
    theirs = script(machine.tmp / "bin" / "locus", "#!/bin/sh\necho theirs\n")

    refused = install(machine, "--wheel", str(a_wheel))

    assert refused.returncode == 1
    assert "was not written by this installer" in refused.stderr
    assert theirs.read_text(encoding="utf-8") == "#!/bin/sh\necho theirs\n"
    assert machine.asked() == []

    forced = install(machine, "--wheel", str(a_wheel), "--force")

    assert forced.returncode == 0, forced.stderr
    assert "locus_code.command" in theirs.read_text(encoding="utf-8")
    # Its own command is replaced without being asked.
    assert install(machine, "--wheel", str(a_wheel)).returncode == 0


def test_the_installer_leaves_a_locus_code_it_did_not_write(
    machine: Machine, a_wheel: Path
) -> None:
    theirs = script(machine.tmp / "bin" / "locus-code", "#!/bin/sh\necho theirs\n")

    # The second name is not what was asked for: the install goes on without it.
    done = install(machine, "--wheel", str(a_wheel))

    assert done.returncode == 0, done.stderr
    assert "Left" in done.stdout and "locus-code alone" in done.stdout
    assert theirs.read_text(encoding="utf-8") == "#!/bin/sh\necho theirs\n"
    assert os.access(machine.tmp / "bin" / "locus", os.X_OK)

    kept = install(machine, "--uninstall")

    assert theirs.exists()
    assert not (machine.tmp / "bin" / "locus").exists()

    forced = install(machine, "--wheel", str(a_wheel), "--force")

    assert forced.returncode == 0, forced.stderr
    assert "locus_code.command code" in theirs.read_text(encoding="utf-8")
    assert kept.returncode == 0


def test_uninstall_removes_what_was_installed_and_nothing_else(
    machine: Machine, a_wheel: Path
) -> None:
    sessions = machine.home / ".locus" / "sessions"
    sessions.mkdir(parents=True)
    assert install(machine, "--wheel", str(a_wheel)).returncode == 0

    gone = install(machine, "--uninstall")

    assert gone.returncode == 0
    assert not (machine.tmp / "bin" / "locus").exists()
    assert not (machine.tmp / "bin" / "locus-code").exists()
    assert not (machine.tmp / "app").exists()
    assert sessions.is_dir()

    theirs = script(machine.tmp / "bin" / "locus", "#!/bin/sh\necho theirs\n")
    kept = install(machine, "--uninstall")

    assert "Left" in kept.stdout
    assert theirs.exists()


@pytest.mark.parametrize(("major", "warned"), [("24", False), ("18", True)])
def test_the_installer_says_when_node_is_too_old(
    machine: Machine, a_wheel: Path, major: str, warned: bool
) -> None:
    script(machine.tools / "node", FAKE_NODE)

    done = install(machine, "--wheel", str(a_wheel), FAKE_NODE_MAJOR=major)

    assert done.returncode == 0, done.stderr
    assert ("needs Node.js 22 or newer" in done.stdout) is warned


def test_the_installer_explains_itself_and_refuses_what_it_does_not_know(
    machine: Machine,
) -> None:
    helped = install(machine, "--help")
    assert helped.returncode == 0
    assert "--uninstall" in helped.stdout
    assert "set -eu" not in helped.stdout

    unknown = install(machine, "--yes")
    assert unknown.returncode == 1
    assert "unknown option" in unknown.stderr

    missing = install(machine, "--wheel", str(machine.tmp / "nothing.whl"))
    assert missing.returncode == 1
    assert "is not a file" in missing.stderr


def test_the_installer_takes_built_packages_first(machine: Machine, a_wheel: Path) -> None:
    done = install(machine, "--wheel", str(a_wheel))

    assert done.returncode == 0, done.stderr
    assert "--only-binary :all:" in machine.asked()[1]


def test_the_installer_installs_the_plain_way_when_nothing_ships_built(
    machine: Machine, a_wheel: Path
) -> None:
    done = install(machine, "--wheel", str(a_wheel), FAKE_UV_NOTHING_BUILT="1")

    assert done.returncode == 0, done.stderr
    asked = machine.asked()
    assert [line.split()[1] for line in asked] == ["venv", "pip", "pip"]
    assert "--only-binary" in asked[1]
    assert "--only-binary" not in asked[2]
    assert "no built package" not in done.stderr
