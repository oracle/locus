# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Finding Node and the bundled client, and the command lines that start the client and the
engine.
"""

from __future__ import annotations

import functools
import os
import subprocess
import sys
from pathlib import Path

from locus_code.cli.base import MIN_NODE
from locus_code.engine import onpath


def client_path() -> Path:
    """Where the built terminal client lives inside the package."""
    override = os.environ.get("LOCUS_CODE_CLIENT")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parent.parent / "_client" / "cli.js"


@functools.cache
def node_version(node: str) -> tuple[int, int] | None:
    """The major and minor version of ``node``, or ``None`` when it does not say."""
    try:
        done = subprocess.run(
            [node, "--version"],
            capture_output=True,
            # Not the code page of the system, which is what Windows would read it in.
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        major, minor = done.stdout.strip().lstrip("v").split(".")[:2]
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


#: The first release of each line of Node.js that reads a Windows console as it
#: is typed in. An earlier one hands Shift+Tab over as Tab, drops the marks
#: around a paste, and leaves the console's modes changed when it ends.
KEEPS_KEYS_ON_WINDOWS = {22: 17, 24: 2}


def keeps_keys(version: tuple[int, int] | None) -> bool:
    """Whether a Node.js of this version reads the keys of a Windows console right."""
    if version is None:
        return True  # it does not say: not refused on a guess
    major, minor = version
    if major > max(KEEPS_KEYS_ON_WINDOWS):
        return True
    first = KEEPS_KEYS_ON_WINDOWS.get(major)
    return first is not None and minor >= first


def find_node() -> tuple[str | None, int | None]:
    """The ``node`` to use and its major version, or ``(None, None)``.

    The one ``LOCUS_CODE_NODE`` names, or the one on ``PATH`` outside the
    folder Locus Code was started in: that folder may be a project nobody has
    trusted yet, and the interface is started before the question is asked.
    """
    node = os.environ.get("LOCUS_CODE_NODE") or onpath.find("node")
    if not node:
        return None, None
    version = node_version(node)
    return node, version[0] if version else None


def interface() -> tuple[str, str]:
    """The Node.js that runs the interface, and why it cannot start (``""`` when it can)."""
    client = client_path()
    if not client.is_file():
        return "", (
            "locus: the terminal client is not built into this install.\n"
            f"  expected: {client}\n"
            "  From a source checkout, build it with:\n"
            "      cd client && npm install && npm run bundle:py\n"
            '  Without it you can still run one prompt:  locus -p "..."'
        )
    node, major = find_node()
    if node is None:
        kept_out = onpath.passed_over("node")
        if kept_out is not None:
            return "", (
                f"locus: the only Node.js on PATH is {kept_out}, inside the folder locus was "
                "started in.\n"
                "  A program in that folder is not started by its name. Set LOCUS_CODE_NODE to "
                "the node binary to use it,\n"
                "  or install Node.js outside the folder.\n"
                '  Without it you can still run one prompt:  locus -p "..."'
            )
        return "", (
            f"locus: Node.js {MIN_NODE} or newer is needed for the terminal interface and "
            "was not found on PATH.\n"
            "  Install it from https://nodejs.org, or set LOCUS_CODE_NODE to the node binary.\n"
            '  Without it you can still run one prompt:  locus -p "..."'
        )
    if major is not None and major < MIN_NODE:
        return "", (
            f"locus: {node} is Node.js {major}; version {MIN_NODE} or newer is needed.\n"
            "  Install a newer one from https://nodejs.org, or set LOCUS_CODE_NODE to its binary."
        )
    version = node_version(node)
    if sys.platform == "win32" and not keeps_keys(version):
        return "", (
            f"locus: {node} is Node.js {'.'.join(map(str, version or ()))}, which loses keys in "
            "a Windows console:\n"
            "  Shift+Tab and a paste do not arrive, and the console is left changed.\n"
            "  Install Node.js 22.17 or newer, or 24.2 or newer, from https://nodejs.org,\n"
            "  or set LOCUS_CODE_NODE to its binary.\n"
            '  Without it you can still run one prompt:  locus -p "..."'
        )
    return node, ""


def node_flags(version: tuple[int, int] | None) -> list[str]:
    """Node options for the interface.

    SIGUSR1 makes Node start its inspector: a debug port opens and a line is
    printed over the screen. The option that turns this off exists from Node
    22.14 and 23.7; an older Node would refuse to start with it.
    """
    if version is None:
        return []
    major, minor = version
    if major > 23 or (major == 23 and minor >= 7) or (major == 22 and minor >= 14):
        return ["--disable-sigusr1"]
    return []


def engine_command(model: str | None, mode: str | None, effort: str | None = None) -> list[str]:
    """How the client starts the engine: this interpreter, this package.

    The client starts it in the project folder. ``-P`` keeps that folder off
    the module path, so a file there named like a module is never imported in
    place of the real one.
    """
    command = [sys.executable, "-P", "-m", "locus_code.engine"]
    if model:
        command += ["--model", model]
    if mode:
        command += ["--mode", mode]
    if effort:
        command += ["--effort", effort]
    return command
