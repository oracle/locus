# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The arguments of ``locus-code``."""

from __future__ import annotations

import argparse

from locus_code import __version__
from locus_code.cli.base import EFFORT_LEVELS, MODES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locus-code",
        description="Locus Code: a coding agent in your terminal, built on the Locus SDK.",
        epilog=(
            "Commands: 'locus-code login' signs in to a model provider and 'locus-code logout' "
            "removes a sign-in; 'locus-code acp' runs the engine on stdio for an editor; "
            "'locus-code sessions' lists saved sessions; 'locus-code worktree' lists and removes "
            "the worktrees of sessions; 'locus-code eval' runs it on a set of tasks and scores "
            "the results; 'locus-code doctor' checks the install."
        ),
    )
    parser.add_argument("prompt", nargs="*", help="start with this prompt")
    parser.add_argument(
        "-p",
        "--print",
        dest="headless",
        action="store_true",
        help="run the prompt, print the answer and exit (no interface)",
    )
    parser.add_argument("-m", "--model", help="the model, as provider:model (oci:openai.gpt-4.1)")
    parser.add_argument("--mode", choices=MODES, help="the permission mode to start in")
    parser.add_argument(
        "--effort",
        choices=EFFORT_LEVELS,
        help="how hard the model thinks in this run, on a model that has the setting",
    )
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
        "--debug", action="store_true", help="log the engine and the wire to ~/.locus/logs"
    )
    parser.add_argument("-v", "--version", action="version", version=f"locus-code {__version__}")
    return parser
