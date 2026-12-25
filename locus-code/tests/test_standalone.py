# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The download that carries its own Python and Node.js.

Its parts are tried here with a made-up Python and a made-up Node.js, so that
no test downloads anything: the launcher, the installer, and what the build
does with the two archives. The real download is built and run by
``scripts/release.py --standalone --check``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALLER = ROOT / "scripts" / "standalone-install.sh"

# A Python that says what it was started with, and with which Node.js.
FAKE_PYTHON = """#!/bin/sh
printf 'args=%s\\n' "$*"
printf 'node=%s\\n' "${LOCUS_CODE_NODE:-}"
exit "${FAKE_STATUS:-0}"
"""
BARE_PATH = "/usr/bin:/bin"

# The installer and the launcher for macOS and Linux are shell scripts.
posix = pytest.mark.skipif(os.name == "nt", reason="a shell script, for macOS and Linux")


@pytest.fixture
def standalone() -> ModuleType:
    spec = importlib.util.spec_from_file_location("standalone", ROOT / "scripts" / "standalone.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def script(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def here() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}[os.uname().sysname]
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    return f"{system}-{machine[os.uname().machine.lower()]}"


def download(tmp: Path, standalone: ModuleType, platform: str | None = None) -> Path:
    """An unpacked download, with made-up programs in the place of Python and Node.js."""
    if os.name == "nt":
        pytest.skip("the download for macOS and Linux, with shell scripts in it")
    root = tmp / "download" / "locus-code-0.1.0-test"
    script(root / "bin" / "locus", standalone.LAUNCHER)
    script(root / "python" / "bin" / "python3", FAKE_PYTHON)
    script(root / "node" / "bin" / "node", "#!/bin/sh\necho v24.0.0\n")
    (root / "licenses").mkdir()
    (root / "licenses" / "LICENSE.txt").write_text("license\n", encoding="utf-8")
    (root / "PLATFORM").write_text(f"{platform or here()}\n", encoding="utf-8")
    (root / "install.sh").write_bytes(INSTALLER.read_bytes())
    return root


def install(root: Path, tmp: Path, *args: str, **more: str) -> subprocess.CompletedProcess:
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        ["/bin/sh", str(root / "install.sh"), *args],
        env={
            "HOME": str(home),
            "PATH": BARE_PATH,
            "LOCUS_CODE_PREFIX": str(tmp / "app"),
            "LOCUS_CODE_BIN": str(tmp / "bin"),
            **more,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


# ------------------------------------------------------------------ the build --


def test_a_download_is_named_for_the_machine_it_is_built_on(standalone: ModuleType) -> None:
    assert standalone.platform_tag("Darwin", "arm64") == ("macos-arm64", "darwin-arm64")
    assert standalone.platform_tag("Darwin", "x86_64") == ("macos-x64", "darwin-x64")
    assert standalone.platform_tag("Linux", "x86_64") == ("linux-x64", "linux-x64")
    assert standalone.platform_tag("Linux", "aarch64") == ("linux-arm64", "linux-arm64")
    assert standalone.platform_tag("Windows", "AMD64") == ("windows-x64", "win-x64")
    for system, machine in (("FreeBSD", "amd64"), ("Linux", "riscv64")):
        with pytest.raises(standalone.Stop, match="no self-contained download"):
            standalone.platform_tag(system, machine)
    # One Windows download: Windows on ARM runs the x64 one.
    with pytest.raises(standalone.Stop, match="built on an x64 machine"):
        standalone.platform_tag("Windows", "ARM64")


def test_the_node_archive_is_the_one_the_published_list_names(standalone: ModuleType) -> None:
    listed = "\n".join(
        [
            f"{'a' * 64}  node-v24.9.1-darwin-arm64.tar.gz",
            f"{'b' * 64}  node-v24.9.1-darwin-arm64.tar.xz",
            f"{'c' * 64}  node-v24.9.1-linux-x64.tar.gz",
            f"{'d' * 64}  node-v24.9.1.pkg",
            f"{'e' * 64}  node-v24.9.1-win-x64.7z",
            f"{'f' * 64}  node-v24.9.1-win-x64.zip",
        ]
    )
    # nodejs.org publishes Node.js for Windows as a zip.
    assert standalone.node_file(listed, "win-x64") == ("node-v24.9.1-win-x64.zip", "f" * 64)
    assert standalone.node_file(listed, "darwin-arm64") == (
        "node-v24.9.1-darwin-arm64.tar.gz",
        "a" * 64,
    )
    assert standalone.node_file(listed, "linux-x64")[1] == "c" * 64
    with pytest.raises(standalone.Stop, match=r"lists no Node\.js for linux-arm64"):
        standalone.node_file(listed, "linux-arm64")


def node_archive(names: dict[str, bytes]) -> bytes:
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as archive:
        for name, content in names.items():
            entry = tarfile.TarInfo(f"node-v24.9.1-darwin-arm64/{name}")
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    return held.getvalue()


def test_node_is_taken_only_from_an_archive_that_matches_its_published_hash(
    standalone: ModuleType, tmp_path: Path
) -> None:
    data = node_archive({"bin/node": b"node", "LICENSE": b"terms", "bin/npm": b"npm"})
    stage = tmp_path / "stage"

    with pytest.raises(standalone.Stop, match="does not match the SHA-256"):
        standalone.unpack_node(data, "0" * 64, stage)
    assert not stage.exists()

    standalone.unpack_node(data, hashlib.sha256(data).hexdigest(), stage)
    node = stage / "node" / "bin" / "node"
    assert node.read_bytes() == b"node"
    assert os.access(node, os.X_OK)
    assert (stage / "licenses" / "node.txt").read_bytes() == b"terms"
    assert not (stage / "node" / "bin" / "npm").exists()

    bare = node_archive({"bin/node": b"node"})
    with pytest.raises(standalone.Stop, match="lacks: LICENSE"):
        standalone.unpack_node(bare, hashlib.sha256(bare).hexdigest(), tmp_path / "other")


def test_node_for_windows_is_taken_from_a_zip(standalone: ModuleType, tmp_path: Path) -> None:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for name, content in (("node.exe", b"node"), ("LICENSE", b"terms"), ("npm.cmd", b"npm")):
            archive.writestr(f"node-v24.9.1-win-x64/{name}", content)
    data = held.getvalue()
    stage = tmp_path / "stage"

    with pytest.raises(standalone.Stop, match="does not match the SHA-256"):
        standalone.unpack_node(data, "0" * 64, stage)
    standalone.unpack_node(data, hashlib.sha256(data).hexdigest(), stage)

    assert (stage / "node" / "node.exe").read_bytes() == b"node"
    assert (stage / "licenses" / "node.txt").read_bytes() == b"terms"
    assert sorted(path.name for path in (stage / "node").iterdir()) == ["node.exe"]

    bare = io.BytesIO()
    with zipfile.ZipFile(bare, "w") as archive:
        archive.writestr("node-v24.9.1-win-x64/LICENSE", b"terms")
    with pytest.raises(standalone.Stop, match=r"lacks: node\.exe"):
        standalone.unpack_node(
            bare.getvalue(), hashlib.sha256(bare.getvalue()).hexdigest(), tmp_path / "other"
        )


def test_nothing_is_fetched_over_plain_http(standalone: ModuleType) -> None:
    with pytest.raises(standalone.Stop, match="not fetched over https"):
        standalone.fetch("http://nodejs.org/dist/latest-v24.x/SHASUMS256.txt")


@posix
def test_what_would_not_work_in_another_folder_is_taken_out(
    standalone: ModuleType, tmp_path: Path
) -> None:
    python = tmp_path / "python"
    binary = python / "bin" / "python3.12"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"\xcf\xfa\xed\xfe binary")
    (python / "bin" / "python3").symlink_to("python3.12")
    script(python / "bin" / "pip", f"#!{python}/bin/python3\nimport pip\n")
    script(python / "bin" / "locus", f"#!{python}/bin/python3\nimport locus\n")
    library = python / "lib" / "python3.12"
    for name in ("test", "idlelib", "json", "site-packages"):
        (library / name).mkdir(parents=True)

    standalone.prune(python)

    assert sorted(entry.name for entry in (python / "bin").iterdir()) == ["python3", "python3.12"]
    assert sorted(entry.name for entry in library.iterdir()) == ["json", "site-packages"]


def test_the_python_of_the_windows_download_is_slimmed_the_same_way(
    standalone: ModuleType, tmp_path: Path
) -> None:
    python = tmp_path / "python"
    site = python / "Lib" / "site-packages"
    for folder in ("Scripts", "include", "libs", "tcl", "DLLs", "Lib/test", "Lib/json"):
        (python / folder).mkdir(parents=True)
    for name in ("pip", "pip-25.0.dist-info", "locus_code"):
        (site / name).mkdir(parents=True)
    for name in ("python.exe", "python312.dll", "Scripts/locus.exe", "DLLs/_ssl.pyd"):
        (python / name).write_bytes(b"MZ")
    for name in ("DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll"):
        (python / name).write_bytes(b"MZ")

    standalone.prune_windows(python)

    assert sorted(path.name for path in python.iterdir()) == [
        "DLLs",
        "Lib",
        "python.exe",
        "python312.dll",
    ]
    assert [path.name for path in (python / "DLLs").iterdir()] == ["_ssl.pyd"]
    assert sorted(path.name for path in (python / "Lib").iterdir()) == ["json", "site-packages"]
    assert [path.name for path in site.iterdir()] == ["locus_code"]


def test_the_windows_download_is_a_zip_under_one_short_folder(
    standalone: ModuleType, tmp_path: Path
) -> None:
    stage = tmp_path / "stage"
    (stage / "bin").mkdir(parents=True)
    (stage / "bin" / "locus.cmd").write_text("launcher", encoding="ascii")
    (stage / "python" / "Lib").mkdir(parents=True)
    (stage / "python" / "Lib" / "os.py").write_text("", encoding="ascii")

    standalone.pack_zip(stage, standalone.TOP_WINDOWS, tmp_path / "download.zip")

    with zipfile.ZipFile(tmp_path / "download.zip") as archive:
        assert sorted(archive.namelist()) == [
            "locus-code/bin/locus.cmd",
            "locus-code/python/Lib/os.py",
        ]


def test_a_path_too_long_for_windows_stops_the_build(
    standalone: ModuleType, tmp_path: Path
) -> None:
    """Windows stops at 260 characters: the build holds the download to what fits."""
    stage = tmp_path / "stage"
    package = stage / "python" / "Lib" / "site-packages" / "package"
    (package / "__pycache__").mkdir(parents=True)
    (package / "module.py").write_text("", encoding="ascii")
    (package / "__pycache__" / "module.cpython-312.pyc").write_bytes(b"")
    assert standalone.depth(package / "module.py", stage) == len(
        "python/Lib/site-packages/package/module.py"
    )

    standalone.not_too_deep(stage)

    assert (package / "__pycache__" / "module.cpython-312.pyc").is_file()

    # A compiled module lies deeper than its source. One that lies too deep is
    # left out, and Python compiles the module when it is used.
    name = "m" * (standalone.LONGEST_WINDOWS - len("python/Lib/site-packages/package/.py"))
    (package / f"{name}.py").write_text("", encoding="ascii")
    (package / "__pycache__" / f"{name}.cpython-312.pyc").write_bytes(b"")

    standalone.not_too_deep(stage)

    assert (package / f"{name}.py").is_file()
    assert not (package / "__pycache__" / f"{name}.cpython-312.pyc").exists()
    assert (package / "__pycache__" / "module.cpython-312.pyc").is_file()

    # A module that lies too deep itself would fail in the middle of a session.
    (package / f"{name}m.py").write_text("", encoding="ascii")
    with pytest.raises(standalone.Stop, match=f"allows for {standalone.LONGEST_WINDOWS}"):
        standalone.not_too_deep(stage)


def test_the_windows_launcher_passes_arguments_and_the_exit_status_through(
    standalone: ModuleType,
) -> None:
    """It is a command file: Windows PowerShell does not run script files by default."""
    lines = standalone.LAUNCHER_WINDOWS.splitlines()

    assert lines[0] == "@echo off"
    assert r'"%LOCUS_CODE_ROOT%\python\python.exe" -P -m locus_code.command %*' in lines
    assert lines[-1] == "exit /b %ERRORLEVEL%"
    # A Node.js of one's own is used instead, as on macOS and Linux.
    assert any(line.startswith("if not defined LOCUS_CODE_NODE set ") for line in lines)
    # The download's installer is started whatever the machine's rule on scripts is.
    assert '-ExecutionPolicy Bypass -File "%~dp0install.ps1" %*' in standalone.INSTALL_CMD
    for text in (standalone.LAUNCHER_WINDOWS, standalone.INSTALL_CMD):
        assert text.isascii()


# --------------------------------------------------------------- the launcher --


def test_the_launcher_starts_the_python_and_names_the_node_beside_it(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)
    link = tmp_path / "elsewhere" / "locus"
    link.parent.mkdir()
    link.symlink_to(root / "bin" / "locus")
    again = tmp_path / "relative"
    again.symlink_to(Path("elsewhere") / "locus")

    for command in (root / "bin" / "locus", link, again):
        ran = subprocess.run(
            [str(command), "-p", "hello there"],
            env={"PATH": BARE_PATH, "FAKE_STATUS": "3"},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ran.returncode == 3
        assert "args=-P -m locus_code.command -p hello there" in ran.stdout
        assert f"node={root.resolve()}/node/bin/node" in ran.stdout


def test_a_place_under_the_home_folder_is_shown_with_a_tilde(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)
    home = tmp_path / "home"
    places = {
        "LOCUS_CODE_PREFIX": str(home / ".local" / "share" / "locus-code"),
        "LOCUS_CODE_BIN": str(home / ".local" / "bin"),
    }

    done = install(root, tmp_path, **places)

    assert done.returncode == 0, done.stderr
    assert "Installing Locus Code into ~/.local/share/locus-code/standalone" in done.stdout
    assert "Installed: ~/.local/bin/locus" in done.stdout
    assert "~/.local/bin is not on your PATH" in done.stdout
    # The line a person pastes names the folder in full: it has to work as it is.
    assert f'export PATH="{home}/.local/bin:$PATH"' in done.stdout

    gone = install(root, tmp_path, "--uninstall", **places)

    assert "Removed ~/.local/bin/locus" in gone.stdout
    assert "Removed ~/.local/share/locus-code/standalone" in gone.stdout


def test_a_place_outside_the_home_folder_is_shown_in_full(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)

    done = install(root, tmp_path)

    assert done.returncode == 0, done.stderr
    assert f"Installed: {tmp_path}/bin/locus" in done.stdout


def test_a_node_of_ones_own_is_used_instead(standalone: ModuleType, tmp_path: Path) -> None:
    root = download(tmp_path, standalone)
    ran = subprocess.run(
        [str(root / "bin" / "locus")],
        env={"PATH": BARE_PATH, "LOCUS_CODE_NODE": "/opt/node/bin/node"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert "node=/opt/node/bin/node" in ran.stdout


# -------------------------------------------------------------- the installer --


def test_the_installer_needs_no_python_and_no_node_on_the_machine(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)

    done = install(root, tmp_path)

    assert done.returncode == 0, done.stderr
    command = tmp_path / "bin" / "locus"
    place = tmp_path / "app" / "standalone"
    assert os.access(command, os.X_OK)
    assert "args=-P -m locus_code.command --version" in done.stdout
    assert f"node={place.resolve()}/node/bin/node" in done.stdout
    assert "is not on your PATH" in done.stdout
    for part in ("bin/locus", "python/bin/python3", "node/bin/node", "licenses/LICENSE.txt"):
        assert (place / part).is_file()

    # The download can go: what was installed is a copy.
    subprocess.run(["rm", "-rf", str(root)], check=True)
    ran = subprocess.run(
        [str(command), "doctor"],
        env={"PATH": BARE_PATH},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0
    assert "args=-P -m locus_code.command doctor" in ran.stdout

    # The same program under the name that is only its own: the Locus SDK's
    # `locus`, found first in a project's environment, starts it through this.
    also = tmp_path / "bin" / "locus-code"
    assert os.access(also, os.X_OK)
    ran = subprocess.run(
        [str(also), "-p", "two words"],
        env={"PATH": BARE_PATH},
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0
    assert "args=-P -m locus_code.command code -p two words" in ran.stdout


def test_a_locus_code_the_installer_did_not_write_is_left_alone(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)
    theirs = script(tmp_path / "bin" / "locus-code", "#!/bin/sh\necho theirs\n")

    # The second name is not what was asked for: the install goes on without it.
    done = install(root, tmp_path)

    assert done.returncode == 0, done.stderr
    assert "locus-code alone" in done.stdout
    assert theirs.read_text(encoding="utf-8").endswith("echo theirs\n")
    assert os.access(tmp_path / "bin" / "locus", os.X_OK)

    assert install(root, tmp_path, "--uninstall").returncode == 0
    assert theirs.exists()
    assert not (tmp_path / "bin" / "locus").exists()

    forced = install(root, tmp_path, "--force")
    assert forced.returncode == 0, forced.stderr
    assert "written by its installer" in theirs.read_text(encoding="utf-8")


def test_installing_again_replaces_the_copy(standalone: ModuleType, tmp_path: Path) -> None:
    root = download(tmp_path, standalone)
    assert install(root, tmp_path).returncode == 0
    stale = tmp_path / "app" / "standalone" / "python" / "stale.txt"
    stale.write_text("old", encoding="utf-8")

    assert install(root, tmp_path).returncode == 0

    assert not stale.exists()
    assert not (tmp_path / "app" / "standalone.new").exists()


def test_a_locus_the_installer_did_not_write_is_left_alone(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)
    theirs = script(tmp_path / "bin" / "locus", "#!/bin/sh\necho theirs\n")

    refused = install(root, tmp_path)

    assert refused.returncode == 1
    assert "was not written by this installer" in refused.stderr
    assert theirs.read_text(encoding="utf-8").endswith("echo theirs\n")
    assert not (tmp_path / "app").exists()

    forced = install(root, tmp_path, "--force")
    assert forced.returncode == 0, forced.stderr
    assert "written by its installer" in theirs.read_text(encoding="utf-8")


def test_uninstall_removes_the_copy_and_leaves_the_rest(
    standalone: ModuleType, tmp_path: Path
) -> None:
    root = download(tmp_path, standalone)
    sessions = tmp_path / "home" / ".locus" / "sessions"
    sessions.mkdir(parents=True)
    assert install(root, tmp_path).returncode == 0

    gone = install(root, tmp_path, "--uninstall")

    assert gone.returncode == 0
    assert not (tmp_path / "bin" / "locus").exists()
    assert not (tmp_path / "bin" / "locus-code").exists()
    assert not (tmp_path / "app").exists()
    assert sessions.is_dir()

    # Another install in the same folder is not this installer's to remove.
    assert install(root, tmp_path).returncode == 0
    other = tmp_path / "app" / "venv"
    other.mkdir()
    assert install(root, tmp_path, "--uninstall").returncode == 0
    assert other.is_dir()
    assert not (tmp_path / "app" / "standalone").exists()


@posix
def test_a_download_for_another_machine_is_refused(standalone: ModuleType, tmp_path: Path) -> None:
    other = "linux-x64" if here() != "linux-x64" else "macos-arm64"
    root = download(tmp_path, standalone, platform=other)

    refused = install(root, tmp_path)

    assert refused.returncode == 1
    assert f"this download is for {other}" in refused.stderr
    assert f"this machine is {here()}" in refused.stderr
    assert not (tmp_path / "app").exists()


def test_an_incomplete_download_is_refused(standalone: ModuleType, tmp_path: Path) -> None:
    root = download(tmp_path, standalone)
    (root / "node" / "bin" / "node").unlink()

    refused = install(root, tmp_path)

    assert refused.returncode == 1
    assert "node/bin/node is missing" in refused.stderr


def test_the_installer_explains_itself(standalone: ModuleType, tmp_path: Path) -> None:
    root = download(tmp_path, standalone)

    helped = install(root, tmp_path, "--help")
    assert helped.returncode == 0
    assert "--uninstall" in helped.stdout
    assert "needs neither" in helped.stdout
    assert "set -eu" not in helped.stdout

    unknown = install(root, tmp_path, "--yes")
    assert unknown.returncode == 1
    assert "unknown option" in unknown.stderr


def test_the_release_script_offers_the_download(tmp_path: Path) -> None:
    helped = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "release.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert helped.returncode == 0
    assert "--standalone" in helped.stdout


def test_only_the_oci_services_in_use_stay(tmp_path: Path, standalone: ModuleType) -> None:
    """The OCI SDK ships every service; the download keeps those the product names."""
    site = tmp_path / "site-packages"
    for service in ("generative_ai_inference", "object_storage", "identity", "database", "core"):
        (site / "oci" / service / "models").mkdir(parents=True)
        (site / "oci" / service / "__init__.py").write_text("", encoding="utf-8")
    (site / "oci" / "auth").mkdir()
    # The kept part of the SDK names a service in turn, and that one names another.
    (site / "oci" / "auth" / "signers.py").write_text("import oci.identity\n", encoding="utf-8")
    (site / "oci" / "identity" / "client.py").write_text("from oci.core import x\n", "utf-8")
    (site / "oci" / "__init__.py").write_text("", encoding="utf-8")
    (site / "locus").mkdir()
    (site / "locus" / "provider.py").write_text(
        "import oci\nclient = oci.generative_ai_inference.GenerativeAiInferenceClient\n",
        encoding="utf-8",
    )
    (site / "locus_code").mkdir()
    (site / "locus_code" / "store.py").write_text("from oci.object_storage import models\n")

    kept = standalone.oci_services(site)

    assert kept == {"generative_ai_inference", "object_storage", "identity", "core"}
    assert not (site / "oci" / "database").exists()
    assert (site / "oci" / "auth" / "signers.py").is_file()


def test_a_download_without_the_oci_sdk_is_left_alone(
    tmp_path: Path, standalone: ModuleType
) -> None:
    (tmp_path / "site-packages").mkdir()

    assert standalone.oci_services(tmp_path / "site-packages") is None


def test_the_packaging_tools_do_not_ship(tmp_path: Path, standalone: ModuleType) -> None:
    python = tmp_path / "python"
    site = python / "lib" / "python3.12" / "site-packages"
    for name in ("pip", "pip-25.0.dist-info", "locus_code", "include-me"):
        (site / name).mkdir(parents=True)
    (python / "bin").mkdir()
    (python / "include").mkdir()
    (python / "lib" / "tcl9.0").mkdir()
    (python / "lib" / "python3.12" / "ensurepip").mkdir()
    (python / "lib" / "python3.12" / "lib-dynload").mkdir()
    (python / "lib" / "python3.12" / "lib-dynload" / "_tkinter.so").write_bytes(b"")

    standalone.prune(python)

    assert sorted(path.name for path in site.iterdir()) == ["include-me", "locus_code"]
    assert not (python / "include").exists()
    assert not (python / "lib" / "tcl9.0").exists()
    assert not (python / "lib" / "python3.12" / "ensurepip").exists()
    assert list((python / "lib" / "python3.12" / "lib-dynload").iterdir()) == []


def test_the_checksums_are_written_as_sha256sum_writes_them(
    tmp_path: Path, standalone: ModuleType
) -> None:
    (tmp_path / "b.tar.gz").write_bytes(b"two")
    (tmp_path / "a.whl").write_bytes(b"one")

    listed = standalone.sums(tmp_path)

    assert listed.read_text(encoding="utf-8").splitlines() == [
        f"{hashlib.sha256(b'one').hexdigest()}  a.whl",
        f"{hashlib.sha256(b'two').hexdigest()}  b.tar.gz",
    ]
    assert b"\r" not in listed.read_bytes(), "the line ends sha256sum writes, on Windows too"


def test_move_takes_the_files_out_of_the_download(tmp_path: Path, standalone: ModuleType) -> None:
    """The one-line installer unpacks beside the place: its install is a rename."""
    root = download(tmp_path, standalone)

    done = install(root, tmp_path, "--move")

    assert done.returncode == 0, done.stderr
    assert not (root / "python").exists()
    assert not (root / "node").exists()
    assert (tmp_path / "app" / "standalone" / "python" / "bin" / "python3").is_file()


def test_the_download_pins_the_sdk_of_this_repository(standalone: ModuleType) -> None:
    import tomllib

    project = tomllib.loads(standalone.SDK_PROJECT.read_text(encoding="utf-8"))["project"]
    assert standalone.sdk_version() == project["version"]


def test_a_download_with_another_sdk_stops_the_build(
    standalone: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "locus").mkdir()
    (tmp_path / "locus" / "__init__.py").write_text('__version__ = "0.0.1"\n', encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    python = Path(sys.executable)
    with pytest.raises(standalone.Stop, match=r"locus-sdk 0\.0\.1, not 9\.9\.9"):
        standalone.check_sdk(python, "9.9.9")
    standalone.check_sdk(python, "0.0.1")
