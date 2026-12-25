# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A word the shell rewrites is not read as the text that was written.

A variable, a file-name pattern and a brace group outside quotes reach the
program as other words than the ones on the line. Where a program's arguments
decide whether it only reads, the reader does not vouch for such a word. Each
line is a stand-in: the reader is asked for its verdict and nothing is run.
"""

from __future__ import annotations

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard.reading import Unsettled


def reads(line: str) -> bool:
    return shellguard.reads_only(shellguard.inspect(line))


def arguments(line: str) -> tuple[str, ...]:
    return shellguard.inspect(line).programs[0][1]


@pytest.mark.parametrize(
    "line",
    [
        "find . {-name,README.md}",
        "sort {data,more}.txt",
        "sort data{1..3}.txt",
        "uniq {a,b}",
        "git log {-1,--stat}",
        "tree {-L,2}",
        "base64 {README,NOTES}.md",
        "pip list {--local,--user}",
        "hostname {-s,-f}",
    ],
)
def test_a_brace_group_in_an_argument_that_decides_is_not_a_read(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "find . -name *.md",
        "find * -name README.md",
        "sort *.txt",
        "uniq *",
        "file *",
        "rg Demo src/*.py",
        "git diff -- src/*.py",
        "sed -n 1,5p *.txt",
        "date +%s?",
        "node --check src/[ab].js",
    ],
)
def test_a_file_name_pattern_in_an_argument_that_decides_is_not_a_read(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "find . $HOME",
        "find $PWD -name README.md",
        'find . "$HOME"',
        "sort $HOME/data.txt",
        "git log ${USER}",
        'git log --author="$USER"',
        "uniq $PWD/a",
        "tree $HOME",
        "npm ls $HOME",
    ],
)
def test_a_variable_in_an_argument_that_decides_is_not_a_read(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        # In quotes the same characters are text, and the program is handed them as written.
        "find . -name '*.py'",
        'find . -name "*.md" -type f',
        "find . -name \\*.md",
        "sort 'data{1,2}.txt'",
        "git log --grep='fix*' -3",
        "sed -n '/a*b/p' data.txt",
        "rg 'Demo.*sample' src",
        # A brace group needs a comma or two dots: these are names git reads itself.
        "git show HEAD@{1}",
        "git log @{u}..HEAD",
        "git stash show stash@{0}",
        "git rev-parse HEAD^{commit}",
        # A leading tilde becomes one path and nothing else.
        "find ~/notes -name '*.md'",
        "sort ~/data.txt",
    ],
)
def test_what_reaches_the_program_as_written_is_still_a_read(line: str) -> None:
    assert reads(line)


@pytest.mark.parametrize(
    "line",
    [
        # These programs only read whatever they are handed.
        "ls *.py",
        "cat src/*.md",
        "wc -l src/*.py",
        "head -5 *.md",
        "grep -n Demo {README,NOTES}.md",
        "grep -rIl Demo --include=*.toml --include=*.md .",
        "ls -la $HOME",
        "cat $HOME/notes.txt",
        "du -sh $HOME/*",
        "stat README.md src/*",
        "echo *.md",
        "echo $HOME {a,b}",
        "cd $HOME && ls",
    ],
)
def test_a_program_that_only_reads_takes_patterns_and_dull_variables(line: str) -> None:
    assert reads(line)


def test_the_scan_marks_the_words_the_shell_rewrites() -> None:
    marked = arguments(
        'ls plain \'quo*ted\' "quo{a,b}ted" *.py {a,b} x{1..3} $HOME "$PWD" ~/x @{u}'
    )
    assert [isinstance(word, Unsettled) for word in marked] == [
        False, False, False, True, True, True, True, True, False, False,
    ]  # fmt: skip
    # A marked word is still the text that was written, for the rules that match on text.
    assert marked == ("plain", "quo*ted", "quo{a,b}ted", "*.py", "{a,b}", "x{1..3}", "$HOME",
                      "$PWD", "~/x", "@{u}")  # fmt: skip
    assert [word.variables for word in marked if isinstance(word, Unsettled)] == [
        (), (), (), ("HOME",), ("PWD",),
    ]  # fmt: skip


def test_a_brace_group_may_be_made_of_quoted_and_unquoted_parts() -> None:
    assert isinstance(arguments("ls {a,'b c'}")[0], Unsettled)
    assert isinstance(arguments("ls a{,.bak}")[0], Unsettled)
    assert not isinstance(arguments("ls '{'a,b'}'")[0], Unsettled)
    assert not isinstance(arguments("ls {a\\,b}")[0], Unsettled)


@pytest.mark.parametrize(
    "line",
    [
        "printf -v marker '%s' hi",
        "printf -vmarker hi",
        "printf {-v,marker} hi",
        "printf $HOME",
        "printf *",
        "printf -- '%s' hi",
        "printf -v PATH '%s' hi; ls",
    ],
)
def test_the_first_word_of_printf_is_its_format_written_out(line: str) -> None:
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "printf '%s\\n' done",
        'printf "%s\\n" "$HOME"',
        "printf '%s %s\\n' *.md",
        "printf hello",
        "printf '%d\\n' -5",
    ],
)
def test_printf_that_prints_is_still_harmless(line: str) -> None:
    assert reads(line)
