# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""mkdocs hook: redirect old page URLs to the pages that replaced them.

GitHub Pages cannot send a server redirect, so each old path gets a small
page with a canonical link and an immediate meta refresh, which search engines
treat as a permanent redirect. The pairs live in ``hooks/redirects.txt``. A
redirect page never replaces a real page, and the build fails when a target
page is missing, so a later rename cannot leave a redirect pointing nowhere.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from mkdocs.exceptions import PluginError


MAP_FILE = Path(__file__).with_name("redirects.txt")


def read_redirects(text: str) -> dict[str, str]:
    """Parse ``old new`` lines; blank lines and ``#`` comments are skipped."""
    redirects: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        entry = raw.split("#", 1)[0].strip()
        if not entry:
            continue
        parts = entry.split()
        if len(parts) != 2:
            raise PluginError(f"redirects.txt line {number}: expected 'old new', got {entry!r}")
        old, new = parts
        if old in redirects:
            raise PluginError(f"redirects.txt line {number}: {old} is listed twice")
        redirects[old] = new
    return redirects


def redirect_page(url: str) -> str:
    """Return the HTML of a page that sends the reader and crawlers to ``url``."""
    href = escape(url, quote=True)
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        "<title>Redirecting…</title>\n"
        f'<link rel="canonical" href="{href}">\n'
        f'<meta http-equiv="refresh" content="0; url={href}">\n'
        "</head>\n<body>\n"
        f'<p>This page has moved to <a href="{href}">{href}</a>.</p>\n'
        "</body>\n</html>\n"
    )


def write_redirects(site_dir: Path, site_url: str, redirects: dict[str, str]) -> int:
    """Write a redirect page for each old path; return how many were written."""
    base = site_url.rstrip("/") + "/"
    written = 0
    for old, new in redirects.items():
        if not (site_dir / new / "index.html").is_file():
            raise PluginError(f"redirect target {new} (from {old}) is not a page of the site")
        page = site_dir / old / "index.html"
        if page.exists():
            continue
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(redirect_page(base + new), encoding="utf-8")
        written += 1
    return written


def on_post_build(config: Any) -> None:
    redirects = read_redirects(MAP_FILE.read_text(encoding="utf-8"))
    write_redirects(Path(config["site_dir"]), config["site_url"], redirects)
