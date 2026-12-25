# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A program that starts another program is never on a list of commands that run unasked.

The reader is asked for its verdict on stand-in lines. Nothing is run.
"""

from __future__ import annotations

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard import reading, readonly

#: What a wrapper may be handed: a command, with or without an option of the wrapper first.
HANDED = (["true"], ["echo", "hi"], ["-n", "true"], ["--", "true"])


def test_no_program_that_starts_another_is_harmless_or_a_read() -> None:
    starters = reading.WRAPPERS | reading.SHELLS | reading.REDEFINING | reading.PREFIXES
    for name in sorted(starters):
        for arguments in HANDED:
            assert not shellguard.harmless(name, arguments), (name, arguments)
            assert not shellguard.reads(name, arguments), (name, arguments)


def test_the_only_wrapper_on_a_list_is_there_for_its_look_up_form() -> None:
    # `command -v NAME` says where NAME is. No other wrapper has a form that starts nothing.
    assert reading.WRAPPERS & set(shellguard._HARMLESS) == {"command"}
    assert not reading.WRAPPERS & readonly.READ_ONLY
    assert not reading.WRAPPERS & shellguard._VERSIONED
    assert shellguard.harmless("command", ["-v", "git"])
    assert not shellguard.harmless("command", ["git", "status"])


@pytest.mark.parametrize(
    "line",
    [
        "arch true",
        "arch echo hi",
        "arch -x86_64 echo hi",
        "ls; arch echo hi",
    ],
)
def test_a_wrapper_in_front_of_a_command_is_not_a_read(line: str) -> None:
    assert not shellguard.reads_only(shellguard.inspect(line))
