# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Commands that only read: which programs, and with which options."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from locus_code.engine.shellguard.options import uses

#: Programs that only read, by their exact name. ``ls-backup`` and ``cat.sh``
#: are other programs.
READ_ONLY = frozenset(
    {
        "ls", "pwd", "cat", "head", "tail", "wc", "find", "grep", "rg", "file", "stat", "du",
        "df", "which", "tree", "basename", "dirname", "realpath", "date", "uname", "diff",
        "sort", "uniq", "cut", "jq", "sed", "git", "node",
    }
)  # fmt: skip


GIT_READS = frozenset(
    {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "ls-files", "blame"}
)


_SED_LONG = frozenset(
    {
        "--quiet", "--silent", "--regexp-extended", "--null-data", "--separate",
        "--unbuffered", "--posix", "--debug", "--sandbox", "--expression", "--help",
        "--version",
    }
)  # fmt: skip


_DATE_FLAGS = frozenset({"-u", "--utc", "--universal", "-R", "--rfc-email", "--rfc-2822", "-j"})


_DATE_VALUED = frozenset({"-d", "--date", "-r", "--reference", "-v", "-z"})


def _options(arguments: Sequence[str]) -> list[str]:
    """The arguments that are options: those before a ``--``, starting with ``-``."""
    out: list[str] = []
    for argument in arguments:
        if argument == "--":
            break
        if argument.startswith("-") and len(argument) > 1:
            out.append(argument)
    return out


def _short(option: str) -> str:
    """The letters of a short-option cluster (``-uo`` → ``uo``), else ``""``."""
    return option[1:] if not option.startswith("--") else ""


def _sort_reads(arguments: Sequence[str]) -> bool:
    # -o FILE and --output write a file; --compress-program names a program to run.
    return not uses(arguments, long=("--output", "--compress-program"), short="o")


def _sed_reads(arguments: Sequence[str]) -> bool:
    # In place is -i (GNU) and -I (BSD), with or without a suffix; -f reads a
    # script the check cannot see. Known printing options only.
    for option in _options(arguments):
        letters = _short(option)
        if letters:
            if any(letter not in "nErsuzle" for letter in letters):
                return False
        elif option.split("=", 1)[0] not in _SED_LONG and not option.startswith("--line-length"):
            return False
    return True


def _file_reads(arguments: Sequence[str]) -> bool:
    # -C / --compile writes a compiled magic file.
    return not uses(arguments, long=("--compile",), short="C")


def _tree_reads(arguments: Sequence[str]) -> bool:
    # -o FILE writes the listing; -R with -H writes an index into each directory.
    return not uses(arguments, long=("--output",), short="oR")


def _rg_reads(arguments: Sequence[str]) -> bool:
    # --pre and --hostname-bin name a program to run.
    return not uses(arguments, long=("--pre", "--hostname-bin"))


def _date_reads(arguments: Sequence[str]) -> bool:
    """``date`` that prints. A bare operand, ``-s`` or ``-f`` without ``-j`` sets the clock."""
    skip = False
    for argument in arguments:
        if skip:
            skip = False
            continue
        if argument.startswith("+"):
            continue
        if argument in _DATE_FLAGS or argument.startswith(("-I", "--iso-8601", "--rfc-3339")):
            continue
        if argument in _DATE_VALUED:
            skip = True
            continue
        if argument.startswith(("--date=", "--reference=")):
            continue
        return False
    return True


#: Options that make a reading subcommand write a file or start a program the
#: repository names. They are known under every spelling, for every subcommand.
_GIT_ACTS = ("--output", "--ext-diff", "--textconv")


def git_acts(rest: Sequence[str]) -> bool:
    """Whether the arguments after a git subcommand tell it to write or to start a program."""
    return uses(rest, long=_GIT_ACTS)


#: What ``git branch`` and ``git tag`` take to choose what they list. Each takes a value.
REF_FILTERS = frozenset(
    {"--contains", "--no-contains", "--merged", "--no-merged", "--points-at", "--sort", "--format"}
)


def _git_reads(arguments: Sequence[str]) -> bool:
    # The subcommand comes first: `git -c core.fsmonitor=… status` runs a program,
    # and so does `-c diff.external=…`.
    if not arguments or arguments[0] not in GIT_READS:
        return False
    return not git_acts(arguments[1:])


def _node_reads(arguments: Sequence[str]) -> bool:
    # Only `node --check FILE`: -r and --import load modules even when checking.
    if len(arguments) < 2 or arguments[0] not in ("-c", "--check"):
        return False
    return all(not a.startswith("-") for a in arguments[1:])


_CHECKS: dict[str, Callable[[Sequence[str]], bool]] = {
    "sort": _sort_reads,
    "sed": _sed_reads,
    "file": _file_reads,
    "tree": _tree_reads,
    "rg": _rg_reads,
    "date": _date_reads,
    "git": _git_reads,
    "node": _node_reads,
}


def _uniq_reads(arguments: Sequence[str]) -> bool:
    # `uniq IN OUT` writes OUT: at most one file, counting no option's value.
    files = 0
    skip = False
    for argument in arguments:
        if skip:
            skip = False
        elif argument in ("-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"):
            skip = True
        elif not argument.startswith("-") or argument == "-":
            files += 1
    return files <= 1


_CHECKS["uniq"] = _uniq_reads


def reads(name: str, arguments: Sequence[str]) -> bool:
    """Whether ``name`` is on the read-only list and is used here to read.

    These are the programs the SDK lists too. The gate asks the SDK about
    each of them as well, and both have to agree.
    """
    if name not in READ_ONLY:
        return False
    check = _CHECKS.get(name)
    return check is None or check(arguments)
