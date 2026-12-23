# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One name for two programs: which lines of ``locus`` are the Locus SDK's own."""

from __future__ import annotations

import argparse
import functools
import re

from locus_code.cli.base import COMMANDS, OWN, SHARED

_WORD = re.compile(r"[a-z][a-z0-9-]*")


@functools.lru_cache(maxsize=1)
def sdk_commands() -> frozenset[str]:
    """The subcommands of the Locus SDK's own ``locus`` command, read from its parser."""
    try:
        from locus.cli import build_parser as sdk_parser

        parser = sdk_parser()
    except Exception:
        return frozenset()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return frozenset(str(name) for name in action.choices)
    return frozenset()


def route(argv: list[str]) -> tuple[str, list[str]]:
    """Whose command line ``argv`` is under the name ``locus``: ``code`` or ``sdk``.

    Locus Code's: no argument, an option, a prompt, one of its own commands,
    and anything after the word ``code``. The SDK's: a line that starts with
    one of the SDK's subcommands. The SDK is asked for them only when the
    first word could be one, so that starting a session does not wait for it.
    """
    if not argv:
        return "code", argv
    first = argv[0]
    if first == OWN:
        return "code", argv[1:]
    if first in COMMANDS and first not in SHARED:
        return "code", argv
    if _WORD.fullmatch(first) and first in sdk_commands():
        return "sdk", argv
    return "code", argv
