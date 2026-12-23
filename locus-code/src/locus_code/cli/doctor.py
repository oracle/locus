# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus doctor``: is everything a session needs in place."""

from __future__ import annotations

import argparse
import sys
from importlib import metadata
from pathlib import Path

from locus_code import __version__
from locus_code.cli.base import MIN_NODE, PRODUCT, home_problem
from locus_code.cli.node import client_path, find_node, keeps_keys, node_version


def _doctor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus doctor", description="Check the install.")
    parser.parse_args(argv)
    ok = True

    def line(good: bool | None, label: str, detail: str) -> None:
        mark = "ok  " if good else ("--  " if good is None else "FAIL")
        print(f"  {mark}  {label:<18} {detail}")

    print(f"{PRODUCT} {__version__}")
    line(True, "python", f"{sys.version.split()[0]}  ({sys.executable})")
    try:
        line(True, "locus-sdk", metadata.version("locus-sdk"))
    except metadata.PackageNotFoundError:
        ok = False
        line(False, "locus-sdk", "not installed")

    node, major = find_node()
    if node is None:
        line(
            False,
            "node",
            f"not found: the interface needs Node.js {MIN_NODE}+ (-p works without it)",
        )
        ok = False
    elif major is not None and major < MIN_NODE:
        line(False, "node", f"v{major} at {node}: version {MIN_NODE}+ is needed")
        ok = False
    elif sys.platform == "win32" and not keeps_keys(node_version(node)):
        line(False, "node", f"v{major} at {node}: 22.17+ or 24.2+ is needed in a Windows console")
        ok = False
    else:
        line(True, "node", f"v{major}  ({node})")

    client = client_path()
    if client.is_file():
        line(True, "terminal client", str(client))
    else:
        ok = False
        line(False, "terminal client", f"not built: {client}")

    problem = home_problem()
    if problem:
        ok = False
        line(False, "home", f"{problem} (set LOCUS_CODE_HOME)")

    from locus_code.engine import models
    from locus_code.engine.settings import load_settings, managed_summary, settings_files

    cwd = Path.cwd()
    settings = load_settings(cwd)
    for path in settings_files(cwd):
        line(True if str(path) in settings.sources else None, "settings", str(path))
    managed = managed_summary(settings)
    if managed is not None:
        ok = ok and settings.managed_error is None
        line(settings.managed_error is None, "administrator", managed)
    for problem in settings.problems:
        ok = False
        line(False, "settings", problem)
    try:
        model = models.choose_model(settings)
        details = models.info(model)
        window = (
            f"{details.context_window:,} token window"
            if details.context_window
            else "window unknown"
        )
        line(True, "model", f"{model}  ({window})")
    except models.ModelError as exc:
        ok = False
        line(False, "model", str(exc))

    from locus_code.engine import connections
    from locus_code.engine import login as login_mod

    signed = connections.status(settings)
    for row in login_mod.summary(signed):
        line(True if signed else None, "signed in", row)
    for problem in connections.problems():
        ok = False
        line(False, "signed in", problem)
    print("\nEverything needed is in place." if ok else "\nSomething is missing; see FAIL above.")
    return 0 if ok else 1
