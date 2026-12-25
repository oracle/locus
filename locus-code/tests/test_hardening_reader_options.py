# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An option is read as that option however it is spelled.

A program takes a long option cut short, a short one inside a cluster, and a
value in the next word. Each line here is a stand-in: the reader is asked for
its verdict and nothing is run. ``{marker}`` is a path under ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus_code.engine import shellguard
from locus_code.engine.shellguard import options


def reads(line: str) -> bool:
    return shellguard.reads_only(shellguard.inspect(line))


@pytest.mark.parametrize(
    "line",
    [
        "git grep --open-files-in=true Demo",
        "git grep --op=true Demo",
        "git cat-file --textc HEAD:README.md",
        "git cat-file --filt HEAD:README.md",
        "git diff --ext",
        "git log --ext-d -1",
        "git diff --o={marker}",
        "git show --outp={marker}",
        "base64 --outp={marker} README.md",
        "base64 --out {marker} README.md",
        "pip list --outd",
        "pip list --upt",
        "pip list --extra-i https://packages.example.invalid/simple",
        "git tag --list --del v9",
        "git tag --list --forc v9 HEAD",
    ],
)
def test_an_abbreviated_long_option_is_still_read_as_that_option(line: str, tmp_path: Path) -> None:
    assert not reads(line.format(marker=tmp_path / "marker"))


@pytest.mark.parametrize(
    "line",
    [
        "git grep -nO Demo",
        "git grep -lOtrue Demo",
        "base64 -do {marker} README.md",
        "base64 -Do {marker} README.md",
        "git tag -ld v9",
        "git tag -lf v9 HEAD",
        "pip list -lo",
    ],
)
def test_a_short_option_inside_a_cluster_is_still_read_as_that_option(
    line: str, tmp_path: Path
) -> None:
    assert not reads(line.format(marker=tmp_path / "marker"))


@pytest.mark.parametrize(
    "line",
    [
        # The short spelling of an option a check knew by its long name only.
        "pip list -o",
        "pip list -u",
        "pip list -i https://packages.example.invalid/simple",
        # An option that does not ask for a listing leaves a bare word to be created.
        "git tag --sort=refname v9",
        "git tag --format='%(refname)' v9",
        "git tag --column v9",
        # The value of the option before it is not the end of the options.
        "sort -T -- -o {marker} data.txt",
        "git tag --sort -l v9",
    ],
)
def test_an_option_is_read_wherever_it_stands_and_whatever_it_is_spelled(
    line: str, tmp_path: Path
) -> None:
    assert not reads(line.format(marker=tmp_path / "marker"))


@pytest.mark.parametrize(
    "line",
    [
        "git grep -n Demo",
        "git grep -e Demo --and -e sample",
        "git cat-file -p HEAD",
        "git cat-file -t HEAD",
        "git cat-file blob HEAD:README.md",
        "git cat-file --batch-check",
        "git log --oneline -5",
        "git diff --stat --exit-code",
        "git show --stat HEAD",
        "base64 README.md",
        "base64 -d data.b64",
        "base64 -w0 README.md",
        "base64 -w 0 README.md",
        "base64 --decode data.b64",
        "pip list",
        "pip list --format=json",
        "pip list --format json --local",
        "pip show -f locus-sdk",
        "pip freeze --local",
        "git tag",
        "git tag -l",
        "git tag --list 'v1.*'",
        "git tag -l -n5 'v1.*'",
        "git tag -n",
        "git tag --contains HEAD",
        "git tag --sort=-creatordate",
        "git tag --sort -creatordate --list 'v*'",
        "git tag --points-at HEAD",
        "sort -u -k2,2 -t: data.txt",
        "sort --unique data.txt",
        "tree -L 2 -I node_modules",
        "file --mime-type README.md",
    ],
)
def test_the_ordinary_spellings_still_read(line: str) -> None:
    assert reads(line)


def test_a_long_option_is_known_in_full_cut_short_and_with_its_value() -> None:
    barred = {"long": ("--output",), "short": "o"}
    for word in ("--output", "--output=x", "--outp", "--o", "--o=x", "-o", "-ox", "-uo", "-nuo"):
        assert options.may_be(word, **barred), word
    # A longer name that begins with it is taken for it too: the cost is a question.
    assert options.may_be("--output-indicator-new=x", **barred)
    for word in ("--oneline", "--only-matching", "-u", "-k2", "--", "-", "o", "out.txt"):
        assert not options.may_be(word, **barred), word


def test_an_allow_list_takes_exact_spellings_only() -> None:
    known = {"flags": frozenset({"-l", "--list"}), "valued": frozenset({"--sort"})}
    assert options.only(["-l", "--sort", "-x", "--sort=name", "word"], **known)
    assert options.only([], **known)
    for unknown in ("--lis", "-lx", "--list=x", "--sorted", "-s"):
        assert not options.only([unknown], **known), unknown
    # The word after an option that takes a value is its value, not an option or an operand.
    taken = options.taken(["--sort", "-l", "word"], **known)
    assert taken is not None
    assert taken.options == ("--sort",) and taken.operands == ("word",)
