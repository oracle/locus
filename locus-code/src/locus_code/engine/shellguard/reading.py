# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A command line as the guard reads it: its limits, the words it knows, and what a reading
found.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

#: Longer than this, a line is not read: parsing cost grows faster than the
#: line, and nobody types ten thousand characters to list a directory.
MAX_LINE = 10_000


#: Substitutions inside substitutions are followed this deep for candidates.
MAX_DEPTH = 4


MAX_COMMANDS = 200


KEYWORDS = frozenset(
    {
        "if", "then", "elif", "else", "fi", "for", "while", "until", "do", "done", "case",
        "esac", "select", "function", "coproc", "in", "[[", "]]", "{", "}",
    }
)  # fmt: skip


#: Words in front of a pipeline that leave what it runs unchanged.
PREFIXES = frozenset({"time", "!"})


#: Builtins that evaluate text in this shell or change what a later word runs.
REDEFINING = frozenset({"eval", "source", ".", "alias", "trap"})


#: Programs that run the command given as their arguments. A deny or ask rule
#: for ``touch`` is tested against ``nice touch x`` with the wrapper taken off.
WRAPPERS = frozenset(
    {
        "command", "builtin", "exec", "env", "nohup", "nice", "ionice", "timeout", "gtimeout",
        "sudo", "doas", "su", "runuser", "xargs", "stdbuf", "setsid", "chrt", "taskset",
        "caffeinate", "watch", "strace", "ltrace", "unbuffer", "flock", "chroot", "arch",
        "noglob", "parallel",
    }
)  # fmt: skip


SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish"})


#: Programs of Windows that hand their arguments on to another command language:
#: ``cmd.exe``, PowerShell, a Linux system under WSL, a new window. The grammar
#: read here is the POSIX shell's, so what such a program is told to run cannot
#: be followed: on Windows a line that starts one is not accounted for.
FOREIGN_SHELLS = frozenset({"cmd", "powershell", "pwsh", "wsl", "winpty", "start"})


#: How a reading says that it met one of them.
UNREAD_LANGUAGE = "which runs commands in a language this check does not read"


_FIND_RUNS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})


#: How many words of a wrapper's arguments are tried as the start of a command.
MAX_SUFFIXES = 8


_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")


_SIMPLE_PARAMETER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*#?$!-]")


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


#: Where a run of ordinary characters ends, outside quotes.
_SPECIAL = re.compile(r"""[ \t\n\\'"$`#;&|()<>]""")


_SPECIAL_IN_DOUBLE = re.compile(r'["\\$`]')


_PLACEHOLDER = "\x00substitution\x00"


#: Variables whose value may be shown: none of them holds a secret. The first
#: rows are set on every system, the last ones by Windows.
DULL_VARIABLES = frozenset(
    {
        "?", "#", "PWD", "OLDPWD", "HOME", "USER", "LOGNAME", "SHELL", "PATH", "LANG", "TERM",
        "TMPDIR", "TEMP", "TMP", "USERPROFILE", "USERNAME", "COMPUTERNAME", "HOMEDRIVE",
        "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA", "SYSTEMROOT",
        "SYSTEMDRIVE", "WINDIR", "OS", "PATHEXT", "COMSPEC", "PROCESSOR_ARCHITECTURE",
    }
)  # fmt: skip


class Unsettled(str):
    """A word the shell rewrites before a program is handed it.

    A scan marks a word this way when it reads a variable, or holds a
    file-name pattern or a brace group outside quotes. What the program
    receives is then not the text on the line: one word may arrive as none or
    as several, and any of them may begin with a dash. A check that reads an
    argument as text cannot vouch for such a word.

    A leading ``~`` is not marked: the shell makes one path of it.
    """

    __slots__ = ("variables",)

    #: The variables the word reads, by name, where the scan knows them.
    variables: tuple[str, ...]

    def __new__(cls, text: str, variables: Iterable[str] = ()) -> Unsettled:
        word = super().__new__(cls, text)
        word.variables = tuple(variables)
        return word


def settled(words: Iterable[str]) -> bool:
    """Whether every word reaches its program as it is written."""
    return not any(isinstance(word, Unsettled) for word in words)


def shows_only_dull(words: Iterable[str]) -> bool:
    """Whether every variable the words read is one whose value may be shown.

    A command handed the value of any other variable may print it: as its
    result, or in the message that says no such file exists. That puts a
    secret into the conversation as surely as ``echo`` does.
    """
    return all(
        name in DULL_VARIABLES
        for word in words
        if isinstance(word, Unsettled)
        for name in word.variables
    )


#: Two separators and then a name: where a path on another machine begins.
_OTHER_MACHINE = re.compile(r"[\\/]{2}[^\\/\s]")


def names_another_machine(word: str) -> bool:
    r"""Whether a word of a POSIX line names a path on another machine: ``//host/share``.

    On Windows such a path is a share, and reading it signs this person in
    to that machine. The path may stand after an ``=`` or after a comma.
    """
    return any(_OTHER_MACHINE.match(part) for part in re.split(r"[=,]", word))


@dataclass(frozen=True)
class Line:
    """What the scan can say about one command line."""

    source: str
    too_long: bool = False
    #: What on the line is outside the grammar, in the order found.
    opaque: tuple[str, ...] = ()
    #: What is understood but must not be approved automatically.
    barred: tuple[str, ...] = ()
    #: The words of each simple command, as written, quotes removed.
    commands: tuple[tuple[str, ...], ...] = ()
    #: Each command found, as a line of its own: bare program name first.
    candidates: tuple[str, ...] = ()
    #: ``(program, arguments)`` of each command: what the read-only check reads.
    #: An argument the shell rewrites first is an :class:`Unsettled`.
    programs: tuple[tuple[str, tuple[str, ...]], ...] = ()
    #: What the commands on the line are fed: the file each ``<`` reads from and
    #: the text each ``<<<`` hands over, as written, quotes removed. One that
    #: reads a variable is an :class:`Unsettled`.
    inputs: tuple[str, ...] = ()

    @property
    def accountable(self) -> bool:
        """Whether every command on the line was found."""
        return not self.too_long and not self.opaque

    @property
    def plain(self) -> bool:
        """Accountable, and nothing on it bars automatic approval."""
        return self.accountable and not self.barred

    @property
    def why(self) -> str:
        """The first reason the line is not plain, for a person to read."""
        if self.too_long:
            return f"it is longer than {MAX_LINE:,} characters"
        return next(iter((*self.opaque, *self.barred)), "")
