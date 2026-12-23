# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Links between the two sites built from this repository.

The SDK's site (``mkdocs.yml``, ``docs/``) and the Locus Code site
(``mkdocs.code.yml``, ``docs/code/``) are separate builds. ``extra.sites``
names the address of each, and ``extra.site`` says which one a config builds.

A page of one links a page of the other the way it would inside one site: a
relative path to the Markdown file. That keeps the link right where the files
are read as files. This hook turns such a link into the address of the page
on the other site:

* building ``docs/code``: ``](../concepts/hooks.md)`` becomes
  ``<sites.sdk>concepts/hooks/``;
* building ``docs``: ``](code/quickstart.md)`` becomes
  ``<sites.code>quickstart/``.

A link whose target is not a file of the other site stops the build, as a
broken link inside one site does.

A preview serves the two sites somewhere else. ``LOCUS_SDK_SITE`` and
``LOCUS_CODE_SITE`` give those addresses; the links above, the tab that leads
to the other site and the header's home link then use them.
"""

from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path
from typing import Any


#: The two sites, and the environment variable that moves each for a preview.
VARIABLES = {"sdk": "LOCUS_SDK_SITE", "code": "LOCUS_CODE_SITE"}

_LINK = re.compile(r"\]\((?!https?:|mailto:|#)([^)#\s]+\.md)(#[^)\s]*)?\)")


def address(base: str, page: str, fragment: str = "") -> str:
    """The address of ``page`` (a path under a site's docs folder) on the site at ``base``."""
    stem = page[: -len(".md")]
    if stem == "index":
        stem = ""
    elif stem.endswith("/index"):
        stem = stem[: -len("index")]
    else:
        stem += "/"
    return base.rstrip("/") + "/" + stem + fragment


def sites(config: Any) -> tuple[str, dict[str, str], dict[str, str]]:
    """Which site this build is, the addresses the config names, and the ones in force."""
    extra = config.get("extra") or {}
    this = extra.get("site")
    named = {name: str(url) for name, url in (extra.get("sites") or {}).items()}
    if this not in named or set(named) != set(VARIABLES):
        raise RuntimeError("extra.site names one of extra.sites, which are: sdk, code")
    in_force = {name: os.environ.get(VARIABLES[name]) or url for name, url in named.items()}
    return this, named, in_force


def other_site(this: str) -> str:
    return "code" if this == "sdk" else "sdk"


def on_config(config: Any) -> Any:
    this, named, in_force = sites(config)
    if in_force[this] != named[this]:
        config["extra"]["homepage"] = in_force[this]
    # For the templates: where the other site is for this build, a preview's
    # address when one is set. The footer of a home page links its sections.
    config["extra"]["other_site"] = in_force[other_site(this)]
    return config


def _links(items: Any) -> Any:
    for item in items or ():
        if getattr(item, "children", None):
            yield from _links(item.children)
        elif getattr(item, "is_link", False):
            yield item


def on_nav(nav: Any, config: Any, files: Any) -> Any:  # noqa: ARG001
    """The tab that leads to the other site follows a preview's address."""
    this, named, in_force = sites(config)
    other = other_site(this)
    for link in _links(nav.items):
        if link.url == named[other]:
            link.url = in_force[other]
    return nav


def on_page_markdown(markdown: str, page: Any, config: Any, files: Any) -> str:  # noqa: ARG001
    this, _, in_force = sites(config)
    docs = Path(config["docs_dir"])
    # Seen from a page's path: the other site's pages, and the folder they are in.
    prefix, folder = ("code/", docs / "code") if this == "sdk" else ("../", docs.parent)
    base = in_force[other_site(this)]
    here = posixpath.dirname(page.file.src_uri)

    def swap(match: re.Match[str]) -> str:
        target = posixpath.normpath(posixpath.join(here, match.group(1)))
        if not target.startswith(prefix):
            return match.group(0)
        path = target[len(prefix) :]
        if not (folder / path).is_file():
            raise RuntimeError(f"{page.file.src_uri} links {match.group(1)}, which does not exist")
        return f"]({address(base, path, match.group(2) or '')})"

    return _LINK.sub(swap, markdown)
