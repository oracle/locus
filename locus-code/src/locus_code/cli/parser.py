# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The arguments of ``locus``."""

from __future__ import annotations

import argparse
from importlib import metadata

from locus_code import __version__
from locus_code.cli.base import EFFORT_LEVELS, MODES, PRODUCT, PROGRAM


def version_line() -> str:
    """What ``--version`` prints: the product, and the SDK it runs on."""
    try:
        sdk = f" (Locus SDK {metadata.version('locus-sdk')})"
    except metadata.PackageNotFoundError:
        sdk = ""
    return f"{PRODUCT} {__version__}{sdk}"


_BUDGET_HELP = (
    "the most this session may spend: dollars (5), tokens ('500k tokens'), or off. "
    "No model call starts past it"
)


def _limit(word: str) -> str:
    """A spending limit as the session reads it, or the reason it is not one."""
    from locus_code.engine import budget

    try:
        budget.named_at_start(word)
    except budget.BudgetError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return word


_WORKSPACE_HELP = (
    "work somewhere else: ssh://[user@]host[:port]/absolute/folder for a folder of another "
    "machine, openshell://[gateway]/[workspace/]sandbox for an OpenShell sandbox. Files are "
    "read and changed there and commands run there, behind the same permission rules"
)


def _workspace(address: str) -> str:
    """The address of a remote workspace as the session reads it, or why it is not one."""
    from locus_code.engine import remote

    try:
        remote.parse(address)
    except remote.WorkspaceError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return address


def build_parser(sdk: frozenset[str] = frozenset()) -> argparse.ArgumentParser:
    """The parser of a session's command line. ``sdk`` names the SDK's commands for the help."""
    epilog = (
        "Commands: 'locus login' signs in to a model provider and 'locus logout' "
        "removes a sign-in; 'locus acp' runs the engine on stdio for an editor; "
        "'locus sessions' lists saved sessions; 'locus worktree' lists and removes "
        "the worktrees of sessions; 'locus code eval' runs it on a set of tasks and scores "
        "the results; 'locus doctor' checks the install; 'locus upgrade' installs the "
        "latest release."
    )
    if sdk:
        epilog += (
            " The Locus SDK's own commands are here too: "
            + ", ".join(sorted(sdk))
            + " ('locus <command> --help')."
        )
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Locus Code: a coding agent in your terminal, built on the Locus SDK.",
        epilog=epilog,
    )
    parser.add_argument("prompt", nargs="*", help="start with this prompt")
    parser.add_argument(
        "-p",
        "--print",
        dest="headless",
        action="store_true",
        help="run the prompt, print the answer and exit (no interface)",
    )
    parser.add_argument(
        "-m", "--model", help="the model, as provider:model (oci:openai.gpt-oss-120b)"
    )
    parser.add_argument("--mode", choices=MODES, help="the permission mode to start in")
    parser.add_argument(
        "--effort",
        choices=EFFORT_LEVELS,
        help="how hard the model thinks in this run, on a model that has the setting",
    )
    parser.add_argument("--budget", type=_limit, metavar="LIMIT", help=_BUDGET_HELP)
    parser.add_argument("--workspace", type=_workspace, metavar="ADDRESS", help=_WORKSPACE_HELP)
    parser.add_argument(
        "--dangerously-skip-permissions",
        action="store_true",
        help=(
            "start in the bypass-permissions mode: nothing asks first. The never-run list, "
            "your deny and ask rules and your hooks still apply. The same as --mode bypass"
        ),
    )
    parser.add_argument(
        "-c",
        "--continue",
        dest="continue_last",
        action="store_true",
        help="continue the most recent session of this directory",
    )
    parser.add_argument(
        "-r",
        "--resume",
        nargs="?",
        const=True,
        default=None,
        metavar="ID",
        help="resume a saved session: choose from a list, or name its id",
    )
    parser.add_argument(
        "--output-format",
        choices=("text", "json", "stream-json"),
        default="text",
        help="with -p: what is printed (default: text)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="with -p: do not print tool activity to standard error",
    )
    parser.add_argument(
        "--json-schema",
        metavar="SCHEMA",
        help="with -p: the answer is JSON that matches this JSON Schema (the schema, or a file)",
    )
    parser.add_argument("--cwd", help="work in this directory instead of the current one")
    parser.add_argument(
        "-w",
        "--worktree",
        nargs="?",
        const=True,
        default=None,
        metavar="NAME",
        help="work in a git worktree of its own, on its own branch: a new one, or the one named",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="log the engine and the wire to ~/.locus/logs; with -p, to standard error",
    )
    parser.add_argument("-v", "--version", action="version", version=version_line())
    return parser
