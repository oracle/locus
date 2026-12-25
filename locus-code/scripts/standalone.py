#!/usr/bin/env python3
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A download of Locus Code that needs neither Python nor Node.js on the machine.

One archive, for one kind of machine::

    locus-code-<version>-<platform>/
        install.sh        puts it under the home folder and writes the ``locus`` command
        bin/locus         the command: it starts the Python that lies beside it
        python/           a Python of its own, with Locus Code and what it depends on
        node/bin/node     the Node.js that runs the interface
        licenses/         the licenses of Locus Code, of Python and of Node.js
        PLATFORM          the machine it is for: ``macos-arm64``, ``linux-x64``, ...

For Windows it is a ``.zip``, and the same parts are named as Windows names
them::

    locus-code/
        install.cmd       runs install.ps1, whatever the machine's rule on scripts is
        install.ps1       puts it under the home folder and puts ``locus`` on the PATH
        bin/locus.cmd     the command: it starts the Python that lies beside it
        python/           python.exe, with Locus Code and what it depends on
        node/node.exe     the Node.js that runs the interface
        licenses/
        PLATFORM          ``windows-x64``

The Python is the relocatable build that ``uv`` downloads; Node.js is the
official build from nodejs.org, checked against the SHA-256 published with it.
Both are for the machine the build runs on: a macOS archive is built on macOS,
a Linux one on Linux, the Windows one on Windows.

It is built and tried through the release script::

    python scripts/release.py --standalone            build it into dist/ too
    python scripts/release.py --standalone --check    and install it in a scratch home, and run it

Nothing is published: that is a step of its own, and somebody's decision. So is
shipping a Python and a Node.js inside a download.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
LICENSE = ROOT.parent / "LICENSE.txt"
#: The Locus SDK of this repository: the download carries exactly its version.
SDK_PROJECT = ROOT.parent / "pyproject.toml"
INSTALLER = ROOT / "scripts" / "standalone-install.sh"
ONE_LINE = ROOT / "install.sh"
INSTALLER_WINDOWS = ROOT / "scripts" / "standalone-install.ps1"
ONE_LINE_WINDOWS = ROOT / "install.ps1"
#: Whether this machine is a Windows one: the download built here is then the Windows one.
WINDOWS = os.name == "nt"

#: The Python the download carries.
PYTHON = "3.12"
#: The Node.js the download carries: the newest release of this line.
NODE_LINE = "latest-v24.x"
NODE_SITE = "https://nodejs.org/dist"
#: Parts of the Python's standard library that no session uses.
PRUNED = ("test", "idlelib", "turtledemo", "tkinter", "lib2to3", "ensurepip", "pydoc_data")
# Beside the library: headers, manual pages, and the windowing toolkit tkinter would load.
EXTRAS = ("include", "share", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*", "lib/libtcl*")
# Installed packages no session runs: the download is not installed into.
UNUSED = ("pip", "setuptools", "wheel", "pkg_resources", "_distutils_hack")
# The packages that use the OCI SDK. It ships a client for every OCI service,
# most of its size; only the services these packages name stay in the download.
OCI_USERS = ("locus", "locus_code")
OCI_NAME = re.compile(r"\boci\.([a-z][a-z0-9_]*)")
#: What the interface prints once a session is open.
SESSION_OPEN = b"/help for commands"

SYSTEMS = {
    "Darwin": ("macos", "darwin"),
    "Linux": ("linux", "linux"),
    "Windows": ("windows", "win"),
}
MACHINES = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}

# The same, in the Python that uv downloads for Windows: no ``lib/python3.x``,
# the library is ``Lib``; the programs pip writes are in ``Scripts`` and name
# the builder's folders; tkinter's toolkit is in ``tcl`` and in ``DLLs``.
EXTRAS_WINDOWS = (
    "include",
    "libs",
    "share",
    "tcl",
    "Scripts",
    "DLLs/_tkinter*",
    "DLLs/tcl*.dll",
    "DLLs/tk*.dll",
)
#: The folder at the top of the Windows archive. It is short on purpose: Windows
#: stops at paths of 260 characters, and the download is unpacked beside its place.
TOP_WINDOWS = "locus-code"
#: The longest path a file of the Windows download may have inside it. The
#: installer adds the folder it installs into and refuses one that is too deep.
#: The deepest module of what is installed today lies at 148.
LONGEST_WINDOWS = 160

# Python is started with -P in both launchers: it then does not look for
# modules in the folder the command is started in. That folder is a project,
# and a file in it named like a module must not be run in its place.
LAUNCHER = """#!/bin/sh
# Locus Code, with a Python and a Node.js of its own beside this file.
SELF="$0"
while [ -L "$SELF" ]; do
  LINK=$(readlink "$SELF")
  case "$LINK" in
    /*) SELF="$LINK" ;;
    *) SELF="$(dirname -- "$SELF")/$LINK" ;;
  esac
done
HERE=$(CDPATH= cd -- "$(dirname -- "$SELF")/.." && pwd -P)
if [ -z "${LOCUS_CODE_NODE:-}" ]; then
  LOCUS_CODE_NODE="$HERE/node/bin/node"
  export LOCUS_CODE_NODE
fi
exec "$HERE/python/bin/python3" -P -m locus_code.command "$@"
"""

# The same for Windows. A ``.cmd`` and not a ``.ps1``: Windows PowerShell does
# not run script files as it is installed, and cmd, PowerShell 5.1 and
# PowerShell 7 all start a ``.cmd``. It holds no path of its own, so it runs
# from any folder, whatever letters the folder's name is written in.
LAUNCHER_WINDOWS = """@echo off
rem Locus Code, with a Python and a Node.js of its own beside this file.
setlocal
for %%I in ("%~dp0..") do set "LOCUS_CODE_ROOT=%%~fI"
if not defined LOCUS_CODE_NODE set "LOCUS_CODE_NODE=%LOCUS_CODE_ROOT%\\node\\node.exe"
"%LOCUS_CODE_ROOT%\\python\\python.exe" -P -m locus_code.command %*
exit /b %ERRORLEVEL%
"""

# A person who unpacked the download by hand starts this one: it runs the
# installer beside it even where script files are not allowed to run.
INSTALL_CMD = """@echo off
rem Installs Locus Code from this folder. Options: -Force, -Uninstall, -Help.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
exit /b %ERRORLEVEL%
"""


class Stop(Exception):
    """The build cannot go on, and why."""


def say(text: str = "") -> None:
    print(text, flush=True)


def run(command: list[str]) -> None:
    say(f"  $ {' '.join(command)}")
    done = subprocess.run(command, cwd=ROOT, check=False)
    if done.returncode != 0:
        raise Stop(f"{command[0]} ended with status {done.returncode}")


def platform_tag(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    """The machine a build is for: its name in the file name, and nodejs.org's name for it."""
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    if system not in SYSTEMS or machine not in MACHINES:
        raise Stop(f"no self-contained download is built for {system} on {machine}")
    ours, theirs = SYSTEMS[system]
    if ours == "windows" and MACHINES[machine] != "x64":
        # One Windows download: Windows on ARM runs the x64 one.
        raise Stop("the Windows download is built on an x64 machine (it also runs on ARM)")
    return f"{ours}-{MACHINES[machine]}", f"{theirs}-{MACHINES[machine]}"


def node_file(sums: str, node_platform: str) -> tuple[str, str]:
    """The Node.js archive for ``node_platform`` in a ``SHASUMS256.txt``: its name and SHA-256."""
    # nodejs.org publishes Node.js for Windows as a zip.
    kind = r"\.zip" if node_platform.startswith("win-") else r"\.tar\.gz"
    wanted = re.compile(rf"^([0-9a-f]{{64}})\s+(node-v[\d.]+-{re.escape(node_platform)}{kind})$")
    for line in sums.splitlines():
        found = wanted.match(line.strip())
        if found:
            return found.group(2), found.group(1)
    raise Stop(f"nodejs.org lists no Node.js for {node_platform}")


def fetch(url: str) -> bytes:
    if not url.startswith("https://"):
        raise Stop(f"not fetched over https: {url}")
    say(f"  fetching {url}")
    try:
        with urllib.request.urlopen(url, timeout=300) as reply:
            return bytes(reply.read())
    except OSError as exc:
        raise Stop(f"{url} could not be fetched: {exc}") from exc


def unpack_node(data: bytes, digest: str, stage: Path) -> None:
    """Put the ``node`` binary and its license from the archive ``data`` into ``stage``.

    An archive for macOS or Linux is a ``.tar.gz`` with ``bin/node`` in it; the
    one for Windows is a ``.zip`` with ``node.exe``.
    """
    if hashlib.sha256(data).hexdigest() != digest:
        raise Stop("the Node.js archive does not match the SHA-256 published with it")
    if data[:2] == b"PK":
        wanted = {
            "node.exe": stage / "node" / "node.exe",
            "LICENSE": stage / "licenses" / "node.txt",
        }
        with zipfile.ZipFile(io.BytesIO(data)) as zipped:
            for entry in zipped.infolist():
                target = wanted.pop(entry.filename.partition("/")[2], None)
                if target is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zipped.read(entry))
        if wanted:
            raise Stop(f"the Node.js archive lacks: {', '.join(sorted(wanted))}")
        return
    wanted = {
        "bin/node": stage / "node" / "bin" / "node",
        "LICENSE": stage / "licenses" / "node.txt",
    }
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            target = wanted.get(member.name.partition("/")[2])
            held = archive.extractfile(member) if target is not None and member.isfile() else None
            if target is None or held is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(held.read())
            wanted.pop(member.name.partition("/")[2])
    if wanted:
        raise Stop(f"the Node.js archive lacks: {', '.join(sorted(wanted))}")
    (stage / "node" / "bin" / "node").chmod(0o755)


def node_into(stage: Path, node_platform: str) -> str:
    """Download the official Node.js for this machine into ``stage``; the archive's name."""
    say("Node.js, from nodejs.org")
    name, digest = node_file(
        fetch(f"{NODE_SITE}/{NODE_LINE}/SHASUMS256.txt").decode(), node_platform
    )
    unpack_node(fetch(f"{NODE_SITE}/{NODE_LINE}/{name}"), digest, stage)
    return name


def fetched_python(folder: Path) -> Path:
    """The one Python uv left in ``folder``; a second name for the same folder is not counted."""
    trees = {
        path.resolve()
        for path in folder.iterdir()
        if path.is_dir() and not path.is_symlink() and path.name.startswith("cpython-")
    }
    if len(trees) != 1:
        raise Stop("uv did not leave one Python where it was asked to")
    return trees.pop()


def python_into(stage: Path, wheel: Path) -> None:
    """A relocatable Python in ``stage``, with the wheel and what it depends on installed in it.

    The Locus SDK is pinned to the version of this repository, so a release
    never carries an older SDK than the one released beside it.
    """
    sdk = sdk_version()
    say("A Python of its own, with Locus Code installed in it")
    if not shutil.which("uv"):
        raise Stop("uv is needed to fetch a relocatable Python: https://docs.astral.sh/uv/")
    with tempfile.TemporaryDirectory(prefix="locus-code-python-") as fetched:
        # --no-bin: nothing is linked into the builder's own ~/.local/bin.
        run(["uv", "python", "install", PYTHON, "--install-dir", fetched, "--no-bin", "--quiet"])
        shutil.copytree(fetched_python(Path(fetched)), stage / "python", symlinks=True)
    home = stage / "python"
    python = home / "python.exe" if WINDOWS else home / "bin" / "python3"
    run(
        [
            "uv",
            "pip",
            "install",
            "--quiet",
            "--python",
            str(python),
            "--break-system-packages",
            # Nothing is compiled on the builder: what is built here would need
            # the builder's own system libraries on the machine it lands on.
            # A dependency whose newest version ships no built package for
            # this machine is taken at the newest version that does.
            "--only-binary",
            ":all:",
            str(wheel),
            f"locus-sdk=={sdk}",
        ]
    )
    check_sdk(python, sdk)
    if WINDOWS:
        prune_windows(home)
        libraries = [home / "Lib"]
    else:
        prune(home)
        libraries = list((home / "lib").glob("python3.*"))
    for library in libraries:
        oci = library / "site-packages" / "oci"
        if oci.is_dir():
            oci_loads(python, {path.name for path in oci.iterdir() if (path / "models").is_dir()})
    if not WINDOWS:
        drop_unused_library(home)
    warm(python)
    if WINDOWS:
        seal(python, home)
    license_file = home / "LICENSE.txt" if WINDOWS else libraries[0] / "LICENSE.txt"
    if license_file.is_file():
        (stage / "licenses").mkdir(exist_ok=True)
        shutil.copy2(license_file, stage / "licenses" / "python.txt")


def sdk_version() -> str:
    """The version of the Locus SDK in this repository."""
    project = tomllib.loads(SDK_PROJECT.read_text(encoding="utf-8")).get("project", {})
    if project.get("name") != "locus-sdk" or not project.get("version"):
        raise Stop(f"{SDK_PROJECT} does not name a locus-sdk version")
    return str(project["version"])


def check_sdk(python: Path, expected: str) -> None:
    """The Python of the download imports the Locus SDK at ``expected``; :class:`Stop` when not."""
    done = subprocess.run(
        [str(python), "-P", "-c", "import locus; print(locus.__version__)"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    found = done.stdout.strip()
    if done.returncode != 0 or found != expected:
        raise Stop(
            f"the download carries locus-sdk {found or 'none'}, not {expected}: "
            f"publish locus-sdk {expected} before releasing Locus Code"
            + (f" ({done.stderr.strip()[-300:]})" if done.returncode != 0 else "")
        )


def prune(python: Path) -> None:
    """Take out what would not work in another place, and what no session uses."""
    for entry in (python / "bin").iterdir():
        # A script names the folder it was installed in on its first line.
        if entry.is_file() and not entry.is_symlink() and entry.read_bytes()[:2] == b"#!":
            entry.unlink()
    take_out(python, EXTRAS)
    for library in (python / "lib").glob("python3.*"):
        for module in (library / "lib-dynload").glob("_tkinter*"):
            module.unlink()
        slim(library)


def prune_windows(python: Path) -> None:
    """The same for the Python of the Windows download, which is laid out another way.

    ``Scripts`` goes whole: each program in it names the builder's folder, and
    the download has a launcher of its own.
    """
    take_out(python, EXTRAS_WINDOWS)
    slim(python / "Lib")


def take_out(python: Path, patterns: tuple[str, ...]) -> None:
    """Remove what ``patterns`` name under ``python``: folders whole, files one by one."""
    for pattern in patterns:
        for extra in python.glob(pattern):
            if extra.is_dir() and not extra.is_symlink():
                shutil.rmtree(extra, ignore_errors=True)
            else:
                extra.unlink(missing_ok=True)


def slim(library: Path) -> None:
    """Remove from a standard library what no session uses, and the packaging tools beside it."""
    for name in PRUNED:
        shutil.rmtree(library / name, ignore_errors=True)
    site = library / "site-packages"
    for name in UNUSED:
        shutil.rmtree(site / name, ignore_errors=True)
        for record in site.glob(f"{name}-*.dist-info"):
            shutil.rmtree(record, ignore_errors=True)
    kept = oci_services(site)
    if kept is not None:
        say(f"  the OCI SDK keeps {len(kept)} services: {', '.join(sorted(kept))}")


def drop_unused_library(python: Path) -> None:
    """Remove the shared Python library when the interpreter runs without it.

    The interpreter of a relocatable build carries the library inside itself;
    the separate copy is for programs that embed Python. It goes only when the
    interpreter, and the modules that load other libraries, start without it.
    """
    libraries = list((python / "lib").glob("libpython3*"))
    if not libraries:
        return
    aside = python / "lib" / ".aside"
    aside.mkdir()
    for library in libraries:
        library.rename(aside / library.name)
    done = subprocess.run(
        [str(python / "bin" / "python3"), "-P", "-c", "import ctypes, hashlib, sqlite3, ssl, zlib"],
        check=False,
        capture_output=True,
        timeout=120,
    )
    if done.returncode != 0:
        for library in libraries:
            (aside / library.name).rename(library)
    shutil.rmtree(aside)


# What a first session imports, beyond what the command line itself does.
WARMED = "anthropic, openai, oci, oci.generative_ai_inference, mcp, httpx, pydantic"


def quiet_env(home: str) -> dict[str, str]:
    """An environment with a home of its own and only the system's programs on PATH."""
    env = {
        "HOME": home,
        "PATH": "/usr/bin:/bin",
        "LOCUS_CODE_HOME": os.path.join(home, ".locus"),
        "LOCUS_CODE_TRUST": "1",
    }
    if WINDOWS:
        # Windows keeps what a program needs to start at all in its environment.
        kept = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
        env.update({name: os.environ[name] for name in kept if name in os.environ})
        root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env.update(
            PATH=f"{root}\\System32;{root}",
            USERPROFILE=home,
            APPDATA=os.path.join(home, "AppData", "Roaming"),
            LOCALAPPDATA=os.path.join(home, "AppData", "Local"),
        )
    return env


def warm(python: Path) -> None:
    """Start it once, so that the modules a start and a first session import ship compiled.

    Nothing else is compiled ahead: the rest compiles the first time a session
    uses it, which keeps the download to a fraction of the files.
    """
    with tempfile.TemporaryDirectory(prefix="locus-code-warm-") as home:
        env = quiet_env(home)
        # Started as the launcher starts it.
        command = [str(python), "-P", "-m", "locus_code.command"]
        lines = [
            [*command, "--version"],
            [*command, "doctor"],
            [*command, "--help"],
            [*command, "-p", "-m", "demo:coder", "hello"],
            *([str(python), "-P", "-c", f"import {name}"] for name in WARMED.split(", ")),
        ]
        for line in lines:
            subprocess.run(line, env=env, cwd=home, check=False, capture_output=True, timeout=300)


# Run by the download's own Python: every module it has compiled is compiled
# again in the form that is taken as it is, whatever the time of its source.
SEAL = """\
import pathlib, py_compile, sys
ending = "." + sys.implementation.cache_tag + ".pyc"
for cache in pathlib.Path(sys.argv[1]).rglob("__pycache__"):
    for compiled in cache.glob("*" + ending):
        source = cache.parent / (compiled.name[: -len(ending)] + ".py")
        if source.is_file():
            py_compile.compile(
                str(source),
                cfile=str(compiled),
                doraise=True,
                invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
            )
"""


def seal(python: Path, home: Path) -> None:
    """Make the compiled modules of a Windows download valid wherever it is unpacked.

    A zip keeps the time of a file to two seconds and without a time zone. A
    compiled module records the time of its source to the second, so most of
    them would count as out of date on the machine the download lands on, and
    be compiled again at the first start.
    """
    done = subprocess.run(
        [str(python), "-P", "-c", SEAL, str(home)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    if done.returncode != 0:
        raise Stop(f"the compiled modules could not be sealed: {done.stderr.strip()[-400:]}")


def named_in(folders: list[Path]) -> set[str]:
    """Every ``oci.<name>`` the Python files under ``folders`` mention."""
    names: set[str] = set()
    for folder in folders:
        for source in folder.rglob("*.py") if folder.is_dir() else [folder]:
            with contextlib.suppress(OSError, UnicodeDecodeError):
                names.update(OCI_NAME.findall(source.read_text(encoding="utf-8")))
    return names


def oci_services(site: Path) -> set[str] | None:
    """Remove the OCI services nothing here uses; the names of those that stay.

    A service is a folder of the SDK with a ``models`` folder in it. What is
    kept is what the packages in :data:`OCI_USERS` name, and what the kept
    part of the SDK names in turn. None when the SDK is not installed.
    """
    oci = site / "oci"
    if not oci.is_dir():
        return None
    services = {path.name for path in oci.iterdir() if (path / "models").is_dir()}
    core = [path for path in oci.iterdir() if path.name not in services]
    kept = named_in([site / name for name in OCI_USERS]) & services
    while True:
        more = named_in([*core, *(oci / name for name in kept)]) & services
        if more <= kept:
            break
        kept |= more
    for name in services - kept:
        shutil.rmtree(oci / name)
    return kept


def oci_loads(python: Path, kept: set[str]) -> None:
    """Every kept service still imports: one that names a removed one stops the build."""
    names = ", ".join(repr(f"oci.{name}") for name in sorted(kept))
    program = f"import importlib\nfor name in ['oci', {names}]:\n importlib.import_module(name)\n"
    done = subprocess.run(
        [str(python), "-P", "-c", program],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    if done.returncode != 0:
        raise Stop(f"the slimmed OCI SDK does not import: {done.stderr.strip()[-400:]}")


def build(number: str, wheel: Path) -> Path:
    """Build the self-contained download of this machine into ``dist/``."""
    tag, node_platform = platform_tag()
    inside = TOP_WINDOWS if WINDOWS else f"locus-code-{number}-{tag}"
    say(f"The self-contained download for {tag}")
    with tempfile.TemporaryDirectory(prefix="locus-code-standalone-") as scratch:
        stage = Path(scratch) / inside
        (stage / "bin").mkdir(parents=True)
        (stage / "licenses").mkdir()
        python_into(stage, wheel)
        node_into(stage, node_platform)
        if WINDOWS:
            # With the line endings cmd reads without surprises.
            for name, text in (("bin/locus.cmd", LAUNCHER_WINDOWS), ("install.cmd", INSTALL_CMD)):
                (stage / name).write_text(text, encoding="ascii", newline="\r\n")
            shutil.copy2(INSTALLER_WINDOWS, stage / "install.ps1")
        else:
            launcher = stage / "bin" / "locus"
            launcher.write_text(LAUNCHER, encoding="utf-8")
            launcher.chmod(0o755)
            shutil.copy2(INSTALLER, stage / "install.sh")
        shutil.copy2(LICENSE, stage / "licenses" / "LICENSE.txt")
        (stage / "PLATFORM").write_text(f"{tag}\n", encoding="utf-8")
        archive_path = found(number)
        say(f"  packing {archive_path.name}")
        if WINDOWS:
            not_too_deep(stage)
            pack_zip(stage, inside, archive_path)
        else:
            with tarfile.open(archive_path, "w:gz") as archive:
                archive.add(stage, inside)
    return archive_path


def found(number: str) -> Path:
    """Where a build for this machine leaves the download."""
    kind = ".zip" if WINDOWS else ".tar.gz"
    return DIST / f"locus-code-{number}-{platform_tag()[0]}{kind}"


def depth(path: Path, stage: Path) -> int:
    """How long the path of ``path`` is inside the download, counted in characters."""
    return len(str(path.relative_to(stage)))


def not_too_deep(stage: Path) -> None:
    """Hold the files of the Windows download to the depth its installer allows for.

    Windows stops at paths of 260 characters unless a setting of the system
    says otherwise, and a Python that cannot open one of its modules fails
    in the middle of a session. A module that lies too deep stops the build.

    A compiled module lies deeper than its source, in ``__pycache__`` and
    under a longer name. One that lies too deep is left out: Python compiles
    the module when it is used, and keeps the result where the path allows.
    """
    files = [path for path in stage.rglob("*") if path.is_file()]
    left_out = 0
    for path in files:
        if path.suffix == ".pyc" and depth(path, stage) > LONGEST_WINDOWS:
            path.unlink()
            left_out += 1
    deepest = max((path for path in files if path.exists()), key=lambda path: depth(path, stage))
    length = depth(deepest, stage)
    say(f"  the longest path inside is {length} characters")
    if left_out:
        say(f"  {left_out} compiled modules lie deeper than {LONGEST_WINDOWS} and are left out")
    if length > LONGEST_WINDOWS:
        raise Stop(
            f"{deepest.relative_to(stage)} makes a path of {length} characters inside the "
            f"download, and its installer allows for {LONGEST_WINDOWS}"
        )


def pack_zip(stage: Path, inside: str, archive_path: Path) -> None:
    """Pack the files of ``stage`` into a zip, under the folder ``inside``."""
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                archive.write(path, f"{inside}/{path.relative_to(stage).as_posix()}")


def interface_starts(command: Path, cwd: Path, env: dict[str, str], seconds: float = 90.0) -> bool:
    """Start the interface on a terminal of its own and wait until a session is open."""
    import fcntl
    import pty
    import signal
    import struct
    import termios

    pid, terminal = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execve(str(command), [str(command), "--model", "demo:coder"], env)
    fcntl.ioctl(terminal, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    seen = bytearray()
    gone = [False]

    def ended() -> bool:
        if not gone[0]:
            try:
                gone[0] = os.waitpid(pid, os.WNOHANG)[0] == pid
            except OSError:
                gone[0] = True
        return gone[0]

    try:
        _read_until(terminal, seen, lambda: SESSION_OPEN in seen, seconds)
        opened = SESSION_OPEN in seen
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)
        # What it still writes is read: a program cannot end while its terminal is full.
        _read_until(terminal, seen, ended, 10.0)
    finally:
        os.close(terminal)
        if not ended():
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
            with contextlib.suppress(OSError):
                os.waitpid(pid, 0)
    return opened


def _read_until(terminal: int, seen: bytearray, done: Callable[[], bool], seconds: float) -> None:
    """Read what the terminal shows into ``seen`` until ``done`` says so, or time is up."""
    import select

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not done():
        ready, _, _ = select.select([terminal], [], [], 0.2)
        if not ready:
            continue
        try:
            chunk = os.read(terminal, 65536)
        except OSError:
            return
        if not chunk:
            return
        seen += chunk


def bare_path(scratch: Path) -> str:
    """A PATH with the system's own tools and no Python, Node.js or uv on it."""
    tools = scratch / "bare-path"
    tools.mkdir()
    for folder in ("/usr/bin", "/bin"):
        for entry in Path(folder).iterdir():
            if re.match(r"(python|node|npm|npx|uv|pip)", entry.name):
                continue
            with contextlib.suppress(OSError):
                (tools / entry.name).symlink_to(entry)
    return str(tools)


def check(
    archive_path: Path,
    number: str,
    scratch: Path,
    *,
    try_command: Callable[[Path, str, Path, dict[str, str]], None],
    clean_env: Callable[..., dict[str, str]],
) -> None:
    """Install the download in a scratch home, on a PATH without Python or Node.js, and run it."""
    if WINDOWS:
        check_windows(archive_path, number, scratch, try_command=try_command, clean_env=clean_env)
        return
    say(f"Trying {archive_path.name}")
    home = scratch / "standalone-home"
    home.mkdir()
    with tarfile.open(archive_path) as archive:
        archive.extractall(scratch / "unpacked", filter="tar")
    script = scratch / "unpacked" / archive_path.name.removesuffix(".tar.gz") / "install.sh"
    app, bin_dir = scratch / "standalone-app", scratch / "standalone-bin"
    env = clean_env(
        home,
        LOCUS_CODE_PREFIX=str(app),
        LOCUS_CODE_BIN=str(bin_dir),
        PATH=bare_path(scratch),
        TERM="xterm-256color",
        LANG="en_US.UTF-8",
    )
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "NODE_PATH", "LC_ALL"):
        env.pop(name, None)

    def said_by(command: list[str]) -> tuple[int, str]:
        done = subprocess.run(
            command, cwd=scratch, env=env, check=False, capture_output=True, text=True, timeout=900
        )
        return done.returncode, done.stdout + done.stderr

    code, said = said_by(["/bin/sh", str(script)])
    if code != 0:
        raise Stop(f"install.sh failed ({code}): {said.strip()[-600:]}")
    command = bin_dir / "locus"
    try_command(command, number, home, env)
    second_name(bin_dir / "locus-code", number, said_by)

    code, said = said_by([str(command), "doctor"])
    its_own(said, str(app / "standalone"))

    if not interface_starts(command, home / "project", env):
        raise Stop("the interface did not open a session")
    say("    locus                the interface opened a session")

    moved = scratch / "moved-app"
    shutil.move(str(app), moved)
    code, said = said_by([str(moved / "standalone" / "bin" / "locus"), "--version"])
    shutil.move(str(moved), app)
    if code != 0 or f"Locus Code {number}" not in said:
        raise Stop(f"it does not run from another folder: {said.strip()[-300:]}")
    say("    moved elsewhere      it still runs")

    code, said = said_by(["/bin/sh", str(script), "--uninstall"])
    if code != 0 or command.exists() or (bin_dir / "locus-code").exists() or app.exists():
        raise Stop(f"install.sh --uninstall left something behind: {said.strip()[-300:]}")
    say("    install.sh --uninstall   nothing left behind")
    one_line(archive_path, number, scratch, env)


def second_name(also: Path, number: str, said_by: Callable[[list[str]], tuple[int, str]]) -> None:
    """``locus-code``, the name that is only Locus Code's, is written and runs, or Stop.

    The Locus SDK's ``locus`` starts Locus Code through it where the two are
    installed apart.
    """
    code, said = said_by([str(also), "--version"])
    if code != 0 or f"Locus Code {number}" not in said:
        raise Stop(f"{also.name} does not run ({code}): {said.strip()[-300:]}")
    say(f"    {also.stem.ljust(21)}the same program, under the name that is only its own")


def its_own(said: str, place: str) -> None:
    """What ``locus doctor`` said names the Python and the Node.js under ``place``, or Stop."""
    for part in ("python", "node"):
        line = next((row for row in said.splitlines() if f" {part} " in f"{row} "), "")
        # Windows does not tell capitals from small letters in a path.
        held = place.lower() in line.lower() if WINDOWS else place in line
        if not held or "FAIL" in line:
            raise Stop(f"`locus doctor` does not run on the download's own {part}: {line.strip()}")
    say("    locus doctor         Python and Node.js are the download's own")


def sums(folder: Path) -> Path:
    """Write ``SHA256SUMS`` for the files of ``folder``, in the form ``sha256sum`` writes."""
    lines = []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name == "SHA256SUMS":
            continue
        digest = hashlib.sha256()
        with path.open("rb") as data:
            for chunk in iter(lambda: data.read(1 << 20), b""):
                digest.update(chunk)
        lines.append(f"{digest.hexdigest()}  {path.name}\n")
    listed = folder / "SHA256SUMS"
    # With the line ends sha256sum writes, on Windows too.
    listed.write_text("".join(lines), encoding="utf-8", newline="\n")
    return listed


def one_line(archive_path: Path, number: str, scratch: Path, env: dict[str, str]) -> None:
    """The one-line installer, against a release laid out in a folder of this machine."""
    released = scratch / "released" / f"locus-code-v{number}"
    released.mkdir(parents=True)
    try:
        os.link(archive_path, released / archive_path.name)
    except OSError:
        shutil.copy2(archive_path, released / archive_path.name)
    sums(released)
    app, bin_dir = scratch / "one-line-app", scratch / "one-line-bin"
    env = {
        **env,
        "LOCUS_CODE_DOWNLOADS": (scratch / "released").as_uri(),
        "LOCUS_CODE_PREFIX": str(app),
        "LOCUS_CODE_BIN": str(bin_dir),
    }
    env.pop("LOCUS_CODE_VERSION", None)

    def piped(*args: str) -> tuple[int, str]:
        done = subprocess.run(
            ["/bin/sh", "-s", "--", *args, "--version", number],
            input=ONE_LINE.read_text(encoding="utf-8"),
            cwd=scratch,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
        )
        return done.returncode, done.stdout + done.stderr

    started = time.monotonic()
    code, said = piped()
    if code != 0:
        raise Stop(f"the one-line installer failed ({code}): {said.strip()[-600:]}")
    took = time.monotonic() - started
    done = subprocess.run(
        [str(bin_dir / "locus"), "--version"],
        cwd=scratch,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    if done.returncode != 0 or f"Locus Code {number}" not in done.stdout:
        raise Stop(f"what the one-line installer installed does not run: {done.stderr[-300:]}")
    say(f"    curl ... | sh        installed in {took:.0f} s, and it runs")
    also = bin_dir / "locus-code"
    if not also.exists():
        raise Stop("the one-line installer did not write locus-code")
    code, said = piped("--uninstall")
    if code != 0 or (bin_dir / "locus").exists() or also.exists() or app.exists():
        raise Stop(f"the one-line installer's --uninstall left something: {said.strip()[-300:]}")
    say("    ... | sh -s -- --uninstall   nothing left behind")


# ------------------------------------------------------------------ Windows --


def shells() -> list[str]:
    """The PowerShells of this machine: Windows' own, and PowerShell 7 when it is installed."""
    return [shell for shell in (shutil.which("powershell"), shutil.which("pwsh")) if shell]


def bare_path_windows() -> str:
    """A PATH with the system's own tools and no Python, Node.js, uv or Git on it."""
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    folders = ("System32", "", r"System32\Wbem", r"System32\WindowsPowerShell\v1.0")
    return ";".join(os.path.join(root, folder) if folder else root for folder in folders)


def quoted(path: Path) -> str:
    """``path`` as a PowerShell string that is taken letter for letter."""
    return "'" + str(path).replace("'", "''") + "'"


def check_windows(
    archive_path: Path,
    number: str,
    scratch: Path,
    *,
    try_command: Callable[[Path, str, Path, dict[str, str]], None],
    clean_env: Callable[..., dict[str, str]],
) -> None:
    """The same on Windows: installed by ``install.ps1``, in each PowerShell of the machine.

    The PATH of the person is left alone here (``LOCUS_CODE_NO_MODIFY_PATH``):
    a check must not change the machine it runs on. The folders have short
    names: a path ends at 260 characters on Windows.
    """
    say(f"Trying {archive_path.name}")
    home = scratch / "home"
    home.mkdir()
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(scratch / "unpacked")
    script = scratch / "unpacked" / TOP_WINDOWS / "install.ps1"
    app, bin_dir = scratch / "app", scratch / "bin"
    env = clean_env(
        home,
        LOCUS_CODE_PREFIX=str(app),
        LOCUS_CODE_BIN=str(bin_dir),
        LOCUS_CODE_NO_MODIFY_PATH="1",
        PATH=bare_path_windows(),
    )
    # PSModulePath: each PowerShell then finds its own modules, as it does in
    # a new terminal. Inherited from PowerShell 7, it misleads Windows PowerShell.
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "NODE_PATH", "PSModulePath"):
        env.pop(name, None)
    said_by = teller(scratch, env)
    command = bin_dir / "locus.cmd"
    for shell in shells():
        name = Path(shell).stem
        by_file = [shell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        code, said = said_by([*by_file, str(script)])
        if code != 0:
            raise Stop(f"install.ps1 failed in {name} ({code}): {said.strip()[-600:]}")
        say(f"  installed by install.ps1 in {name}")
        try_command(command, number, home, env)
        second_name(bin_dir / "locus-code.cmd", number, said_by)
        code, said = said_by([str(command), "doctor"])
        its_own(said, str(app / "standalone"))

        moved = scratch / "moved"
        shutil.move(str(app), moved)
        code, said = said_by([str(moved / "standalone" / "bin" / "locus.cmd"), "--version"])
        shutil.move(str(moved), app)
        if code != 0 or f"Locus Code {number}" not in said:
            raise Stop(f"it does not run from another folder: {said.strip()[-300:]}")
        say("    moved elsewhere      it still runs")

        code, said = said_by([*by_file, str(script), "-Uninstall"])
        left = command.exists() or (bin_dir / "locus-code.cmd").exists() or app.exists()
        if code != 0 or left:
            raise Stop(f"install.ps1 -Uninstall left something behind: {said.strip()[-300:]}")
        say("    install.ps1 -Uninstall   nothing left behind")
    say("    the interface is not started here: this check drives no Windows console")
    one_line_windows(archive_path, number, scratch, env)


def teller(scratch: Path, env: dict[str, str]) -> Callable[[list[str] | str], tuple[int, str]]:
    """A function that runs a command in ``scratch`` and gives its status and all it said.

    A command given as one string is the line as it is typed: Windows hands
    it to the program letter for letter.
    """

    def said_by(command: list[str] | str) -> tuple[int, str]:
        done = subprocess.run(
            command,
            cwd=scratch,
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
        )
        return done.returncode, done.stdout + done.stderr

    return said_by


def one_line_windows(archive_path: Path, number: str, scratch: Path, env: dict[str, str]) -> None:
    """The one-line installer for PowerShell, against a release laid out in a folder here.

    It is run the two ways a person runs it: its text evaluated in the
    session, as ``irm ... | iex`` does, and as a script block, which is the
    form that takes options.
    """
    released = scratch / "rel" / f"locus-code-v{number}"
    released.mkdir(parents=True)
    try:
        os.link(archive_path, released / archive_path.name)
    except OSError:
        shutil.copy2(archive_path, released / archive_path.name)
    sums(released)
    app, bin_dir = scratch / "app1", scratch / "bin1"
    env = {
        **env,
        "LOCUS_CODE_DOWNLOADS": (scratch / "rel").as_uri(),
        "LOCUS_CODE_PREFIX": str(app),
        "LOCUS_CODE_BIN": str(bin_dir),
        "LOCUS_CODE_VERSION": number,
    }
    said_by = teller(scratch, env)
    text = f"(Get-Content -Raw -LiteralPath {quoted(ONE_LINE_WINDOWS)})"
    command = bin_dir / "locus.cmd"
    for shell in shells():
        name = Path(shell).stem
        run = [shell, "-NoLogo", "-NoProfile", "-Command"]
        started = time.monotonic()
        code, said = said_by([*run, f"{text} | Invoke-Expression"])
        if code != 0:
            raise Stop(f"the one-line installer failed in {name} ({code}): {said.strip()[-600:]}")
        took = time.monotonic() - started
        code, said = said_by([str(command), "--version"])
        if code != 0 or f"Locus Code {number}" not in said:
            raise Stop(f"what the one-line installer installed does not run: {said[-300:]}")
        say(f"    irm ... | iex        installed in {took:.0f} s in {name}, and it runs")
        from_every_shell(bin_dir, number, scratch, env)
        # A second time over the first, in the form that takes options.
        block = f"& ([scriptblock]::Create({text}))"
        code, said = said_by([*run, f"{block} -Version {number}"])
        if code != 0 or said_by([str(command), "--version"])[0] != 0:
            raise Stop(f"installing over the first install failed ({code}): {said.strip()[-600:]}")
        say("    installed again      over the first, and it runs")
        also = bin_dir / "locus-code.cmd"
        if not also.exists():
            raise Stop("the one-line installer did not write locus-code.cmd")
        code, said = said_by([*run, f"{block} -Uninstall"])
        if code != 0 or command.exists() or also.exists() or app.exists():
            raise Stop(f"the one-line installer's -Uninstall left something: {said.strip()[-300:]}")
        say("    ... -Uninstall       nothing left behind")


def from_every_shell(bin_dir: Path, number: str, scratch: Path, env: dict[str, str]) -> None:
    """``locus``, found on the PATH, started from each shell a person types it in.

    Its arguments arrive as they were typed, and its exit status comes back.
    """
    project = scratch / "home" / "project"
    said_by = teller(project, {**env, "PATH": f"{bin_dir};{env['PATH']}"})
    # How a line is started in each shell, and the quote that shell keeps a
    # prompt of two words together with.
    typed = {"cmd": ("cmd.exe /d /c {line}", '"')}
    for shell in shells():
        # PowerShell gives a program's exit status back only when asked to.
        start = f'"{shell}" -NoLogo -NoProfile -Command {{line}}; exit $LASTEXITCODE'
        typed[Path(shell).stem] = (start, "'")
    for name, (start, quote) in typed.items():
        code, said = said_by(start.format(line="locus --version"))
        if code != 0 or f"Locus Code {number}" not in said:
            raise Stop(f"`locus --version` in {name} said ({code}): {said.strip()[-300:]}")
        session = f"locus -p {quote}read README.md{quote} -m demo:coder"
        code, said = said_by(start.format(line=session))
        if code != 0 or "README.md" not in said:
            raise Stop(f"a session started in {name} failed ({code}): {said.strip()[-400:]}")
        code, said = said_by(start.format(line="locus --no-such-option"))
        if code != 2:
            raise Stop(f"the exit status did not come back in {name} ({code}): {said[-300:]}")
        say(f"    from {name:<16} locus answers, runs a session, and its exit status comes back")
