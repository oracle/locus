#!/usr/bin/env python3
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Build what Locus Code is installed from, and try each of them.

Locus Code is a Python package that carries its terminal client, a Node.js
program, inside it. One wheel is therefore the whole product, and the other
two things people install from are that wheel with a way to put it in place:

=====================================  =====================================
``dist/locus_code-<v>-py3-none-any.whl``  ``uv tool install``, ``pipx install``
``dist/locus-code-<v>.tgz``               ``npm install -g``: the wheel, and a
                                          ``locus`` that sets the engine up
                                          on the first run
``dist/locus-code-<v>-installer.tar.gz``  a download: the wheel and
                                          ``install.sh``
=====================================  =====================================

It runs on Windows too. ``install.sh`` is a shell script, so there the wheel
is installed with pip in its place, and ``--standalone`` builds the Windows
download, whose installers are PowerShell.

::

    python scripts/release.py            build all three into dist/
    python scripts/release.py --check    then install each in a scratch folder and run it
    python scripts/release.py --check --skip-build    try what dist/ already holds
    python scripts/release.py --version  print the version of this tree, and stop

``--standalone`` adds a fourth, for the machine the build runs on: a download
that carries a Python and a Node.js of its own, so the machine it is installed
on needs neither (``scripts/standalone.py``)::

    python scripts/release.py --standalone --check

Nothing is published: that is a step of its own, and somebody's decision.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standalone

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
NPM = ROOT / "npm"
CLIENT = ROOT / "client"
LICENSE = ROOT.parent / "LICENSE.txt"

#: What the wheel has to hold to be the whole product.
IN_THE_WHEEL = (
    "locus_code/cli/__init__.py",
    "locus_code/command.py",
    "locus_code/_client/cli.js",
    "locus_code/_client/THIRD_PARTY_LICENSES.txt",
    "locus_code/suites/locus-sdk/cases.json",
)
SCRIPTS = {"locus": "locus_code.cli:locus", "locus-code": "locus_code.cli:main"}
WINDOWS = os.name == "nt"


class Stop(Exception):
    """The build cannot go on, and why."""


def say(text: str = "") -> None:
    print(text, flush=True)


def tool(name: str) -> str:
    """The program ``name`` as this machine starts it: on Windows npm is ``npm.cmd``."""
    return shutil.which(name) or name


def run(command: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    say(f"  $ {' '.join(command)}")
    done = subprocess.run([tool(command[0]), *command[1:]], cwd=cwd, env=env, check=False)
    if done.returncode != 0:
        raise Stop(f"{command[0]} ended with status {done.returncode}")


def output(command: list[str], *, cwd: Path, env: dict[str, str]) -> tuple[int, str]:
    done = subprocess.run(
        [tool(command[0]), *command[1:]],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        # What a session prints is UTF-8, whatever the machine's own encoding is.
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    return done.returncode, done.stdout + done.stderr


# ---------------------------------------------------------------- versions --


def versions() -> dict[str, str]:
    """The version each part says it is."""

    def text(*parts: str) -> str:
        return ROOT.joinpath(*parts).read_text(encoding="utf-8")

    found = re.search(r'^__version__ = "([^"]+)"', text("src", "locus_code", "__init__.py"), re.M)
    named = re.search(r'^VERSION="([^"]+)"', text("install.sh"), re.M)
    named_there = re.search(r'^\s*\$LocusCodeVersion = "([^"]+)"', text("install.ps1"), re.M)
    return {
        # The release the one-line installers fetch.
        "install.sh": named.group(1) if named else "",
        "install.ps1": named_there.group(1) if named_there else "",
        "src/locus_code/__init__.py": found.group(1) if found else "",
        "pyproject.toml": tomllib.loads(text("pyproject.toml"))["project"]["version"],
        "client/package.json": json.loads(text("client", "package.json"))["version"],
        "npm/package.json": json.loads(text("npm", "package.json"))["version"],
    }


def version() -> str:
    """The one version of this tree; :class:`Stop` when its parts disagree."""
    said = versions()
    if len(set(said.values())) != 1 or not next(iter(said.values())):
        lines = "\n".join(f"    {where}: {value or 'none'}" for where, value in said.items())
        raise Stop(f"the parts do not agree on the version:\n{lines}")
    return next(iter(said.values()))


# ------------------------------------------------------------------- build --


def build_client() -> None:
    say("The terminal client, into the Python package")
    if not (CLIENT / "node_modules").is_dir():
        raise Stop("client/node_modules is missing: run `npm ci` in client/ first")
    run(["npm", "run", "--silent", "bundle:py"], cwd=CLIENT)


def build_python(number: str) -> Path:
    say("The wheel and the source archive")
    for old in DIST.glob("locus_code-*"):
        old.unlink()
    if shutil.which("uv"):
        run(["uv", "build", "--quiet", "--out-dir", str(DIST)])
    else:
        run([sys.executable, "-m", "build", "--outdir", str(DIST)])
    wheel = DIST / f"locus_code-{number}-py3-none-any.whl"
    if not wheel.is_file():
        raise Stop(f"the build did not write {wheel.name}")
    check_wheel(wheel)
    return wheel


def check_wheel(wheel: Path) -> None:
    """The wheel is the whole product: the client is inside, and both commands are named."""
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        missing = [name for name in IN_THE_WHEEL if name not in names]
        if missing:
            raise Stop(f"{wheel.name} lacks: {', '.join(missing)}")
        points = next(name for name in names if name.endswith(".dist-info/entry_points.txt"))
        declared = archive.read(points).decode("utf-8")
    for name, target in SCRIPTS.items():
        if f"{name} = {target}" not in declared:
            raise Stop(f"{wheel.name} does not install the command {name}")
    stray = sorted(n for n in names if n.startswith(("tests/", "client/", ".venv/")))
    if stray:
        raise Stop(f"{wheel.name} holds what it should not: {stray[0]} ...")


def build_npm(number: str, wheel: Path) -> Path:
    say("The npm package")
    engine = NPM / "engine"
    shutil.rmtree(engine, ignore_errors=True)
    engine.mkdir()
    shutil.copy2(wheel, engine / wheel.name)
    shutil.copy2(LICENSE, NPM / "LICENSE.txt")
    for old in DIST.glob("locus-code-*.tgz"):
        old.unlink()
    run(["npm", "pack", "--silent", "--pack-destination", str(DIST)], cwd=NPM)
    packed = DIST / f"locus-code-{number}.tgz"
    if not packed.is_file():
        raise Stop(f"npm pack did not write {packed.name}")
    with tarfile.open(packed) as archive:
        names = set(archive.getnames())
    for needed in (
        "package/bin/locus.js",
        "package/bin/locus-code.js",
        f"package/engine/{wheel.name}",
        "package/LICENSE.txt",
    ):
        if needed not in names:
            raise Stop(f"{packed.name} lacks {needed}")
    return packed


def build_installer(number: str, wheel: Path) -> Path:
    say("The download: the wheel and its installer")
    bundle = DIST / f"locus-code-{number}-installer.tar.gz"
    inside = f"locus-code-{number}"
    with tarfile.open(bundle, "w:gz") as archive:
        archive.add(ROOT / "scripts" / "install.sh", f"{inside}/install.sh")
        archive.add(wheel, f"{inside}/{wheel.name}")
        archive.add(LICENSE, f"{inside}/LICENSE.txt")
    return bundle


# ------------------------------------------------------------------- check --


def clean_env(home: Path, **more: str) -> dict[str, str]:
    """An environment with a home of its own and nothing of Locus Code's set."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("LOCUS_")}
    env.update(
        HOME=str(home),
        LOCUS_CODE_HOME=str(home / ".locus"),
        LOCUS_CODE_OFFLINE="1",
        LOCUS_CODE_DEMO_DELAY="0",
    )
    if WINDOWS:
        # Where Windows programs look for the home folder and keep their own files.
        roaming, local = home / "AppData" / "Roaming", home / "AppData" / "Local"
        for folder in (roaming, local):
            folder.mkdir(parents=True, exist_ok=True)
        env.update(USERPROFILE=str(home), APPDATA=str(roaming), LOCALAPPDATA=str(local))
    env.update(more)
    return env


def try_command(command: Path, number: str, home: Path, env: dict[str, str]) -> None:
    """The installed ``locus`` answers, runs a session, and still reaches the SDK."""
    project = home / "project"
    project.mkdir(parents=True, exist_ok=True)
    (project / "README.md").write_text("# Project\n\nA small calculator.\n", encoding="utf-8")

    code, said = output([str(command), "--version"], cwd=project, env=env)
    if code != 0 or f"Locus Code {number}" not in said:
        raise Stop(f"`locus --version` said: {said.strip() or code}")
    say(f"    locus --version      {said.strip().splitlines()[-1]}")

    code, said = output(
        [str(command), "-p", "read README.md", "-m", "demo:coder"], cwd=project, env=env
    )
    if code != 0 or "README.md" not in said:
        raise Stop(f"a session without the interface failed ({code}): {said.strip()[-400:]}")
    say("    locus -p ...         a session ran, with the built-in demo model")

    code, said = output([str(command), "run", "--help"], cwd=project, env=env)
    if code != 0 or "usage: locus run" not in said:
        raise Stop(f"`locus run --help` did not reach the Locus SDK ({code}): {said[:200]}")
    say("    locus run --help     the Locus SDK's own command answers")

    code, said = output([str(command), "doctor"], cwd=project, env=env)
    if "terminal client" not in said or "not built" in said:
        raise Stop(f"`locus doctor` does not find the terminal client: {said[-400:]}")
    say("    locus doctor         the terminal client is in the install")


def check_installer(bundle: Path, number: str, scratch: Path) -> None:
    say(f"Trying {bundle.name}")
    home = scratch / "installer-home"
    home.mkdir()
    with tarfile.open(bundle) as archive:
        archive.extractall(scratch / "download", filter="data")
    script = scratch / "download" / f"locus-code-{number}" / "install.sh"
    env = clean_env(
        home, LOCUS_CODE_PREFIX=str(scratch / "app"), LOCUS_CODE_BIN=str(scratch / "bin")
    )
    code, said = output(["sh", str(script)], cwd=scratch, env=env)
    if code != 0:
        raise Stop(f"install.sh failed ({code}): {said.strip()[-600:]}")
    try_command(scratch / "bin" / "locus", number, home, env)
    code, said = output(["sh", str(script), "--uninstall"], cwd=scratch, env=env)
    if code != 0 or (scratch / "bin" / "locus").exists() or (scratch / "app").exists():
        raise Stop(f"install.sh --uninstall left something behind: {said.strip()[-300:]}")
    say("    install.sh --uninstall   nothing left behind")


def check_wheel_installs(wheel: Path, number: str, scratch: Path) -> None:
    """On Windows, in the place of ``install.sh``: the wheel, installed with pip.

    The Locus SDK names a ``locus`` too, and the two share the name in one
    environment. pip installs a package after what it depends on, so the
    ``locus`` that stays is this package's; that is what ``pipx install`` does.
    """
    say(f"Trying {wheel.name}, installed with pip in an environment of its own")
    home = scratch / "wheel-home"
    home.mkdir()
    env = clean_env(home)
    venv = scratch / "venv"
    python = venv / "Scripts" / "python.exe"
    pip = [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    for command in ([sys.executable, "-m", "venv", str(venv)], [*pip, str(wheel)]):
        code, said = output(command, cwd=scratch, env=env)
        if code != 0:
            raise Stop(f"the wheel could not be installed ({code}): {said.strip()[-600:]}")
    try_command(venv / "Scripts" / "locus.exe", number, home, env)


def check_npm(packed: Path, number: str, scratch: Path) -> None:
    say(f"Trying {packed.name}")
    home = scratch / "npm-home"
    home.mkdir()
    prefix = scratch / "npm"
    env = clean_env(home)
    code, said = output(
        ["npm", "install", "--global", "--prefix", str(prefix), "--no-audit", "--no-fund",
         str(packed)],
        cwd=scratch,
        env=env,
    )  # fmt: skip
    if code != 0:
        raise Stop(f"npm install failed ({code}): {said.strip()[-600:]}")
    # npm puts a package's commands beside the prefix on Windows, and in bin/ elsewhere.
    command = prefix / "locus.cmd" if WINDOWS else prefix / "bin" / "locus"
    code, said = output([str(command), "--version"], cwd=scratch, env=env)
    if code != 0 or "Setting up Locus Code" not in said:
        raise Stop(f"the first run did not set the engine up ({code}): {said.strip()[-600:]}")
    say("    first run            the engine was set up")
    code, said = output([str(command), "--version"], cwd=scratch, env=env)
    if code != 0 or "Setting up" in said:
        raise Stop(f"the second run set the engine up again: {said.strip()[-300:]}")
    say("    second run           no set-up")
    try_command(command, number, home, env)


def check(artifacts: dict[str, Path], number: str) -> None:
    # A short name on Windows, where a path ends at 260 characters.
    scratch = Path(tempfile.mkdtemp(prefix="lc-" if WINDOWS else "locus-code-release-")).resolve()
    try:
        check_wheel(artifacts["wheel"])
        say(f"{artifacts['wheel'].name} holds the client and names both commands")
        if WINDOWS:
            check_wheel_installs(artifacts["wheel"], number, scratch)
        else:
            check_installer(artifacts["installer"], number, scratch)
        check_npm(artifacts["npm"], number, scratch)
        if "standalone" in artifacts:
            standalone.check(
                artifacts["standalone"],
                number,
                scratch,
                try_command=try_command,
                clean_env=clean_env,
            )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# -------------------------------------------------------------------- main --


def found(number: str) -> dict[str, Path]:
    """What a build of this version leaves in ``dist/``."""
    return {
        "wheel": DIST / f"locus_code-{number}-py3-none-any.whl",
        "sdist": DIST / f"locus_code-{number}.tar.gz",
        "npm": DIST / f"locus-code-{number}.tgz",
        "installer": DIST / f"locus-code-{number}-installer.tar.gz",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="install each artifact and run it")
    parser.add_argument("--skip-build", action="store_true", help="use what dist/ already holds")
    parser.add_argument(
        "--skip-client", action="store_true", help="keep the client already in the package"
    )
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="also the download with a Python and a Node.js of its own, for this machine",
    )
    parser.add_argument(
        "--version", action="store_true", help="print the version of this tree, and stop"
    )
    args = parser.parse_args(argv)
    try:
        number = version()
        if args.version:
            # The bare number: a release's workflow compares it with the tag.
            print(number)
            return 0
        say(f"Locus Code {number}")
        if not args.skip_build:
            DIST.mkdir(exist_ok=True)
            if not args.skip_client:
                build_client()
            wheel = build_python(number)
            build_npm(number, wheel)
            build_installer(number, wheel)
            if args.standalone:
                standalone.build(number, wheel)
        artifacts = found(number)
        if args.standalone:
            artifacts["standalone"] = standalone.found(number)
        missing = [path.name for path in artifacts.values() if not path.is_file()]
        if missing:
            raise Stop(f"dist/ lacks: {', '.join(missing)}")
        if args.check:
            check(artifacts, number)
    except (Stop, standalone.Stop) as stop:
        print(f"release: {stop}", file=sys.stderr)
        return 1
    say()
    for path in artifacts.values():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        say(f"  {path.stat().st_size / 1e6:6.2f} MB  {digest[:16]}  dist/{path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
