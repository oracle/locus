# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Finding Node and the bundled client, and the command lines that start the client and the
engine.
"""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path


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
            [node, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        major, minor = done.stdout.strip().lstrip("v").split(".")[:2]
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def find_node() -> tuple[str | None, int | None]:
    """The ``node`` to use and its major version, or ``(None, None)``."""
    node = os.environ.get("LOCUS_CODE_NODE") or shutil.which("node")
    if not node:
        return None, None
    version = node_version(node)
    return node, version[0] if version else None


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
    """How the client starts the engine: this interpreter, this package."""
    command = [sys.executable, "-m", "locus_code.engine"]
    if model:
        command += ["--model", model]
    if mode:
        command += ["--mode", mode]
    if effort:
        command += ["--effort", effort]
    return command
