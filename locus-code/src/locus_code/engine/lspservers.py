# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which language servers this machine has: what the ``lsp`` tool can start.

Without settings, the first of the usual servers found on ``PATH`` is used
for each language, and a language with no server installed is not offered.
The settings name another one, or none: see ``engine/lsp.py``.

A server is a program run on the project, not one the project brings. So a
server named without a folder is looked for outside the project.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from locus_code.engine import onpath

if TYPE_CHECKING:
    from locus_code.engine.settings import Settings

#: The usual servers of each language, in order of preference.
DEFAULT_SERVERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "python": (
        ("pyright-langserver", "--stdio"),
        ("basedpyright-langserver", "--stdio"),
        ("pylsp",),
        ("jedi-language-server",),
    ),
    "typescript": (("typescript-language-server", "--stdio"), ("vtsls", "--stdio")),
    "go": (("gopls",),),
    "rust": (("rust-analyzer",),),
    "c": (("clangd",),),
}


@dataclass(frozen=True)
class ServerSpec:
    """The server that serves one language."""

    language: str
    command: tuple[str, ...]


def find_servers(
    settings: Settings,
    which: Callable[[str], str | None] | None = None,
    *,
    project: str | os.PathLike[str] | None = None,
) -> dict[str, ServerSpec]:
    """The language servers this machine has, by language.

    A server named without a folder is one installed on ``PATH`` outside
    ``project``, the folder the session works in (left out: the folder the
    engine was started in). A command the settings spell out with its folder
    is taken as written.
    """
    configured = settings.lsp
    if configured.get("enabled") is False:
        return {}
    if which is None:
        outside = None if project is None else onpath.project(project)

        def which(name: str) -> str | None:
            if onpath.names_folder(name):
                return shutil.which(name)
            return onpath.find(name, outside=outside)

    found: dict[str, ServerSpec] = {}
    for language, candidates in DEFAULT_SERVERS.items():
        chosen = configured.get(language)
        if chosen is False:
            continue
        named = chosen.get("command") if isinstance(chosen, dict) else None
        if isinstance(named, list) and named and all(isinstance(part, str) for part in named):
            candidates = (tuple(named),)
        for command in candidates:
            if which(command[0]):
                found[language] = ServerSpec(language, tuple(command))
                break
    return found
