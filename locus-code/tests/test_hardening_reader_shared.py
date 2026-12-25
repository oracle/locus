# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine's own read test holds without the SDK's, in both shells.

Under PowerShell a program of the system is a read on the engine's word
alone, so what ``find``, ``git branch``, ``git remote`` and ``sed`` may be
told has to be known here. The reader is asked for its verdict on stand-in
lines, with the system the test says this is. Nothing is run.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard import powershell as guard
from locus_code.engine.shellguard import readonly

FIND_ACTS = [
    "find . -name README.md -delete",
    "find . -name README.md -exec true ;",
    "find . -name README.md -exec true {{}} +",
    "find . -name README.md -execdir true ;",
    "find . -name README.md -ok true ;",
    "find . -name README.md -okdir true ;",
    "find . -name README.md -fprint {marker}",
    "find . -name README.md -fprint0 {marker}",
    "find . -name README.md -fprintf {marker} %p",
    "find . -name README.md -fls {marker}",
    # A word the list does not know is not vouched for.
    "find . -name README.md -frobnicate",
]
FIND_LOOKS = [
    "find .",
    "find . -name README.md",
    "find . -maxdepth 2 -type f -name README.md -print",
    "find . -iname readme.md -not -path ./node_modules/x -print0",
    "find src tests -newer README.md -size +1k -mtime -7",
    "find . -type d -empty -o -type f -perm -u+x",
    "find . -name README.md -printf %p",
    "find -L . -name README.md -ls",
    "find . -newermt 2026-01-01 -prune",
]
GIT_CHANGES = [
    "git branch -D old",
    "git branch -d old",
    "git branch new",
    "git branch -v new",
    "git branch -m old new",
    "git branch --move old new",
    "git branch -f new HEAD",
    "git branch --sort=refname new",
    "git branch -l new",
    "git branch --set-upstream-to=origin/main",
    "git branch --unset-upstream",
    "git branch --edit-description",
    "git remote add mirror https://git.example.invalid/x.git",
    "git remote remove mirror",
    "git remote rename mirror other",
    "git remote set-url origin https://git.example.invalid/x.git",
    "git remote prune origin",
    "git remote update",
    "git remote show origin",
]
GIT_LISTS = [
    "git branch",
    "git branch -a",
    "git branch -vv",
    "git branch -avv",
    "git branch --all --verbose",
    "git branch --show-current",
    "git branch --list",
    "git branch --list feature",
    "git branch --merged",
    "git branch --contains HEAD",
    "git branch --sort=-committerdate",
    "git remote",
    "git remote -v",
    "git remote get-url origin",
    "git remote get-url --push origin",
]
SED_ACTS = [
    "sed -n 'w {marker}' data.txt",
    "sed -n '1w {marker}' data.txt",
    "sed -n 's/a/b/w {marker}' data.txt",
    "sed -n 'W {marker}' data.txt",
    "sed -n '1e true' data.txt",
    "sed -n 's/a/true/e' data.txt",
    "sed -n -e p -e 'w {marker}' data.txt",
    "sed -n --expression='w {marker}' data.txt",
    "sed -n --expression 'w {marker}' data.txt",
    "sed -ne 'w {marker}' data.txt",
    # An option that takes the next word moves the script one word on.
    "sed -n -l 5 'w {marker}' data.txt",
    "sed -n --line-length 5 'w {marker}' data.txt",
    "sed -n -- 'w {marker}' data.txt",
]
SED_PRINTS = [
    "sed -n 1,5p data.txt",
    "sed -n '/a/p' data.txt",
    "sed -n -E 's/a+/b/p' data.txt",
    "sed -n -e 1p -e 3p data.txt",
    "sed -ne 1p data.txt",
    "sed -n --expression=1p data.txt",
    "sed -n '$p' README.md",
    "sed --version",
]


def reads(line: str) -> bool:
    return shellguard.reads_only(shellguard.inspect(line))


def test_a_sed_script_that_writes_or_runs_is_known_by_its_letters() -> None:
    for script in ("w out", "1W out", "s/a/b/w out", "1e", "s/a/b/e"):
        assert not shellguard.reads("sed", ["-n", script, "data.txt"]), script
    for script in ("p", "1,5p", "/a/p", "s/a/b/p", "$!N;P;D"):
        assert shellguard.reads("sed", ["-n", script, "data.txt"]), script


def on(monkeypatch: pytest.MonkeyPatch, windows: bool) -> None:
    for module in (guard, readonly):
        monkeypatch.setattr(module, "on_windows", lambda: windows)


@pytest.mark.parametrize("line", FIND_ACTS + GIT_CHANGES + SED_ACTS)
def test_the_engine_alone_knows_a_reader_told_to_change_something(
    line: str, tmp_path: Path
) -> None:
    assert not reads(line.format(marker=tmp_path / "marker"))


@pytest.mark.parametrize("line", FIND_LOOKS + GIT_LISTS + SED_PRINTS)
def test_the_engine_alone_knows_a_reader_used_to_read(line: str) -> None:
    assert reads(line)


@pytest.mark.parametrize("windows", [True, False])
@pytest.mark.parametrize("line", FIND_ACTS + GIT_CHANGES + SED_ACTS)
def test_under_powershell_a_reader_told_to_change_something_is_not_a_read(
    line: str, windows: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on(monkeypatch, windows)
    # PowerShell has no backslash escape and reads `{}` as a script block: neither is on these.
    read = guard.inspect(line.format(marker=tmp_path / "marker").replace(" {} +", ""))
    assert not guard.reads_only(read)


@pytest.mark.parametrize("windows", [True, False])
@pytest.mark.parametrize(
    "line",
    [
        "find . -name README.md",
        "git branch -a",
        "git branch --show-current",
        "git remote -v",
        "sed -n 1,5p data.txt",
        "git status; git log -3",
    ],
)
def test_under_powershell_a_reader_used_to_read_is_still_a_read(
    line: str, windows: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    on(monkeypatch, windows)
    read = guard.inspect(line)
    assert read.plain, (read.opaque, read.barred)
    assert guard.reads_only(read)


@pytest.mark.parametrize("line", ["", "   ", "\n", ";", '"hello"', "42", "$PSVersionTable"])
def test_under_powershell_a_line_that_starts_no_program_is_not_vouched_for(line: str) -> None:
    read = guard.inspect(line)
    assert read.programs == ()
    assert not guard.reads_only(read)


@pytest.mark.parametrize(
    "line",
    [
        "Get-Content a.txt,\\\\host\\share\\b.txt",
        "Get-Content a.txt,b.txt,//host/share/c.txt",
        "Get-Content -Path:a.txt,\\\\host\\share\\b.txt",
        "Get-Content 'a.txt','\\\\host\\share\\b.txt'",
        "Get-ChildItem .,FileSystem::\\\\host\\share",
        "Select-String x -Path a.txt,\\\\host\\share\\b.txt",
    ],
)
def test_under_powershell_every_path_of_a_list_is_tested_for_another_machine(line: str) -> None:
    read = guard.inspect(line)
    assert read.plain, (read.opaque, read.barred)
    assert not guard.reads_only(read)


def test_a_list_of_paths_on_this_machine_is_still_a_read() -> None:
    read = guard.inspect("Get-Content a.txt,b.txt,src\\c.txt")
    assert read.plain and guard.reads_only(read)
    assert not guard._reaches_out(["a.txt,b.txt", "-Path:src\\c.txt", "a/b//c.txt"])


@pytest.mark.parametrize(
    "line",
    [
        "cat //host/share/a.txt",
        "cat \\\\\\\\host\\\\share\\\\a.txt",
        "ls '\\\\host\\share'",
        "grep -r Demo //host/share",
        "head -5 README.md //host/share/a.txt",
        "wc -l --files0-from=//host/share/list",
        "cd //host/share && ls",
        "ls --hide=x,//host/share",
    ],
)
def test_in_git_bash_a_path_on_another_machine_is_not_a_read(
    line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    on(monkeypatch, windows=True)
    assert not reads(line)


@pytest.mark.parametrize(
    "line",
    [
        "cat src/a.txt",
        "grep -rn '// TODO' src",
        "grep -c // src/calc.py",
        "ls src//calc.py",
        "cat /c/Users/me/notes.txt",
    ],
)
def test_in_git_bash_a_path_on_this_machine_is_still_a_read(
    line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    on(monkeypatch, windows=True)
    assert reads(line)


def test_where_two_slashes_are_one_folder_the_path_is_a_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    on(monkeypatch, windows=False)
    assert reads("cat //host/share/a.txt")
