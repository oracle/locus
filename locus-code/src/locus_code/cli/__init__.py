# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus`` command.

==============================  ==============================================
``locus``                       the terminal interface, in this directory
``locus "fix the test"``        the same, starting with that prompt
``locus -p "..."``              one prompt, the answer printed, no interface
``locus login``                 sign in to a model provider (``logout`` removes one)
``locus acp``                   the engine on stdio, for an editor to drive
``locus sessions``              the saved sessions of this directory
``locus doctor``                what is installed and what is missing
``locus code eval SUITE``       run it on a set of tasks and score the results
==============================  ==============================================

The interface is a Node.js program shipped inside this package; this command
finds Node, starts it, and tells it how to start the engine.

The Locus SDK installs a ``locus`` command of its own, with subcommands
(``locus run``, ``locus serve``, ...). The two share the name
(:func:`~locus_code.cli.routing.route`): a line that starts with one of the
SDK's subcommands is the SDK's, and everything else is Locus Code.
``locus code ...`` is always Locus Code, which is how its own ``eval`` is
reached. ``locus-code`` and ``python -m locus_code`` are the same program
without the sharing.
"""

from locus_code.cli.base import (
    COMMANDS,
    EFFORT_LEVELS,
    FIRST_RUN_TRIES,
    OFFICIAL,
    OWN,
    PRODUCT,
    PROGRAM,
    SHADOWED,
    SHARED,
)
from locus_code.cli.entry import locus, main
from locus_code.cli.firstrun import _first_run, _welcome
from locus_code.cli.node import engine_command, node_flags
from locus_code.cli.parser import build_parser, version_line
from locus_code.cli.routing import route, sdk_commands
from locus_code.cli.signin import _nothing_connected

__all__ = [
    "COMMANDS",
    "EFFORT_LEVELS",
    "FIRST_RUN_TRIES",
    "OFFICIAL",
    "OWN",
    "PRODUCT",
    "PROGRAM",
    "SHADOWED",
    "SHARED",
    "_first_run",
    "_nothing_connected",
    "_welcome",
    "build_parser",
    "engine_command",
    "locus",
    "main",
    "node_flags",
    "route",
    "sdk_commands",
    "version_line",
]
