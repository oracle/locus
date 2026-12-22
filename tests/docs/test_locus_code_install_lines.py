# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""An install line that names a release of Locus Code names the current one.

The npm and pipx routes install a file of a release by its address, and the
address carries the version twice: in the tag and in the file name. A page
that still names the last release would install the last release, so every
such line has to move with the version in ``locus-code/pyproject.toml``.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

_ADDRESS = re.compile(
    r"releases/download/locus-code-v(?P<tag>[0-9][^/\s]*)/"
    r"(?:locus-code-(?P<npm>[0-9][^/\s]*?)\.tgz|locus_code-(?P<wheel>[0-9][^/\s]*?)-py3-none-any\.whl)"
)


def _version() -> str:
    with (ROOT / "locus-code" / "pyproject.toml").open("rb") as handle:
        return str(tomllib.load(handle)["project"]["version"])


def _pages() -> list[Path]:
    pages = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    pages += [ROOT / "locus-code" / "README.md", ROOT / "locus-code" / "npm" / "README.md"]
    return pages


def test_install_lines_name_the_current_release() -> None:
    version = _version()
    found = 0
    stale: list[str] = []
    for page in _pages():
        for match in _ADDRESS.finditer(page.read_text(encoding="utf-8")):
            found += 1
            named = {match["tag"], match["npm"] or match["wheel"]}
            if named != {version}:
                stale.append(f"{page.relative_to(ROOT)}: {match.group(0)}")
    assert found, "no page gives an npm or pipx install line"
    assert stale == [], f"install lines that do not name {version}"
