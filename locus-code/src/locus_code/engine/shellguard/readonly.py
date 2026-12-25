# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Commands that only read: which programs, and with which options.

Each check answers on its own. Where commands run in ``sh`` the gate asks the
SDK as well and both have to agree. Where they run in PowerShell this module
is the only reader of a program of the system, so nothing here leans on a
second opinion.

Three rules hold for every program on the list:

- An argument that reads a variable other than the dull ones is not a read:
  the program may print the value.
- Where a program's arguments decide whether it only reads, an argument the
  shell rewrites first (:class:`~locus_code.engine.shellguard.reading.Unsettled`)
  is not a read: the check would be reading words the program never sees.
- On Windows, an argument that names a path on another machine is not a read.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from locus_code.engine.shellguard.options import taken, uses
from locus_code.engine.shellguard.reading import names_another_machine, settled, shows_only_dull
from locus_code.engine.winpaths import on_windows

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


def reaches_another_machine(arguments: Sequence[str]) -> bool:
    """Whether, on Windows, an argument of a POSIX line names a path on another machine.

    Git Bash hands ``//host/share`` to Windows as a share. Elsewhere two
    slashes are one, and the path is a local one.
    """
    return on_windows() and any(names_another_machine(argument) for argument in arguments)


# ------------------------------------------------------------------- find --

#: What ``find`` may be told and still only look: where to look, which files
#: to keep and how to print them. Its other words run a program, delete, or
#: write a file, and a word that is not here is not vouched for.
_FIND_LOOKS = frozenset(
    {
        "-H", "-L", "-P", "-E", "-X", "-d", "-s", "-x", "-depth", "-maxdepth", "-mindepth",
        "-mount", "-xdev", "-follow", "-daystart", "-noleaf", "-regextype", "-warn", "-nowarn",
        "-ignore_readdir_race", "-noignore_readdir_race", "-name", "-iname", "-path", "-ipath",
        "-wholename", "-iwholename", "-lname", "-ilname", "-regex", "-iregex", "-type", "-xtype",
        "-size", "-empty", "-newer", "-anewer", "-cnewer", "-mnewer", "-Bnewer", "-mtime",
        "-atime", "-ctime", "-Btime", "-mmin", "-amin", "-cmin", "-Bmin", "-used", "-user",
        "-group", "-uid", "-gid", "-nouser", "-nogroup", "-perm", "-readable", "-writable",
        "-executable", "-links", "-inum", "-samefile", "-fstype", "-flags", "-true", "-false",
        "-not", "-a", "-and", "-o", "-or", "-print", "-print0", "-printf", "-ls", "-prune",
        "-quit",
    }
)  # fmt: skip


#: ``-newermt`` and its kin, and a number given as a value: ``-mtime -7``, ``-size -10k``.
_FIND_ALSO = re.compile(r"-newer[aBcm][aBcmt]|-O[0-3]|-\d[\dA-Za-z]*")


def _find_reads(arguments: Sequence[str]) -> bool:
    """``find`` that only looks: each word that starts with a dash is known to only look."""
    is_mode = False
    for argument in arguments:
        if is_mode:
            is_mode = False  # the mode after -perm: -u+x, -644
        elif argument == "-perm":
            is_mode = True
        elif argument.startswith("-") and len(argument) > 1 and not _find_looks(argument):
            return False
    return True


def _find_looks(word: str) -> bool:
    return word in _FIND_LOOKS or _FIND_ALSO.fullmatch(word) is not None


# -------------------------------------------------------------------- sed --

_SED_LONG = frozenset(
    {
        "--quiet", "--silent", "--regexp-extended", "--null-data", "--separate",
        "--unbuffered", "--posix", "--debug", "--sandbox", "--help", "--version",
    }
)  # fmt: skip


#: Short options of ``sed`` that take no value and change no file.
_SED_FLAGS = frozenset("nErsuz")


#: sed commands that write a file (``w``, ``W``, the ``w`` flag of ``s``) or run a program
#: (``e``, the ``e`` flag of ``s``). A script that holds one of these letters anywhere is not
#: vouched for: telling a command from a letter inside a pattern takes a sed parser.
_SED_ACTS = frozenset("wWe")


def _sed_scripts(arguments: Sequence[str]) -> list[str] | None:
    """The scripts a ``sed`` command line runs, or ``None`` if it holds an option not known.

    In place is ``-i`` (GNU) and ``-I`` (BSD), with or without a suffix, and
    ``-f`` reads a script the check cannot see: neither is known here. Nor is
    an option that takes its value from the next word, other than ``-e``:
    the first word that is not an option is then the script, with no doubt
    about which word that is.
    """
    scripts: list[str] = []
    operands: list[str] = []
    is_script = False
    for at, argument in enumerate(arguments):
        if is_script:
            scripts.append(argument)
            is_script = False
        elif argument == "--":
            operands.extend(arguments[at + 1 :])
            break
        elif argument == "--expression":
            is_script = True
        elif argument.startswith("--expression="):
            scripts.append(argument.split("=", 1)[1])
        elif argument.startswith("--"):
            if argument not in _SED_LONG and not re.fullmatch(r"--line-length=\d+", argument):
                return None
        elif argument.startswith("-") and len(argument) > 1:
            letters = argument[1:]
            if letters.endswith("e"):  # -e SCRIPT, -ne SCRIPT
                is_script = True
                letters = letters[:-1]
            if any(letter not in _SED_FLAGS for letter in letters):
                return None
        else:
            operands.append(argument)
    if is_script:
        return None
    return scripts or operands[:1]


def _sed_reads(arguments: Sequence[str]) -> bool:
    """``sed`` that prints: known options only, and no script that writes a file or runs one."""
    scripts = _sed_scripts(arguments)
    if scripts is None:
        return False
    return not any(letter in _SED_ACTS for script in scripts for letter in script)


# -------------------------------------------------------------------- git --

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


_BRANCH_FLAGS = frozenset(
    {
        "-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "-l", "--list",
        "--show-current", "--color", "--no-color", "--column", "--no-column", "-i",
        "--ignore-case",
    }
)  # fmt: skip


_BRANCH_CLUSTER = re.compile(r"-[arv]+")


def _git_branch_lists(rest: Sequence[str]) -> bool:
    """``git branch`` that lists. A bare word names a branch to create, move or delete.

    The one bare word that lists is a pattern after ``--list`` written in
    full: ``-l`` once meant something else.
    """
    found = taken(rest, flags=_BRANCH_FLAGS, valued=REF_FILTERS, also=_BRANCH_CLUSTER)
    if found is None:
        return False
    return not found.operands or "--list" in found.options


def _git_remote_lists(rest: Sequence[str]) -> bool:
    """``git remote`` that names the remotes, or the address of one, without calling it."""
    words = list(rest)
    if words[:1] == ["get-url"]:
        found = taken(words[1:], flags=("--push", "--all"))
        return found is not None and len(found.operands) == 1
    return words == ["show"] or all(word in ("-v", "--verbose") for word in words)


_GIT_LISTS: dict[str, Callable[[Sequence[str]], bool]] = {
    "branch": _git_branch_lists,
    "remote": _git_remote_lists,
}


def _git_reads(arguments: Sequence[str]) -> bool:
    # The subcommand comes first: `git -c core.fsmonitor=… status` runs a program,
    # and so does `-c diff.external=…`.
    if not arguments or arguments[0] not in GIT_READS:
        return False
    rest = arguments[1:]
    if git_acts(rest):
        return False
    lists = _GIT_LISTS.get(arguments[0])
    return lists is None or lists(rest)


# ------------------------------------------------------------ the others --

_DATE_FLAGS = frozenset({"-u", "--utc", "--universal", "-R", "--rfc-email", "--rfc-2822", "-j"})


_DATE_VALUED = frozenset({"-d", "--date", "-r", "--reference", "-v", "-z"})


def _sort_reads(arguments: Sequence[str]) -> bool:
    # -o FILE and --output write a file; --compress-program names a program to run.
    return not uses(arguments, long=("--output", "--compress-program"), short="o")


def _file_reads(arguments: Sequence[str]) -> bool:
    # -C / --compile writes a compiled magic file.
    return not uses(arguments, long=("--compile",), short="C")


def _tree_reads(arguments: Sequence[str]) -> bool:
    # -o FILE writes the listing; -R with -H writes an index into each directory.
    return not uses(arguments, long=("--output",), short="oR")


def _rg_reads(arguments: Sequence[str]) -> bool:
    # --pre and --hostname-bin name a program to run.
    return not uses(arguments, long=("--pre", "--hostname-bin"))


def _jq_reads(arguments: Sequence[str]) -> bool:
    # A program read from a file is not on the line, and `env` and `$ENV` print every
    # variable of the environment with its value.
    if uses(arguments, long=("--from-file",), short="f"):
        return False
    return not any("env" in argument.lower() for argument in arguments)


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


def _node_reads(arguments: Sequence[str]) -> bool:
    # Only `node --check FILE`: -r and --import load modules even when checking.
    if len(arguments) < 2 or arguments[0] not in ("-c", "--check"):
        return False
    return all(not a.startswith("-") for a in arguments[1:])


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


#: The programs whose arguments decide whether they only read, each with its check.
_CHECKS: dict[str, Callable[[Sequence[str]], bool]] = {
    "find": _find_reads,
    "sort": _sort_reads,
    "sed": _sed_reads,
    "file": _file_reads,
    "tree": _tree_reads,
    "rg": _rg_reads,
    "jq": _jq_reads,
    "date": _date_reads,
    "git": _git_reads,
    "node": _node_reads,
    "uniq": _uniq_reads,
}


def reads(name: str, arguments: Sequence[str]) -> bool:
    """Whether ``name`` is on the read-only list and is used here to read.

    These are the programs the SDK lists too. Where commands run in ``sh``
    the gate asks the SDK about each of them as well, and both have to agree.

    A program with a check is one whose arguments decide whether it reads.
    Its check reads them as text, so each has to reach the program as it is
    written. The other programs only read whatever they are handed: a
    pattern or a dull variable among their arguments changes nothing.
    """
    if name not in READ_ONLY:
        return False
    if not shows_only_dull(arguments) or reaches_another_machine(arguments):
        return False
    check = _CHECKS.get(name)
    return check is None or (settled(arguments) and check(arguments))
