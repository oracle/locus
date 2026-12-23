# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The one-line installer, ``locus-code/install.sh``.

It is run here against a made-up release in a folder of this machine, so that
no test downloads anything: which download it asks for, that it checks it
against the release's checksums before anything runs, and what it does when a
release, a download or a tool is missing. The real one is driven by
``scripts/release.py --standalone --check``.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "install.sh"
VERSION = "1.0.0"

# The installer inside a made-up download: it says what it was started with.
INNER = """#!/bin/sh
printf 'args=%s\\n' "$*" > "$LOCUS_CODE_PREFIX.ran"
printf 'installed by the download\\n'
"""

pytestmark = [
    pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl"),
    pytest.mark.skipif(
        os.name != "posix",
        reason=(
            "install.sh is the installer for macOS and Linux, a POSIX shell script tried here "
            "against made-up downloads for those two: Windows is installed another way"
        ),
    ),
]


def here() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}[os.uname().sysname]
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    return f"{system}-{machine[os.uname().machine.lower()]}"


def archive(name: str, inner: str | None = INNER) -> bytes:
    """A download: one folder, with an installer in it unless ``inner`` is None."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        if inner is not None:
            body = inner.encode()
            info = tarfile.TarInfo(f"{name}/install.sh")
            info.size, info.mode = len(body), 0o755
            tar.addfile(info, io.BytesIO(body))
        else:
            info = tarfile.TarInfo(f"{name}/README")
            tar.addfile(info, io.BytesIO(b""))
    return data.getvalue()


def release(
    tmp: Path,
    *,
    version: str = VERSION,
    platform: str | None = None,
    digest: str | None = None,
    inner: str | None = INNER,
) -> Path:
    """A folder laid out as the releases are: ``<tag>/<file>`` and ``<tag>/SHA256SUMS``."""
    name = f"locus-code-{version}-{platform or here()}"
    folder = tmp / "releases" / f"locus-code-v{version}"
    folder.mkdir(parents=True, exist_ok=True)
    data = archive(name, inner)
    (folder / f"{name}.tar.gz").write_bytes(data)
    said = digest or hashlib.sha256(data).hexdigest()
    with (folder / "SHA256SUMS").open("a", encoding="utf-8") as sums:
        sums.write(f"{said}  {name}.tar.gz\n")
    return tmp / "releases"


def tool(folder: Path, name: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
    (folder / name).chmod(0o755)


def install(
    tmp: Path, *args: str, path: str | None = None, text: str | None = None, **more: str
) -> subprocess.CompletedProcess[str]:
    """Run the script the way a person does: piped into ``sh``."""
    env = {
        "HOME": str(tmp / "home"),
        "PATH": path or "/usr/bin:/bin:/usr/sbin",
        "TMPDIR": str(tmp / "tmp"),
        "LOCUS_CODE_DOWNLOADS": (tmp / "releases").as_uri(),
        "LOCUS_CODE_PREFIX": str(tmp / "app"),
        "LOCUS_CODE_BIN": str(tmp / "bin"),
        **more,
    }
    (tmp / "home").mkdir(exist_ok=True)
    (tmp / "tmp").mkdir(exist_ok=True)
    return subprocess.run(
        ["/bin/sh", "-s", "--", *args],
        input=SCRIPT.read_text(encoding="utf-8") if text is None else text,
        env=env,
        cwd=tmp,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )


def ran(tmp: Path) -> str | None:
    """What the download's own installer was started with, or None when it never ran."""
    marker = Path(f"{tmp / 'app'}.ran")
    return marker.read_text(encoding="utf-8").strip() if marker.exists() else None


def test_it_fetches_the_download_for_this_machine_and_runs_its_installer(tmp_path: Path) -> None:
    release(tmp_path)

    done = install(tmp_path)

    assert done.returncode == 0, done.stderr
    assert f"Locus Code {VERSION} for {here()}" in done.stdout
    assert "installed by the download" in done.stdout
    assert ran(tmp_path) == "args=--move"


def test_force_reaches_the_downloads_installer(tmp_path: Path) -> None:
    release(tmp_path)

    done = install(tmp_path, "--force")

    assert done.returncode == 0, done.stderr
    assert ran(tmp_path) == "args=--move --force"


def test_a_download_that_does_not_match_its_checksum_is_not_run(tmp_path: Path) -> None:
    release(tmp_path, digest="0" * 64)

    done = install(tmp_path)

    assert done.returncode == 1
    assert "does not match the checksum" in done.stderr
    assert "Nothing was installed" in done.stderr
    assert ran(tmp_path) is None


def test_a_release_without_a_download_for_this_machine_says_so(tmp_path: Path) -> None:
    release(tmp_path, platform="plan9-mips")

    done = install(tmp_path)

    assert done.returncode == 1
    assert f"release {VERSION} has no download for {here()}" in done.stderr
    assert ran(tmp_path) is None


def test_a_release_that_does_not_exist_says_where_the_releases_are(tmp_path: Path) -> None:
    release(tmp_path)

    done = install(tmp_path, "--version", "9.9.9")

    assert done.returncode == 1
    assert "release 9.9.9 was not found" in done.stderr
    assert "https://github.com/oracle/locus/releases" in done.stderr


@pytest.mark.parametrize("how", ["flag", "joined", "environment"])
def test_another_version_can_be_named(tmp_path: Path, how: str) -> None:
    release(tmp_path)
    release(tmp_path, version="0.2.0", inner=INNER + "printf 'the other one\\n'\n")

    if how == "flag":
        done = install(tmp_path, "--version", "0.2.0")
    elif how == "joined":
        done = install(tmp_path, "--version=0.2.0")
    else:
        done = install(tmp_path, LOCUS_CODE_VERSION="0.2.0")

    assert done.returncode == 0, done.stderr
    assert "Locus Code 0.2.0" in done.stdout
    assert "the other one" in done.stdout


@pytest.mark.parametrize("version", ["../../etc", "1.0 rm", "$(id)", ""])
def test_a_version_that_is_not_one_is_refused(tmp_path: Path, version: str) -> None:
    release(tmp_path)

    done = install(tmp_path, f"--version={version}")

    assert done.returncode == 1
    assert "not a version" in done.stderr
    assert ran(tmp_path) is None


def test_downloads_are_fetched_over_https_only(tmp_path: Path) -> None:
    release(tmp_path)

    done = install(tmp_path, LOCUS_CODE_DOWNLOADS="http://example.invalid/releases")

    assert done.returncode == 1
    assert "not an https address" in done.stderr
    assert ran(tmp_path) is None


def test_a_download_without_an_installer_is_refused(tmp_path: Path) -> None:
    release(tmp_path, inner=None)

    done = install(tmp_path)

    assert done.returncode == 1
    assert "holds no installer" in done.stderr


def test_nothing_is_left_behind_by_a_run(tmp_path: Path) -> None:
    """The download is unpacked beside its place, and that folder goes afterwards."""
    release(tmp_path)
    (tmp_path / "app" / ".download.stale").mkdir(parents=True)

    install(tmp_path)

    assert list((tmp_path / "app").glob(".download.*")) == []


def test_a_refused_download_leaves_no_folder_behind(tmp_path: Path) -> None:
    release(tmp_path, digest="0" * 64)

    install(tmp_path)

    assert not (tmp_path / "app").exists()


def test_half_a_script_does_nothing(tmp_path: Path) -> None:
    """A connection that drops while the script arrives must not leave half an install."""
    release(tmp_path)
    whole = SCRIPT.read_text(encoding="utf-8")
    cut = whole.index("\nmain() {") + 200

    done = install(tmp_path, text=whole[:cut])

    assert ran(tmp_path) is None
    assert "Locus Code" not in done.stdout
    assert whole.rstrip().endswith('main "$@"')


@pytest.mark.parametrize(
    ("system", "machine", "wanted"),
    [
        ("Darwin", "arm64", "macos-arm64"),
        ("Darwin", "x86_64", "macos-x64"),
        ("Linux", "x86_64", "linux-x64"),
        ("Linux", "aarch64", "linux-arm64"),
        ("Linux", "amd64", "linux-x64"),
    ],
)
def test_each_kind_of_machine_gets_its_own_download(
    tmp_path: Path, system: str, machine: str, wanted: str
) -> None:
    release(tmp_path, platform=wanted)
    fakes = tmp_path / "fakes"
    tool(fakes, "uname", f'case "$1" in -s) echo {system} ;; -m) echo {machine} ;; esac')
    tool(fakes, "sysctl", "echo 0")
    tool(fakes, "ldd", "echo 'ldd (GNU libc) 2.39'")

    done = install(tmp_path, path=f"{fakes}:/usr/bin:/bin")

    assert done.returncode == 0, done.stderr
    assert f"for {wanted}" in done.stdout


def test_a_terminal_under_rosetta_gets_the_apple_silicon_download(tmp_path: Path) -> None:
    release(tmp_path, platform="macos-arm64")
    fakes = tmp_path / "fakes"
    tool(fakes, "uname", 'case "$1" in -s) echo Darwin ;; -m) echo x86_64 ;; esac')
    tool(fakes, "sysctl", "echo 1")

    done = install(tmp_path, path=f"{fakes}:/usr/bin:/bin")

    assert done.returncode == 0, done.stderr
    assert "for macos-arm64" in done.stdout


@pytest.mark.parametrize(
    ("system", "machine", "said"),
    [
        ("FreeBSD", "amd64", "runs on macOS and Linux"),
        ("Linux", "riscv64", "no download for this kind of machine"),
    ],
)
def test_a_machine_without_a_download_is_told_so(
    tmp_path: Path, system: str, machine: str, said: str
) -> None:
    release(tmp_path)
    fakes = tmp_path / "fakes"
    names = f'case "$1" in -m) echo {machine} ;; *) echo {system} ;; esac'
    tool(fakes, "uname", names)

    done = install(tmp_path, path=f"{fakes}:/usr/bin:/bin")

    assert done.returncode == 1
    assert said in done.stderr
    assert ran(tmp_path) is None


def test_a_linux_built_on_musl_is_told_so(tmp_path: Path) -> None:
    release(tmp_path, platform="linux-x64")
    fakes = tmp_path / "fakes"
    tool(fakes, "uname", 'case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac')
    tool(fakes, "ldd", "echo 'musl libc (x86_64)' >&2; exit 1")

    done = install(tmp_path, path=f"{fakes}:/usr/bin:/bin")

    assert done.returncode == 1
    assert "musl" in done.stderr
    assert "pipx" in done.stderr
    assert ran(tmp_path) is None


def test_uninstall_removes_what_was_installed_and_downloads_nothing(tmp_path: Path) -> None:
    mark = re.search(r'^MARK="(.+)"$', SCRIPT.read_text(encoding="utf-8"), re.MULTILINE)
    assert mark is not None
    (tmp_path / "app" / "standalone" / "bin").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for name in ("locus", "locus-code"):
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{mark.group(1)}\n", encoding="utf-8")

    done = install(tmp_path, "--uninstall")

    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "bin" / "locus").exists()
    assert not (tmp_path / "bin" / "locus-code").exists()
    assert not (tmp_path / "app").exists()
    assert "were not touched" in done.stdout


def test_uninstall_shows_a_place_under_the_home_folder_with_a_tilde(tmp_path: Path) -> None:
    mark = re.search(r'^MARK="(.+)"$', SCRIPT.read_text(encoding="utf-8"), re.MULTILINE)
    assert mark is not None
    home = tmp_path / "home"
    places = {
        "LOCUS_CODE_PREFIX": str(home / ".local" / "share" / "locus-code"),
        "LOCUS_CODE_BIN": str(home / ".local" / "bin"),
    }
    (home / ".local" / "share" / "locus-code" / "standalone").mkdir(parents=True)
    (home / ".local" / "bin").mkdir()
    (home / ".local" / "bin" / "locus").write_text(f"#!/bin/sh\n{mark.group(1)}\n", "utf-8")

    done = install(tmp_path, "--uninstall", **places)

    assert done.returncode == 0, done.stderr
    assert "Removed ~/.local/bin/locus" in done.stdout
    assert "Removed ~/.local/share/locus-code/standalone" in done.stdout
    assert str(home) not in done.stdout


def test_uninstall_leaves_a_command_it_did_not_write(tmp_path: Path) -> None:
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "locus").write_text("#!/bin/sh\necho someone else's\n", encoding="utf-8")
    (tmp_path / "app" / "other").mkdir(parents=True)

    done = install(tmp_path, "--uninstall")

    assert done.returncode == 0, done.stderr
    assert (tmp_path / "bin" / "locus").exists()
    assert (tmp_path / "app" / "other").is_dir()
    assert "did not write it" in done.stdout


def test_an_unknown_option_is_refused(tmp_path: Path) -> None:
    done = install(tmp_path, "--sudo")

    assert done.returncode == 1
    assert "unknown option: --sudo" in done.stderr


def test_the_script_installs_the_version_of_this_tree() -> None:
    """The release this script names is the one this tree builds."""
    named = re.search(r'^VERSION="([^"]+)"$', SCRIPT.read_text(encoding="utf-8"), re.MULTILINE)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert named is not None
    assert named.group(1) == project["version"]


def test_the_two_installers_share_one_mark() -> None:
    """A command either installer wrote is one both may replace and remove."""
    scripts = (SCRIPT, ROOT / "scripts" / "standalone-install.sh", ROOT / "scripts" / "install.sh")
    marks = set()
    for path in scripts:
        mark = re.search(r'^MARK="(.+)"$', path.read_text(encoding="utf-8"), re.MULTILINE)
        assert mark is not None, path.name
        marks.add(mark.group(1))

    assert len(marks) == 1
