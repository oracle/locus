# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus upgrade``, and the line that says a newer Locus Code is out.

Releases are read from GitHub (``oracle/locus``), where Locus Code is tagged
``locus-code-v<version>``; the SDK's own tags in the same repository are
ignored. The answer is kept for a day in ``~/.locus/latest-release.json``.
``LOCUS_NO_UPDATE_CHECK=1`` turns the check off, and it is off in CI.

An upgrade goes the way Locus Code was installed: the one-line installer
again, ``npm install -g`` of the release's package, ``pipx`` or ``pip`` of
its wheel. A source checkout is left to git.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import locus_code
from locus_code import __version__
from locus_code.cli.base import PRODUCT
from locus_code.engine import onpath

REPOSITORY = "oracle/locus"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download"
RAW = f"https://raw.githubusercontent.com/{REPOSITORY}"
TAG_PREFIX = "locus-code-v"

CHECK_EVERY_SECONDS = 24 * 60 * 60
TIMEOUT_SECONDS = 2.0

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``(major, minor, patch)`` of a plain release number, or ``None``."""
    match = _VERSION.match(text.strip())
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def is_newer(latest: str, current: str) -> bool:
    """Whether ``latest`` is a later release than ``current``."""
    new, old = parse_version(latest), parse_version(current.split("+", 1)[0])
    return new is not None and old is not None and new > old


def latest_from(releases: list[dict[str, object]], prefix: str = TAG_PREFIX) -> str | None:
    """The highest published, non-prerelease version among ``releases`` tagged ``prefix``."""
    best: tuple[tuple[int, int, int], str] | None = None
    for release in releases:
        tag = release.get("tag_name")
        if release.get("draft") or release.get("prerelease") or not isinstance(tag, str):
            continue
        if not tag.startswith(prefix):
            continue
        number = tag[len(prefix) :]
        parsed = parse_version(number)
        if parsed is not None and (best is None or parsed > best[0]):
            best = (parsed, number)
    return None if best is None else best[1]


def _get(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "locus-code"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data: bytes = response.read()
    return data


def fetch_releases(timeout: float = TIMEOUT_SECONDS) -> list[dict[str, object]]:
    """The recent releases of the repository, as GitHub lists them."""
    data = json.loads(_get(RELEASES_API, timeout))
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def cache_path() -> Path:
    from locus_code.engine.settings import home

    return home() / "latest-release.json"


def remembered(now: float | None = None) -> tuple[str | None, bool]:
    """The last answer kept, and whether it is younger than a day. Never asks the network."""
    now = time.time() if now is None else now
    try:
        cached = json.loads(cache_path().read_text(encoding="utf-8"))
        latest = cached.get("latest")
        known = latest if isinstance(latest, str) else None
        return known, 0 <= now - float(cached["checked"]) < CHECK_EVERY_SECONDS
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, False


def refresh_in_background() -> None:
    """Look the latest release up in a process of its own, which the caller does not wait for.

    The next command reads what it found: a session never waits on GitHub.
    """
    code = "import locus_code.cli.upgrade as u; u.latest_version(refresh=True)"
    options: dict[str, object] = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        options["start_new_session"] = True
    with contextlib.suppress(OSError):
        subprocess.Popen(
            # -P: nothing is imported from the folder the session was started in.
            [sys.executable, "-P", "-c", code],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,  # type: ignore[call-overload]
        )


def latest_version(*, refresh: bool = False, now: float | None = None) -> str | None:
    """The latest release: from the cache when fresh, else from GitHub; ``None`` if unknown."""
    now = time.time() if now is None else now
    path = cache_path()
    if not refresh:
        known, fresh = remembered(now)
        if fresh:
            return known
    try:
        latest: str | None = latest_from(fetch_releases())
    except Exception:
        latest = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"checked": now, "latest": latest}), encoding="utf-8")
    except OSError:
        pass
    return latest


def checks_enabled() -> bool:
    """Whether a session may look for a newer release on its own."""
    if os.environ.get("LOCUS_NO_UPDATE_CHECK", "").strip() not in ("", "0"):
        return False
    return not os.environ.get("CI")


def notice() -> str | None:
    """The line telling the person a newer Locus Code is out, or ``None``. Never raises."""
    try:
        if not checks_enabled():
            return None
        latest, fresh = remembered()
        if not fresh:
            refresh_in_background()
    except Exception:
        return None
    if latest is None or not is_newer(latest, __version__):
        return None
    return f"{PRODUCT} {latest} is available (this is {__version__}). Run: locus upgrade"


# How it was installed ---------------------------------------------------------


def install_kind(prefix: Path | None = None, package: Path | None = None) -> str:
    """``standalone``, ``npm``, ``pipx``, ``source`` or ``pip``."""
    prefix = Path(sys.prefix) if prefix is None else prefix
    package = Path(locus_code.__file__).resolve().parent if package is None else package
    if prefix.name == "python" and (prefix.parent / "PLATFORM").is_file():
        return "standalone"
    if prefix.name == "venv" and (prefix.parent / "installed.json").is_file():
        return "npm"
    if "site-packages" not in package.parts:
        return "source"
    if "pipx" in prefix.parts:
        return "pipx"
    return "pip"


def wheel_url(version: str) -> str:
    return f"{DOWNLOADS}/{TAG_PREFIX}{version}/locus_code-{version}-py3-none-any.whl"


class NotInstalled(Exception):
    """The program an upgrade is done with was not found; the message says which."""


def _program(name: str) -> str:
    """The full path of an installer on ``PATH``, outside the folder this was started in.

    ``locus upgrade`` is run from whichever folder the person is in, and that
    may be a project nobody has trusted: a file of that name there is not
    the installer.
    """
    found = onpath.find(name)
    if found is None:
        raise NotInstalled(onpath.missing(name))
    return found


def plan(kind: str, version: str) -> list[str] | None:
    """The command that installs ``version`` for ``kind``; ``None`` means the installer.

    Raises:
        NotInstalled: ``npm`` or ``pipx`` is needed and was not found.
    """
    if kind == "npm":
        package = f"{DOWNLOADS}/{TAG_PREFIX}{version}/locus-code-{version}.tgz"
        return [_program("npm"), "install", "-g", package]
    if kind == "pipx":
        return [_program("pipx"), "install", "--force", wheel_url(version)]
    if kind == "pip":
        return [sys.executable, "-P", "-m", "pip", "install", "--upgrade", wheel_url(version)]
    return None


def _run_installer(version: str) -> int:
    """The one-line installer of ``version``, run again over this install."""
    standalone = Path(sys.prefix).parent
    if sys.platform == "win32":
        print(
            "On Windows, run in PowerShell:\n"
            f"  & ([scriptblock]::Create((irm {RAW}/{TAG_PREFIX}{version}/locus-code/install.ps1)))"
            f" -Version {version}"
        )
        return 0
    try:
        script = _get(f"{RAW}/{TAG_PREFIX}{version}/locus-code/install.sh", 30.0)
    except Exception as exc:
        print(f"locus: could not download the installer of {version}: {exc}", file=sys.stderr)
        return 1
    env = {**os.environ, "LOCUS_CODE_PREFIX": str(standalone.parent)}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "install.sh"
        path.write_bytes(script)
        # The shell of the system, by its full path: not one found from this folder.
        shell = onpath.find("sh") or "/bin/sh"
        return subprocess.call([shell, str(path), "--version", version], env=env)


def _upgrade(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="locus upgrade", description=f"Upgrade {PRODUCT} to its latest release."
    )
    parser.add_argument("--check", action="store_true", help="only say whether one is out")
    parser.add_argument("--version", dest="to_version", help="install this version instead")
    args = parser.parse_args(argv)

    target = args.to_version or latest_version(refresh=True)
    if target is None:
        print(f"locus: could not find the latest release on {RELEASES_PAGE}", file=sys.stderr)
        return 1
    if parse_version(target) is None:
        print(f"locus: not a release number: {target}", file=sys.stderr)
        return 2
    if not args.to_version and not is_newer(target, __version__):
        print(f"{PRODUCT} {__version__} is the latest release.")
        return 0
    if args.check:
        print(f"{PRODUCT} {target} is available (this is {__version__}). Run: locus upgrade")
        print(f"  {RELEASES_PAGE}/tag/{TAG_PREFIX}{target}")
        return 0

    kind = install_kind()
    if kind == "source":
        where = Path(locus_code.__file__).parent
        print(
            f"locus: this {PRODUCT} runs from a source checkout ({where}); update it with git.",
            file=sys.stderr,
        )
        return 1
    print(f"Upgrading {PRODUCT} {__version__} -> {target} ({kind} install)", flush=True)
    try:
        command = plan(kind, target)
    except NotInstalled as exc:
        print(f"locus: nothing was installed: {exc}.", file=sys.stderr)
        return 1
    if command is None:
        return _run_installer(target)
    print("  " + " ".join(command), flush=True)
    code = subprocess.call(command)
    if code == 0:
        print(f"{PRODUCT} {target} is installed.")
    return code
