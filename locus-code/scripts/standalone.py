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

The Python is the relocatable build that ``uv`` downloads; Node.js is the
official build from nodejs.org, checked against the SHA-256 published with it.
Both are for the machine the build runs on: a macOS archive is built on macOS,
a Linux one on Linux.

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
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
LICENSE = ROOT.parent / "LICENSE.txt"
INSTALLER = ROOT / "scripts" / "standalone-install.sh"
ONE_LINE = ROOT / "install.sh"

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

SYSTEMS = {"Darwin": ("macos", "darwin"), "Linux": ("linux", "linux")}
MACHINES = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}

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
exec "$HERE/python/bin/python3" -m locus_code.command "$@"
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
    return f"{ours}-{MACHINES[machine]}", f"{theirs}-{MACHINES[machine]}"


def node_file(sums: str, node_platform: str) -> tuple[str, str]:
    """The Node.js archive for ``node_platform`` in a ``SHASUMS256.txt``: its name and SHA-256."""
    wanted = re.compile(rf"^([0-9a-f]{{64}})\s+(node-v[\d.]+-{re.escape(node_platform)}\.tar\.gz)$")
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
    """Put the ``node`` binary and its license from the archive ``data`` into ``stage``."""
    if hashlib.sha256(data).hexdigest() != digest:
        raise Stop("the Node.js archive does not match the SHA-256 published with it")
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


def python_into(stage: Path, wheel: Path) -> None:
    """A relocatable Python in ``stage``, with the wheel and what it depends on installed in it."""
    say("A Python of its own, with Locus Code installed in it")
    if not shutil.which("uv"):
        raise Stop("uv is needed to fetch a relocatable Python: https://docs.astral.sh/uv/")
    with tempfile.TemporaryDirectory(prefix="locus-code-python-") as fetched:
        # --no-bin: nothing is linked into the builder's own ~/.local/bin.
        run(["uv", "python", "install", PYTHON, "--install-dir", fetched, "--no-bin", "--quiet"])
        trees = [
            path
            for path in Path(fetched).iterdir()
            if path.is_dir() and not path.is_symlink() and path.name.startswith("cpython-")
        ]
        if len(trees) != 1:
            raise Stop("uv did not leave one Python where it was asked to")
        shutil.copytree(trees[0], stage / "python", symlinks=True)
    python = stage / "python" / "bin" / "python3"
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
        ]
    )
    prune(stage / "python")
    for library in (stage / "python" / "lib").glob("python3.*"):
        oci = library / "site-packages" / "oci"
        if oci.is_dir():
            oci_loads(python, {path.name for path in oci.iterdir() if (path / "models").is_dir()})
    drop_unused_library(stage / "python")
    warm(python)
    library = next((stage / "python" / "lib").glob("python3.*"), None)
    license_file = library / "LICENSE.txt" if library is not None else None
    if license_file is not None and license_file.is_file():
        (stage / "licenses").mkdir(exist_ok=True)
        shutil.copy2(license_file, stage / "licenses" / "python.txt")


def prune(python: Path) -> None:
    """Take out what would not work in another place, and what no session uses."""
    for entry in (python / "bin").iterdir():
        # A script names the folder it was installed in on its first line.
        if entry.is_file() and not entry.is_symlink() and entry.read_bytes()[:2] == b"#!":
            entry.unlink()
    for pattern in EXTRAS:
        for extra in python.glob(pattern):
            if extra.is_dir() and not extra.is_symlink():
                shutil.rmtree(extra, ignore_errors=True)
            else:
                extra.unlink(missing_ok=True)
    for library in (python / "lib").glob("python3.*"):
        for name in PRUNED:
            shutil.rmtree(library / name, ignore_errors=True)
        for module in (library / "lib-dynload").glob("_tkinter*"):
            module.unlink()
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
        [str(python / "bin" / "python3"), "-c", "import ctypes, hashlib, sqlite3, ssl, zlib"],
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


def warm(python: Path) -> None:
    """Start it once, so that the modules a start and a first session import ship compiled.

    Nothing else is compiled ahead: the rest compiles the first time a session
    uses it, which keeps the download to a fraction of the files.
    """
    with tempfile.TemporaryDirectory(prefix="locus-code-warm-") as home:
        env = {
            "HOME": home,
            "PATH": "/usr/bin:/bin",
            "LOCUS_CODE_HOME": f"{home}/.locus",
            "LOCUS_CODE_TRUST": "1",
        }
        command = [str(python), "-m", "locus_code.command"]
        lines = [
            [*command, "--version"],
            [*command, "doctor"],
            [*command, "--help"],
            [*command, "-p", "-m", "demo:coder", "hello"],
            *([str(python), "-c", f"import {name}"] for name in WARMED.split(", ")),
        ]
        for line in lines:
            subprocess.run(line, env=env, cwd=home, check=False, capture_output=True, timeout=300)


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
        [str(python), "-c", program], check=False, capture_output=True, text=True, timeout=600
    )
    if done.returncode != 0:
        raise Stop(f"the slimmed OCI SDK does not import: {done.stderr.strip()[-400:]}")


def build(number: str, wheel: Path) -> Path:
    """Build the self-contained download of this machine into ``dist/``."""
    tag, node_platform = platform_tag()
    inside = f"locus-code-{number}-{tag}"
    say(f"The self-contained download for {tag}")
    with tempfile.TemporaryDirectory(prefix="locus-code-standalone-") as scratch:
        stage = Path(scratch) / inside
        (stage / "bin").mkdir(parents=True)
        (stage / "licenses").mkdir()
        python_into(stage, wheel)
        node_into(stage, node_platform)
        launcher = stage / "bin" / "locus"
        launcher.write_text(LAUNCHER, encoding="utf-8")
        launcher.chmod(0o755)
        shutil.copy2(INSTALLER, stage / "install.sh")
        shutil.copy2(LICENSE, stage / "licenses" / "LICENSE.txt")
        (stage / "PLATFORM").write_text(f"{tag}\n", encoding="utf-8")
        archive_path = DIST / f"{inside}.tar.gz"
        say(f"  packing {archive_path.name}")
        with tarfile.open(archive_path, "w:gz") as archive:
            archive.add(stage, inside)
    return archive_path


def found(number: str) -> Path:
    """Where a build for this machine leaves the download."""
    return DIST / f"locus-code-{number}-{platform_tag()[0]}.tar.gz"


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

    code, said = said_by([str(command), "doctor"])
    place = str(app / "standalone")
    for part in ("python", "node"):
        line = next((row for row in said.splitlines() if f" {part} " in f"{row} "), "")
        if place not in line or "FAIL" in line:
            raise Stop(f"`locus doctor` does not run on the download's own {part}: {line.strip()}")
    say("    locus doctor         Python and Node.js are the download's own")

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
    if code != 0 or command.exists() or app.exists():
        raise Stop(f"install.sh --uninstall left something behind: {said.strip()[-300:]}")
    say("    install.sh --uninstall   nothing left behind")
    one_line(archive_path, number, scratch, env)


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
    listed.write_text("".join(lines), encoding="utf-8")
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
    code, said = piped("--uninstall")
    if code != 0 or (bin_dir / "locus").exists() or app.exists():
        raise Stop(f"the one-line installer's --uninstall left something: {said.strip()[-300:]}")
    say("    ... | sh -s -- --uninstall   nothing left behind")
