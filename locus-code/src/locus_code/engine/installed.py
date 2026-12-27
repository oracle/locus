# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How this copy of Locus Code was installed, and how an optional part is added to it.

Some features need a package that is not part of every install: the SSH
client, the OpenShell client, the OpenTelemetry packages. Which line adds one
depends on how Locus Code got onto the machine, so a session that lacks one
says the line for this install, not a line that would install into another
Python.
"""

from __future__ import annotations

import sys
from pathlib import Path

import locus_code

#: The packages each optional part needs, by the name of its extra.
PARTS: dict[str, tuple[str, ...]] = {
    "ssh": ("paramiko",),
    "openshell": ("openshell",),
    "telemetry": ("opentelemetry-sdk", "opentelemetry-exporter-otlp"),
    "serve": ("websockets",),
}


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


def adding(part: str, kind: str | None = None) -> str:
    """The sentence that says how ``part`` is added to this install.

    ``part`` is the name of an extra (:data:`PARTS`); ``kind`` is how Locus
    Code was installed, found when left out.
    """
    kind = install_kind() if kind is None else kind
    packages = " ".join(PARTS[part])
    if kind == "standalone":
        return (
            "This install brings a Python of its own, with no package installer: install "
            "Locus Code with pipx or npm to have it."
        )
    if kind == "pipx":
        return f"Add it with:  pipx inject locus-code {packages}"
    if kind == "pip":
        return f"Add it with:  pip install 'locus-code[{part}]'"
    # An engine npm set up, or a source checkout: into the Python this runs on.
    return f"Add it with:  {sys.executable} -m pip install {packages}"
