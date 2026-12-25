# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Commands that change nothing and show nothing private: they run without asking.

A command is here on this module's word alone: no second reader is asked. So
each entry says what the command's arguments must look like. No program
that starts another program is on the list.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from locus_code.engine.shellguard.reading import Line
from locus_code.engine.shellguard.readonly import reads

#: Variables whose value may be printed: none of them holds a secret.
_SHOWN_VARIABLES = frozenset(
    {"?", "#", "PWD", "OLDPWD", "HOME", "USER", "LOGNAME", "SHELL", "PATH", "LANG", "TERM"}
)


_VARIABLE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*|[?#])\}?")


def _prints_no_secret(arguments: Sequence[str]) -> bool:
    # `echo $SOME_TOKEN` puts a secret into the conversation, which `env` and
    # `printenv` are kept off the read-only list for. Only named, dull
    # variables are printed without a question.
    for argument in arguments:
        if any(name not in _SHOWN_VARIABLES for name in _VARIABLE.findall(argument)):
            return False
        if "$" in _VARIABLE.sub("", argument):
            return False
    return True


def _only_options(allowed: frozenset[str]) -> Callable[[Sequence[str]], bool]:
    return lambda arguments: all(argument in allowed for argument in arguments)


def _no_option(*barred: str) -> Callable[[Sequence[str]], bool]:
    """No argument that is, or starts with, one of ``barred``."""
    return lambda arguments: not any(argument.startswith(barred) for argument in arguments)


def _first_in(*words: str) -> Callable[[Sequence[str]], bool]:
    return lambda arguments: bool(arguments) and arguments[0] in words


def _command_looks_up(arguments: Sequence[str]) -> bool:
    # `command -v NAME` says where NAME is; `command NAME` runs it.
    return len(arguments) == 2 and arguments[0] in ("-v", "-V") and not arguments[1].startswith("-")


def _pip_lists(arguments: Sequence[str]) -> bool:
    if not arguments or arguments[0] not in ("list", "show", "freeze"):
        return False
    # --outdated and an index address go to the network.
    return not any(word in a for a in arguments[1:] for word in ("outdated", "uptodate", "index"))


_GIT_TAG_LISTS = (
    "-l", "--list", "-n", "--contains", "--no-contains", "--merged", "--no-merged",
    "--points-at", "--sort", "--column", "--format",
)  # fmt: skip


_GIT_TAG_CHANGES = frozenset(
    {"-d", "--delete", "-a", "--annotate", "-s", "--sign", "-u", "-f", "--force", "-m", "-F", "-e",
     "--edit", "--create-reflog", "-v", "--verify"}
)  # fmt: skip


_GIT_CONFIG_READS = frozenset({"--get", "--get-all", "--get-regexp", "--list", "-l", "get", "list"})


_GIT_CONFIG_SCOPE = frozenset(
    {"--global", "--local", "--system", "--worktree", "--show-origin", "--show-scope", "--null",
     "-z", "--name-only", "--includes", "--no-includes"}
)  # fmt: skip


def _git_tag_lists(rest: Sequence[str]) -> bool:
    if not rest:
        return True
    if any(argument in _GIT_TAG_CHANGES for argument in rest):
        return False
    return any(argument.startswith(_GIT_TAG_LISTS) for argument in rest)


def _git_config_reads(rest: Sequence[str]) -> bool:
    words = [argument for argument in rest if argument not in _GIT_CONFIG_SCOPE]
    return bool(words) and words[0] in _GIT_CONFIG_READS


#: ``git`` subcommands that only report, beyond the ones the SDK lists, each
#: with what its other arguments must look like.
_GIT_MORE: dict[str, Callable[[Sequence[str]], bool] | None] = {
    "describe": None,
    "rev-list": None,
    "ls-tree": None,
    "merge-base": None,
    "for-each-ref": None,
    "show-ref": None,
    "name-rev": None,
    "shortlog": None,
    "check-ignore": None,
    "count-objects": None,
    "whatchanged": None,
    "diff-tree": None,
    "version": None,
    "--version": None,
    # --textconv and --filters run the filter programs the repository names.
    "cat-file": _no_option("--textconv", "--filters"),
    # -O hands the matching files to a program.
    "grep": _no_option("-O", "--open-files-in-pager"),
    "tag": _git_tag_lists,
    "stash": _first_in("list", "show"),
    "reflog": lambda rest: not rest or rest[0] not in ("expire", "delete", "drop"),
    "config": _git_config_reads,
    "worktree": _first_in("list"),
}


def _git_reports(arguments: Sequence[str]) -> bool:
    if not arguments or arguments[0] not in _GIT_MORE:
        return False
    rest = arguments[1:]
    if any(a.startswith("--ou") or a == "--ext-diff" for a in rest):
        return False
    check = _GIT_MORE[arguments[0]]
    return check is None or check(rest)


#: Each harmless command, with what its arguments must look like (``None``:
#: any arguments).
_HARMLESS: dict[str, Callable[[Sequence[str]], bool] | None] = {
    # The shell itself: print, move within the line, succeed, fail, test a file.
    "echo": _prints_no_secret,
    "printf": _prints_no_secret,
    "cd": None,
    "true": None,
    "false": None,
    ":": None,
    "test": None,
    "[": None,
    "type": None,
    "command": _command_looks_up,
    "sleep": None,
    "seq": None,
    "expr": None,
    # About the machine and the person.
    "whoami": None,
    "id": None,
    "groups": None,
    "uptime": None,
    "nproc": None,
    "sw_vers": None,
    "locale": None,
    "getconf": None,
    "cal": None,
    "ncal": None,
    "ps": None,
    "pgrep": None,
    "whereis": None,
    # With a name, `hostname` sets the machine's name.
    "hostname": _only_options(
        frozenset({"-s", "-f", "-d", "-i", "-I", "--short", "--fqdn", "--long", "--domain"})
    ),
    # Filters: what they are given in, they write out.
    "tr": None,
    "nl": None,
    "tac": None,
    "rev": None,
    "fold": None,
    "fmt": None,
    "column": None,
    "paste": None,
    "comm": None,
    "cmp": None,
    "expand": None,
    "unexpand": None,
    "strings": None,
    "hexdump": None,
    "od": None,
    "readlink": None,
    "numfmt": None,
    "zcat": None,
    "gzcat": None,
    "md5": None,
    "md5sum": None,
    "sha1sum": None,
    "sha224sum": None,
    "sha256sum": None,
    "sha384sum": None,
    "sha512sum": None,
    "shasum": None,
    "cksum": None,
    "sum": None,
    # On macOS -o names a file to write.
    "base64": _no_option("-o", "--output"),
    # What is installed here, asked of the package manager, not of the network.
    "pip": _pip_lists,
    "pip3": _pip_lists,
    "npm": _first_in("ls", "list", "root", "prefix"),
    "git": _git_reports,
}


#: Tools that may be asked which version they are, or for their help text.
#:
#: Only tools that answer before they read anything the project chose. A
#: test runner that loads the project's plugins first, a package manager
#: that hands over to the copy the project names, and a launcher that picks
#: its toolchain or its options from a file of the project are not here.
_VERSIONED = frozenset(
    {
        "python", "python3", "node", "npm", "npx", "bun", "deno", "git", "go", "java", "javac",
        "ruby", "gem", "php", "pip", "pip3", "uv", "docker", "kubectl", "helm", "terraform",
        "gh", "make", "cmake", "gcc", "g++", "cc", "clang", "tsc", "ruff", "mypy", "jq", "rg",
        "oci", "aws", "gcloud", "az", "brew", "swift", "perl", "bash", "zsh", "sqlite3",
    }
)  # fmt: skip


_VERSION_WORDS = frozenset({"--version", "--help"})


#: The same question as some tools spell it.
_VERSION_SPELLINGS: dict[str, frozenset[str]] = {
    "python": frozenset({"-V"}),
    "python3": frozenset({"-V"}),
    "node": frozenset({"-v"}),
    "npm": frozenset({"-v"}),
    "go": frozenset({"version"}),
    "java": frozenset({"-version"}),
    "javac": frozenset({"-version"}),
    "docker": frozenset({"-v"}),
}


def _asks_version(name: str, arguments: Sequence[str]) -> bool:
    if name not in _VERSIONED or len(arguments) != 1:
        return False
    word = arguments[0]
    return word in _VERSION_WORDS or word in _VERSION_SPELLINGS.get(name, frozenset())


def harmless(name: str, arguments: Sequence[str]) -> bool:
    """Whether a command changes nothing and starts nothing, on this module's word alone."""
    if _asks_version(name, arguments):
        return True
    if name not in _HARMLESS:
        return False
    check = _HARMLESS[name]
    return check is None or check(arguments)


def reads_only(line: Line) -> bool:
    """Whether every command on a plain line only reads, as this module reads it.

    For the programs the SDK lists as well, the gate also asks the SDK.
    """
    if not line.plain or not line.programs:
        return False
    return all(
        harmless(name, arguments) or reads(name, arguments) for name, arguments in line.programs
    )
