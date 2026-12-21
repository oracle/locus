# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus-code`` command.

==============================  ==============================================
``locus-code``                  the terminal interface, in this directory
``locus-code "fix the test"``   the same, starting with that prompt
``locus-code -p "..."``         one prompt, the answer printed, no interface
``locus-code login``            sign in to a model provider (``logout`` removes one)
``locus-code acp``              the engine on stdio, for an editor to drive
``locus-code sessions``         the saved sessions of this directory
``locus-code doctor``           what is installed and what is missing
``locus-code eval SUITE``       run it on a set of tasks and score the results
==============================  ==============================================

The interface is a Node.js program shipped inside this package; this command
finds Node, starts it, and tells it how to start the engine.
"""

from locus_code.cli.base import EFFORT_LEVELS
from locus_code.cli.entry import main
from locus_code.cli.node import engine_command, node_flags
from locus_code.cli.parser import build_parser
from locus_code.cli.signin import _nothing_connected

__all__ = [
    "EFFORT_LEVELS",
    "_nothing_connected",
    "build_parser",
    "engine_command",
    "main",
    "node_flags",
]
