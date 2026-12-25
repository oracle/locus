# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the lists of commands that run unasked hold, and what they leave out.

A listing of processes is one only in the forms that list no environment. A
variable is read unasked only when it is one of the dull ones, in either
shell. The reader is asked for its verdict on stand-in lines. Nothing is run.
"""

from __future__ import annotations

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard import powershell as guard


def reads(line: str) -> bool:
    return shellguard.reads_only(shellguard.inspect(line))


def reads_in_powershell(line: str) -> bool:
    return guard.reads_only(guard.inspect(line))


# -------------------------------------------------------------- processes --


@pytest.mark.parametrize(
    "line",
    [
        "ps e",
        "ps auxe",
        "ps eww",
        "ps axeww",
        "ps -E",
        "ps -axE",
        "ps aux -e",
        "ps -p 1 e",
        "ps -o pid,command e",
        "ps -u e",
        "ps aux --frobnicate",
        "ps aux $HOME",
    ],
)
def test_a_listing_of_processes_that_may_show_their_environment_is_asked_for(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "ps",
        "ps aux",
        "ps aux | grep python",
        "ps ax",
        "ps auxww",
        "ps -ef",
        "ps -e",
        "ps -A",
        "ps -p 123",
        "ps -p 123 -o pid,ppid,comm",
        "ps ax -o pid,command",
        "ps -eo pid,comm",
        "ps 123",
        "ps -ef --forest",
    ],
)
def test_a_listing_of_processes_and_their_command_lines_is_still_harmless(line: str) -> None:
    assert reads(line)


# -------------------------------------------------------------- variables --


@pytest.mark.parametrize(
    "line",
    [
        "Write-Output $env:EXAMPLE_TOKEN",
        "echo $env:EXAMPLE_TOKEN",
        "Write-Host $env:EXAMPLE_TOKEN",
        'Write-Output "token=$env:EXAMPLE_TOKEN"',
        "Join-Path $env:EXAMPLE_TOKEN x",
        "Get-Content $env:EXAMPLE_TOKEN",
        "git status; $env:EXAMPLE_TOKEN",
        "git log $env:EXAMPLE_TOKEN",
        # The drive that lists every variable with its value.
        "Get-ChildItem Env:",
        "gci env:",
        "dir Env:\\",
        "Get-Item Env:EXAMPLE_TOKEN",
        "Get-Content -Path:Env:EXAMPLE_TOKEN",
        "cd Env:; Get-ChildItem",
        "Get-ChildItem Microsoft.PowerShell.Core\\Environment::",
    ],
)
def test_under_powershell_a_variable_that_may_be_private_is_asked_for(line: str) -> None:
    read = guard.inspect(line)
    assert read.plain, (read.opaque, read.barred)
    assert not guard.reads_only(read)


@pytest.mark.parametrize(
    "line",
    [
        "Write-Output $env:PATH",
        "echo $env:USERNAME",
        'Get-Content "$env:USERPROFILE\\a.txt"',
        "Get-ChildItem $env:APPDATA",
        "Get-ChildItem $HOME",
        "git status; $LASTEXITCODE",
        "git status; $env:Path",
    ],
)
def test_under_powershell_a_dull_variable_is_still_read_unasked(line: str) -> None:
    read = guard.inspect(line)
    assert read.plain, (read.opaque, read.barred)
    assert guard.reads_only(read)


@pytest.mark.parametrize(
    "line",
    [
        "basename $EXAMPLE_TOKEN",
        "ls $EXAMPLE_TOKEN",
        'cat "$EXAMPLE_TOKEN"',
        "expr ${EXAMPLE_TOKEN}",
        'grep -c x "prefix-$EXAMPLE_TOKEN"',
        "cd $EXAMPLE_TOKEN",
        "ls $1",
        "ls; dirname $EXAMPLE_TOKEN",
        # What a command is fed counts as what it is handed.
        "tr a b <<< $EXAMPLE_TOKEN",
        'rev <<< "$EXAMPLE_TOKEN"',
    ],
)
def test_a_variable_that_may_be_private_is_asked_for_whatever_reads_it(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "ls $HOME",
        'cat "$HOME/notes.txt"',
        "ls $TMPDIR",
        "ls $APPDATA/npm",
        'echo "exit: $?"',
        # In single quotes a dollar sign is text.
        "grep -n 'a$' README.md",
        "grep -c '$EXAMPLE_TOKEN' README.md",
        # A test of a variable prints nothing of it.
        'test -n "$EXAMPLE_TOKEN" && echo set',
        '[ -z "$EXAMPLE_TOKEN" ] && echo unset',
        "tr a b <<< $HOME",
    ],
)
def test_a_dull_variable_and_a_test_of_any_variable_are_still_reads(line: str) -> None:
    assert reads(line)


def test_both_shells_show_the_same_variables_unasked() -> None:
    for name in ("HOME", "PATH", "USER", "USERPROFILE", "TEMP"):
        assert reads(f"echo ${name}"), name
        assert reads_in_powershell(f"git status; echo $env:{name}"), name
    for name in ("EXAMPLE_TOKEN", "EXAMPLE_API_KEY", "home"):
        assert not reads(f"echo ${name}"), name
    assert not reads_in_powershell("git status; echo $env:EXAMPLE_API_KEY")


# ------------------------------------------------------------------ tests --


@pytest.mark.parametrize(
    "line",
    [
        "test -v EXAMPLE",
        "[ -v EXAMPLE ]",
        "[ -R EXAMPLE ]",
        "test -n x -a -v EXAMPLE",
        "[ {-v,EXAMPLE} ]",
        "test -f *.md",
    ],
)
def test_a_test_that_has_the_shell_work_out_a_name_is_asked_for(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "test -f README.md && echo yes || echo no",
        "[ -d src ] && ls src",
        '[ -n "$HOME" ] && echo set',
        "[ $# -gt 0 ]",
        "test -e src/calc.py -a -r README.md",
        "[ a = 'b*' ]",
    ],
)
def test_a_test_of_words_and_files_is_still_harmless(line: str) -> None:
    assert reads(line)


# --------------------------------------------------------------------- jq --


@pytest.mark.parametrize(
    "line",
    [
        "jq -n env",
        "jq -n '$ENV'",
        "jq -rn '$ENV.EXAMPLE_TOKEN'",
        "jq -n 'env | keys'",
        "jq -f program.jq data.json",
        "jq --from-file program.jq data.json",
        "jq -nf program.jq",
        "jq . *.json",
    ],
)
def test_jq_told_to_print_the_environment_or_to_read_its_program_elsewhere_is_asked_for(
    line: str,
) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line", ["jq . package.json", "jq -r '.name' package.json", "cat package.json | jq '.scripts'"]
)
def test_jq_that_reads_a_file_is_still_a_read(line: str) -> None:
    assert reads(line)
