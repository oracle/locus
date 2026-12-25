# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Commands that change nothing and show nothing private: they run without asking.

A command is here on this module's word alone: no second reader is asked. So
each entry says what the command's arguments must look like, and an entry
that reads arguments as text is not asked about a word the shell rewrites
first (:class:`~locus_code.engine.shellguard.reading.Unsettled`). No program
that starts another program is on the list.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from locus_code.engine.shellguard.options import only, taken, uses
from locus_code.engine.shellguard.reading import (
    DULL_VARIABLES,
    Line,
    Unsettled,
    settled,
    shows_only_dull,
)
from locus_code.engine.shellguard.readonly import (
    REF_FILTERS,
    git_acts,
    reaches_another_machine,
    reads,
)

_VARIABLE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*|[?#])\}?")


def _prints_no_secret(arguments: Sequence[str]) -> bool:
    # `echo $SOME_TOKEN` puts a secret into the conversation, which `env` and
    # `printenv` are kept off the read-only list for. Only named, dull
    # variables are printed without a question.
    for argument in arguments:
        if any(name not in DULL_VARIABLES for name in _VARIABLE.findall(argument)):
            return False
        if "$" in _VARIABLE.sub("", argument):
            return False
    return True


def _printf_prints(arguments: Sequence[str]) -> bool:
    """``printf`` that prints. Its first word is the format, written out.

    An option in that place keeps the text in a variable of the shell instead
    of printing it, and a later command on the line reads what this one set.
    A first word the shell rewrites may become that option.
    """
    if arguments and (isinstance(arguments[0], Unsettled) or arguments[0].startswith("-")):
        return False
    return _prints_no_secret(arguments)


def _tests_without_the_shell(arguments: Sequence[str]) -> bool:
    """``test`` and ``[`` that compare words and look at files.

    ``-v`` and ``-R`` take the name of a variable, and the shell works out a
    subscript written in that name, which can start a command. A word that
    holds a pattern or a brace group may arrive as one of them. A variable
    may be tested: nothing of it is printed.
    """
    for argument in arguments:
        if argument in ("-v", "-R"):
            return False
        if isinstance(argument, Unsettled) and any(mark in argument for mark in "*?[{"):
            return False
    return True


def _only_options(allowed: frozenset[str]) -> Callable[[Sequence[str]], bool]:
    return lambda arguments: all(argument in allowed for argument in arguments)


def _first_in(*words: str) -> Callable[[Sequence[str]], bool]:
    return lambda arguments: bool(arguments) and arguments[0] in words


def _command_looks_up(arguments: Sequence[str]) -> bool:
    # `command -v NAME` says where NAME is; `command NAME` runs it.
    return len(arguments) == 2 and arguments[0] in ("-v", "-V") and not arguments[1].startswith("-")


# -------------------------------------------------------------------- pip --

_PIP_ANY = frozenset(
    {"-v", "--verbose", "-q", "--quiet", "--no-color", "--no-input", "--disable-pip-version-check"}
)


#: What each listing subcommand of pip may be told: options without a value,
#: and options with one. ``--outdated``, ``--uptodate`` and an index address
#: go to the network and are not here, under any spelling.
_PIP_LISTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "list": (
        frozenset(
            {"-l", "--local", "--user", "-e", "--editable", "--not-required",
             "--exclude-editable", "--include-editable"}
        ),
        frozenset({"--format", "--exclude", "--path"}),
    ),
    "show": (frozenset({"-f", "--files"}), frozenset()),
    "freeze": (
        frozenset({"-l", "--local", "--user", "--all", "--exclude-editable"}),
        frozenset({"--exclude", "--path"}),
    ),
}  # fmt: skip


def _pip_lists(arguments: Sequence[str]) -> bool:
    if not arguments or arguments[0] not in _PIP_LISTS:
        return False
    flags, valued = _PIP_LISTS[arguments[0]]
    return only(arguments[1:], flags=flags | _PIP_ANY, valued=valued)


# -------------------------------------------------------------------- git --

_GIT_TAG_FLAGS = frozenset(
    {"-l", "--list", "-i", "--ignore-case", "--column", "--no-column", "--color", "--no-color"}
)


#: ``-n`` and ``-n5``: how many lines of each tag's message to show.
_GIT_TAG_LINES = re.compile(r"-n\d*")


def _git_tag_lists(rest: Sequence[str]) -> bool:
    """``git tag`` that lists. A bare word names a tag to create.

    The one bare word that lists is a pattern, where ``-l`` or ``--list``
    asked for a listing by name. An option that only sorts or formats the
    listing does not ask for one.
    """
    found = taken(rest, flags=_GIT_TAG_FLAGS, valued=REF_FILTERS, also=_GIT_TAG_LINES)
    if found is None:
        return False
    return not found.operands or "-l" in found.options or "--list" in found.options


#: What ``git cat-file`` may be told. ``--textconv`` and ``--filters`` run the
#: filter programs the repository names, and are not here.
_GIT_CAT_FILE_FLAGS = frozenset(
    {
        "-t", "-s", "-e", "-p", "--batch", "--batch-check", "--batch-all-objects", "--buffer",
        "--follow-symlinks", "--unordered", "--allow-unknown-type", "-Z", "--use-mailmap",
        "--mailmap",
    }
)  # fmt: skip


#: ``--batch=FORMAT`` and ``--batch-check=FORMAT``.
_GIT_CAT_FILE_FORMAT = re.compile(r"--batch(-check)?=.*", re.DOTALL)


def _git_cat_file_shows(rest: Sequence[str]) -> bool:
    return only(rest, flags=_GIT_CAT_FILE_FLAGS, also=_GIT_CAT_FILE_FORMAT)


def _git_grep_searches(rest: Sequence[str]) -> bool:
    # -O hands the matching files to a program.
    return not uses(rest, long=("--open-files-in-pager",), short="O")


_GIT_CONFIG_READS = frozenset({"--get", "--get-all", "--get-regexp", "--list", "-l", "get", "list"})


_GIT_CONFIG_SCOPE = frozenset(
    {"--global", "--local", "--system", "--worktree", "--show-origin", "--show-scope", "--null",
     "-z", "--name-only", "--includes", "--no-includes"}
)  # fmt: skip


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
    "cat-file": _git_cat_file_shows,
    "grep": _git_grep_searches,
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
    if git_acts(rest):
        return False
    check = _GIT_MORE[arguments[0]]
    return check is None or check(rest)


# ----------------------------------------------------------------- base64 --

_BASE64_FLAGS = frozenset({"-d", "-D", "--decode", "--ignore-garbage", "-h", "--help", "--version"})


_BASE64_VALUED = frozenset({"-w", "--wrap", "-b", "--break", "-i", "--input"})


#: ``-w0`` and ``-b76``: the line width, attached.
_BASE64_WIDTH = re.compile(r"-[wb]\d+")


def _base64_prints(arguments: Sequence[str]) -> bool:
    # On macOS -o and --output name a file to write: only the options that print are taken.
    return only(arguments, flags=_BASE64_FLAGS, valued=_BASE64_VALUED, also=_BASE64_WIDTH)


# --------------------------------------------------------------------- ps --

#: Options of ``ps`` that choose which processes are listed and in which
#: columns, written without a dash and with one. ``e`` and ``E`` are in
#: neither: they add each process's environment to the listing.
_PS_BARE = re.compile(r"[acfhjlmruvwx]+")
_PS_DASHED = re.compile(r"-[AacdefFHjlLMmrTwx]+")


#: ``-o``, ``-O`` and ``-p`` take the next word, alone or at the end of a cluster.
_PS_TAKES_NEXT = re.compile(r"-[AacdefFHjlLMmrTwx]*[oOp]")
_PS_ATTACHED = ("-o", "-O", "-p")


_PS_LONG = frozenset(
    {"--forest", "--headers", "--no-headers", "--no-heading", "--deselect", "--cumulative",
     "--help", "--version"}
)  # fmt: skip
_PS_LONG_VALUED = re.compile(r"--(pid|ppid|format|sort|user|cols|columns|width)=.*", re.DOTALL)


def _ps_lists(arguments: Sequence[str]) -> bool:
    """``ps`` in the forms that list processes and their command lines, and no more.

    Without a dash, ``e`` shows the environment of each process, and ``-E``
    does where ``ps`` is the BSD one. ``-e`` lists every process, but beside
    options written without a dash it may be read the old way, so the two
    spellings are not mixed. A spelling that is not known is asked for.
    """
    bare = dashed_e = is_value = False
    for argument in arguments:
        if is_value:
            is_value = False
        elif _PS_TAKES_NEXT.fullmatch(argument):
            is_value = True
            dashed_e = dashed_e or "e" in argument
        elif argument[:2] in _PS_ATTACHED:
            continue  # -p123, -opid,comm: the value is attached
        elif _PS_DASHED.fullmatch(argument):
            dashed_e = dashed_e or "e" in argument
        elif _PS_BARE.fullmatch(argument):
            bare = True
        elif not (
            argument.isdigit() or argument in _PS_LONG or _PS_LONG_VALUED.fullmatch(argument)
        ):
            return False
    return not (bare and dashed_e)


# --------------------------------------------------------------- the list --

#: Each harmless command, with what its arguments must look like (``None``:
#: any arguments).
_HARMLESS: dict[str, Callable[[Sequence[str]], bool] | None] = {
    # The shell itself: print, move within the line, succeed, fail, test a file.
    "echo": _prints_no_secret,
    "printf": _printf_prints,
    "cd": None,
    "true": None,
    "false": None,
    ":": None,
    "test": _tests_without_the_shell,
    "[": _tests_without_the_shell,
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
    "ps": _ps_lists,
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
    "base64": _base64_prints,
    # What is installed here, asked of the package manager, not of the network.
    "pip": _pip_lists,
    "pip3": _pip_lists,
    "npm": _first_in("ls", "list", "root", "prefix"),
    "git": _git_reports,
}


#: Commands whose check reads the words the shell rewrites for itself: what
#: `echo` and `printf` print holds whatever the shell makes of a word, and a
#: test may be handed any variable.
_JUDGE_REWRITTEN = frozenset({"echo", "printf", "test", "["})


#: Commands that print nothing of what they are handed: any variable may be tested.
_SAY_NOTHING = frozenset({"test", "["})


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
    if name not in _VERSIONED or len(arguments) != 1 or not settled(arguments):
        return False
    word = arguments[0]
    return word in _VERSION_WORDS or word in _VERSION_SPELLINGS.get(name, frozenset())


def harmless(name: str, arguments: Sequence[str]) -> bool:
    """Whether a command changes nothing and starts nothing, on this module's word alone.

    A command handed a variable other than the dull ones is not harmless: it
    may print the value. Nor is one handed, on Windows, a path on another
    machine. An entry with a check reads its arguments as text, so each has
    to reach the command as it is written.
    """
    if name not in _SAY_NOTHING and not shows_only_dull(arguments):
        return False
    if reaches_another_machine(arguments):
        return False
    if _asks_version(name, arguments):
        return True
    if name not in _HARMLESS:
        return False
    check = _HARMLESS[name]
    if check is None:
        return True
    return (name in _JUDGE_REWRITTEN or settled(arguments)) and check(arguments)


def reads_only(line: Line) -> bool:
    """Whether every command on a plain line only reads, as this module reads it.

    For the programs the SDK lists as well, the gate also asks the SDK. What
    a command is fed through ``<`` or ``<<<`` is held to the same rules as
    what it is handed as an argument.
    """
    if not line.plain or not line.programs:
        return False
    if not shows_only_dull(line.inputs) or reaches_another_machine(line.inputs):
        return False
    return all(
        harmless(name, arguments) or reads(name, arguments) for name, arguments in line.programs
    )
