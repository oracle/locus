# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus-code worktree``: the worktrees sessions have made."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _worktree(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="locus-code worktree",
        description=(
            "The git worktrees that sessions started with --worktree work in. "
            "Without a command, they are listed."
        ),
    )
    commands = parser.add_subparsers(dest="command", metavar="{list,remove}")
    commands.add_parser("list", help="the worktrees of this repository and what each holds")
    removing = commands.add_parser("remove", help="remove a worktree and its branch")
    removing.add_argument("name", help="the worktree, as listed")
    removing.add_argument(
        "--force",
        action="store_true",
        help="also when it holds changes that are not committed or commits that are not merged",
    )
    finishing = commands.add_parser("finish")  # what the client runs when a session ends
    finishing.add_argument("path")
    args = parser.parse_args(argv)

    from locus_code.engine import worktree as worktrees

    try:
        if args.command == "finish":
            for line in worktrees.finish(Path(args.path)):
                print(line, file=sys.stderr)
            return 0
        if args.command == "remove":
            print(worktrees.remove(Path.cwd(), args.name, force=args.force))
            return 0
        found = worktrees.listing(Path.cwd())
    except worktrees.WorktreeError as exc:
        print(f"locus-code: {exc}", file=sys.stderr)
        return 2
    if not found:
        print("No worktrees. Start a session in one with:  locus-code --worktree [name]")
        return 0
    width = max(len(worktree.name) for worktree, _ in found)
    for worktree, held in found:
        what = held.describe() if held is not None else "its folder is missing"
        print(f"{worktree.name:<{width}}  {worktree.branch or '(no branch)'}  {what}")
        print(f"{'':<{width}}  {worktree.path}")
    print("\nGo back to one with:  locus-code --worktree <name> --continue")
    print("Remove one with:      locus-code worktree remove <name>")
    return 0
