# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What "don't ask again" covers for a command that runs another.

An answer that lasts is a rule for a kind of command: ``git status``, ``npm
run build``, ``uv run pytest``. A subcommand that runs whatever follows it is
never the rule by itself, and neither is one followed by a program that runs
whatever it is handed, or by the place a command runs in. Such a line gets a
rule for exactly that line.

Nothing is run here: the tests read the rule that would be offered.
"""

from __future__ import annotations

import pytest

from locus_code.engine import shells
from locus_code.engine.permissions import always_rule_for_command

#: Lines whose first words would cover any program if they were the rule.
EXACT_ONLY = [
    "uv run python build.py",
    "uv run --with rich pytest",
    "uv run",
    "poetry run bash build.sh",
    "npm exec sh build.sh",
    "npm exec",
    "pnpm dlx",
    "bun x",
    "npx node build.js",
    "docker run ubuntu ls",
    "docker exec web ls",
    "kubectl exec pod ls",
    "conda run -n base pytest",
    "rustup run stable cargo build",
]


@pytest.mark.parametrize("line", EXACT_ONLY)
def test_a_line_that_runs_anything_gets_a_rule_for_that_line_only(line: str) -> None:
    assert always_rule_for_command(line) == (f"Bash({line})", "this exact command")


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        ("uv run pytest -q", "Bash(uv run pytest:*)"),
        ("npm run build", "Bash(npm run build:*)"),
        ("npm exec tsc", "Bash(npm exec tsc:*)"),
        ("npx tsc --noEmit", "Bash(npx tsc:*)"),
        ("go run main.go", "Bash(go run main.go:*)"),
        ("gh run list", "Bash(gh run list:*)"),
        ("git status --short", "Bash(git status:*)"),
        ("docker ps -a", "Bash(docker ps:*)"),
        ("make run", "Bash(make run:*)"),
        ("just run", "Bash(just run:*)"),
    ],
)
def test_a_kind_of_command_still_gets_a_rule_for_the_kind(line: str, rule: str) -> None:
    offered = always_rule_for_command(line)
    assert offered is not None and offered[0] == rule


def test_the_same_holds_for_a_line_that_powershell_runs() -> None:
    def rule(line: str) -> str:
        offered = always_rule_for_command(line, shells.POWERSHELL)
        assert offered is not None
        return offered[0]

    assert rule("git commit -m x") == "Bash(git commit:*)"
    assert rule("uv run pytest -q") == "Bash(uv run pytest:*)"
    for line in ("uv run python build.py", "uv run", "docker run ubuntu ls", "npx node build.js"):
        assert rule(line) == f"Bash({line})", line
