# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus-code sessions``: the saved sessions of a project."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _sessions(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="locus-code sessions", description="List saved sessions.")
    parser.add_argument("--all", action="store_true", help="every project, not only this directory")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)

    from locus_code.engine.store import list_sessions

    saved = list_sessions(None if args.all else Path.cwd())
    if args.json:
        # The same spelling as the result object of `-p --output-format json`.
        listed = [
            {
                "sessionId": meta.session_id,
                "cwd": meta.cwd,
                "title": meta.title,
                "model": meta.model,
                "mode": meta.mode,
                "turns": meta.turns,
                "createdAt": meta.created_at,
                "updatedAt": meta.updated_at,
                "costUsd": meta.cost_usd,
            }
            for meta in saved
        ]
        print(json.dumps(listed, indent=2))
        return 0
    if not saved:
        print("No saved sessions" + ("." if args.all else " for this directory."))
        return 0
    for meta in saved:
        where = f"  {meta.cwd}" if args.all else ""
        print(
            f"{meta.session_id[:8]}  {meta.updated_at}  {meta.turns:>3} turns  {meta.title}{where}"
        )
    print("\nResume one with:  locus-code --resume <id>")
    return 0
