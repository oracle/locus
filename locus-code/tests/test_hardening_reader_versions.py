# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A version question is answered unasked only by a program that answers first.

Some tools read a file of the project, and may start what it names, before
they say which version they are. The reader is asked for its verdict on
stand-in lines. Nothing is run.
"""

from __future__ import annotations

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard import powershell as guard

#: Programs that read a file of the project, and may start what it names, before they answer.
LOAD_THE_PROJECT_FIRST = (
    "pytest", "yarn", "pnpm", "cargo", "rustc", "rustup", "mvn", "gradle", "dotnet", "poetry",
)  # fmt: skip


def reads(line: str) -> bool:
    return shellguard.reads_only(shellguard.inspect(line))


def reads_in_powershell(line: str) -> bool:
    return guard.reads_only(guard.inspect(line))


@pytest.mark.parametrize("name", LOAD_THE_PROJECT_FIRST)
def test_a_program_that_loads_the_project_first_is_asked_for(name: str) -> None:
    for question in ("--version", "--help", "-V", "-v", "version"):
        assert not shellguard.harmless(name, [question]), (name, question)
    assert not reads(f"{name} --version")
    assert not reads_in_powershell(f"{name} --version")


@pytest.mark.parametrize(
    "line", ["python3 --version", "node --version", "git --version", "go version", "uv --version"]
)
def test_a_program_that_answers_first_is_still_asked_its_version_unasked(line: str) -> None:
    assert reads(line)
