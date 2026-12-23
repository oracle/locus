# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Is a newer Locus SDK released, and how to upgrade to it.

The releases are read from GitHub (``oracle/locus``), whose tags for the SDK
are ``v<version>``; the same repository tags other products with other
prefixes, and those are ignored. The answer is kept for a day in
``~/.cache/locus/latest-release.json``, and it is looked up again
in a process of its own, so no command waits on the network.

``LOCUS_NO_UPDATE_CHECK=1`` turns the check off, and it is off in CI.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


REPOSITORY = "oracle/locus"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
TAG_PREFIX = "v"
PACKAGE = "locus-sdk"

#: How long a looked-up answer is trusted.
CHECK_EVERY_SECONDS = 24 * 60 * 60
#: The longest a command waits on GitHub.
TIMEOUT_SECONDS = 2.0

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(text: str) -> tuple[int, int, int] | None:
    """``(major, minor, patch)`` of a plain release number, or ``None`` for anything else."""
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


def fetch_releases(timeout: float = TIMEOUT_SECONDS) -> list[dict[str, object]]:
    """The recent releases of the repository, as GitHub lists them."""
    request = urllib.request.Request(  # noqa: S310 - a fixed https address
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"{PACKAGE}-update-check"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        data = json.load(response)
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def cache_path() -> Path:
    """Where the last answer is kept."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "locus" / "latest-release.json"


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
    code = "import locus.update as u; u.latest_version(refresh=True)"
    options: dict[str, object] = {}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        options["start_new_session"] = True
    try:
        subprocess.Popen(  # noqa: S603 - this Python, a fixed line
            [sys.executable, "-c", code],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,  # type: ignore[call-overload]
        )
    except OSError:
        pass


def latest_version(*, refresh: bool = False, now: float | None = None) -> str | None:
    """The latest released SDK version: from the cache when it is fresh, else from GitHub.

    ``None`` when it cannot be found out. A failed lookup is remembered too, so
    that an offline machine does not wait on every command.
    """
    now = time.time() if now is None else now
    path = cache_path()
    if not refresh:
        known, fresh = remembered(now)
        if fresh:
            return known
    try:
        latest: str | None = latest_from(fetch_releases())
    except Exception:  # noqa: BLE001 - no network, a rate limit, a page that is not JSON
        latest = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"checked": now, "latest": latest}), encoding="utf-8")
    except OSError:
        pass
    return latest


def checks_enabled() -> bool:
    """Whether a command may look for a newer release on its own."""
    if os.environ.get("LOCUS_NO_UPDATE_CHECK", "").strip() not in ("", "0"):
        return False
    if os.environ.get("CI"):
        return False
    return sys.stderr.isatty()


def notice(current: str) -> str | None:
    """The line telling the person a newer SDK is out, or ``None``."""
    if not checks_enabled():
        return None
    latest, fresh = remembered()
    if not fresh:
        refresh_in_background()
    if latest is None or not is_newer(latest, current):
        return None
    return (
        f"Locus SDK {latest} is available (this is {current}). "
        f"Upgrade with: locus upgrade  ({RELEASES_PAGE}/tag/{TAG_PREFIX}{latest})"
    )


def upgrade_command(version: str) -> list[str]:
    """The command that installs ``version`` of the SDK into the Python running this one."""
    requirement = f"{PACKAGE}=={version}"
    import importlib.util  # noqa: PLC0415

    if importlib.util.find_spec("pip") is None:
        uv = shutil.which("uv")
        if uv is not None:
            return [uv, "pip", "install", "--python", sys.executable, "--upgrade", requirement]
    return [sys.executable, "-m", "pip", "install", "--upgrade", requirement]


def run_upgrade(version: str) -> int:
    """Install ``version`` of the SDK; the installer's exit code."""
    code: int = subprocess.call(upgrade_command(version))  # noqa: S603 - our own argv
    return code
