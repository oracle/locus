# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A word the shell rewrites is not a word the reader has seen.

The read-only label is given on the options a program is handed. The shell
rewrites some words before the program gets them: a variable, a file-name
pattern, a brace group. For a program whose options decide whether it only
reads, a line with such a word is not labelled a read.

A program that only reads whatever it is given keeps its label: ``ls *.py``
is a read.

The lines are stand-ins. Nothing here is run: each test reads a label.
"""

from __future__ import annotations

import pytest

from locus.control import ControlPolicy, approve
from locus.control.action import resolve_action
from locus.control.shell import parse_command
from locus.harness import KIND_EXEC, KIND_READ, action_spec, classify_command
from locus.harness.labels import READER_RULES, READS_ANY_ARGUMENTS, read_only


ASK_BEFORE_COMMANDS = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)


def _decision(command: str) -> str:
    """What a policy that holds every command for a person decides for a ``bash`` call."""
    action = resolve_action(action_spec("bash", environment="dev"), "bash", {"command": command})
    return "allow" if approve(action, policy=ASK_BEFORE_COMMANDS).allowed else "ask"


def _expanded(line: str) -> tuple[str, ...]:
    (command,) = parse_command(line).commands
    return command.expanded


# ------------------------------------------------------------- the reader --


@pytest.mark.parametrize(
    ("line", "expanded"),
    [
        ("sort names.txt", ()),
        # A variable, bare or in double quotes, and the other ``$`` forms.
        ("sort $FILES", ("$FILES",)),
        ('sort "$FILES"', ("$FILES",)),
        ("sort ${FILES}", ("${FILES}",)),
        ('sort "${FILES:-names.txt}"', ("${FILES:-names.txt}",)),
        ("sort names-$N.txt", ("names-$N.txt",)),
        ('sort "$((1+1))"', ("$((1+1))",)),
        ("sort $@", ("$@",)),
        # A file-name pattern.
        ("sort *.txt", ("*.txt",)),
        ("sort names?.txt", ("names?.txt",)),
        ("sort [ab].txt", ("[ab].txt",)),
        ("sort src/*/names.txt", ("src/*/names.txt",)),
        # A brace group.
        ("sort {a,b}.txt", ("{a,b}.txt",)),
        ("sort names{1..3}.txt", ("names{1..3}.txt",)),
        ("sort a{b,{c,d}}", ("a{b,{c,d}}",)),
        # Several, in the order written; the plain words are left out.
        ("sort -u $A names.txt *.txt", ("$A", "*.txt")),
    ],
)
def test_the_reader_says_which_words_the_shell_rewrites(
    line: str, expanded: tuple[str, ...]
) -> None:
    assert _expanded(line) == expanded


@pytest.mark.parametrize(
    "line",
    [
        # Quoted or escaped, the characters are the program's to read.
        "sort '$FILES'",
        "sort \\$FILES",
        "sort '*.txt'",
        'sort "*.txt"',
        "sort \\*.txt",
        'sort "names?.txt" "[ab].txt"',
        "sort '{a,b}.txt'",
        'sort "{a,b}.txt"',
        "sort {a\\,b}.txt",
        # Braces that are not a group: nothing to choose between.
        "sort {} {a} a,b",
        "git show HEAD@{1}",
        "git show HEAD^{tree}",
    ],
)
def test_a_quoted_word_and_a_plain_brace_are_not_rewritten(line: str) -> None:
    assert _expanded(line) == ()


def test_a_command_run_by_another_keeps_its_rewritten_words() -> None:
    found = [c for c in parse_command("xargs sort $FILES names.txt").commands if c.name == "sort"]
    assert [c.expanded for c in found] == [("$FILES",)]


# -------------------------------------------------------------- the label --


NOT_A_READ = [
    # A brace group in argument position.
    "sort {a,b}.txt",
    "sort names{1..3}.txt",
    "find . {-name,notes.txt}",
    "diff a/{old,new}.txt",
    "git log {a,b}",
    # A variable in argument position, bare and in double quotes.
    "sort $FILES",
    'sort "$FILES"',
    "sort ${FILES}",
    "find $DIR -name notes.txt",
    "find . $OPTIONS",
    'find . "$OPTIONS"',
    "find . -name notes.txt $_",
    "git log $REVISION",
    'git diff "$A" "$B"',
    "uniq $FILE",
    "date $ARGUMENTS",
    "rg pattern $DIR",
    "sed -n 5p $FILE",
    "tree $DIR",
    "file $FILE",
    "node --check $FILE",
    # A file-name pattern in argument position.
    "sort *.txt",
    "sort *",
    "find . -name *.py",
    "find * -name notes.txt",
    "git diff -- *.py",
    "git log src/*.py",
    "rg pattern src/*.py",
    "sed -n 5p *.py",
    "file *",
    "tree ?",
    "diff a/[xy].txt b.txt",
    "uniq names?.txt",
    # In a pipeline or a list, one such command is enough.
    "cat names.txt | sort $OPTIONS",
    "ls; find . $OPTIONS",
]


@pytest.mark.parametrize("command", NOT_A_READ)
def test_a_rewritten_word_given_to_a_program_its_options_steer_is_not_a_read(
    command: str,
) -> None:
    assert not read_only(command)
    assert classify_command(command).kind == KIND_EXEC
    assert _decision(command) == "ask"


STILL_A_READ = [
    # Programs that only read whatever they are given.
    "ls *.py",
    "ls -la $HOME",
    "ls src/{a,b}",
    "cat *.md",
    'cat "$FILE"',
    "grep -rn pattern *.py",
    "grep pattern $FILES",
    "wc -l src/*.py",
    "head -n 5 $FILE",
    "tail -n 20 logs/*.log",
    "du -sh *",
    "stat $FILE",
    "cut -d, -f1 *.csv",
    "jq .name $FILE",
    # Quoted, the word reaches the program as written.
    "find . -name '*.py'",
    'find . -name "*.py"',
    "find . -name \\*.py",
    "rg 'a|b' src",
    "rg -g '*.py' pattern",
    "sed -n '1,5p' notes.txt",
    "git log --format='%h {a,b} $x'",
    "git ls-files '*.py'",
    "sort '$FILES'",
    # Braces and commas that are not a group.
    "git show HEAD@{1}",
    "sort -t, -k2 names.txt",
    "sed -n 1,5p notes.txt",
    # A leading tilde names a home folder: the word stays a path.
    "find ~/notes -name notes.txt",
    "git diff HEAD~2",
    # A mixed pipeline where only the any-argument readers take rewritten words.
    "cat *.txt | sort | uniq -c",
]


@pytest.mark.parametrize("command", STILL_A_READ)
def test_ordinary_reads_with_patterns_and_variables_are_still_reads(command: str) -> None:
    assert read_only(command)
    assert classify_command(command).kind == KIND_READ
    assert _decision(command) == "allow"


def test_every_program_with_a_rule_is_refused_a_rewritten_word() -> None:
    # The rule is one line for the whole table: no program in it is left out.
    lines = {
        "sed": "sed -n 5p $FILE",
        "git": "git log $FILE",
        "node": "node --check $FILE",
    }
    for program in READER_RULES:
        line = lines.get(program, f"{program} $FILE")
        assert not read_only(line), line
        assert not read_only(line.replace("$FILE", "*")), line


def test_every_any_argument_reader_keeps_its_label() -> None:
    for program in sorted(READS_ANY_ARGUMENTS):
        assert read_only(f"{program} $FILE *.txt {{a,b}}"), program
