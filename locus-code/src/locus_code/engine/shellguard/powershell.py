# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The narrow reading of a command line written for PowerShell.

Where commands run in PowerShell, the line is PowerShell's language and the
POSIX reading says nothing true about it: a backslash escapes nothing there,
a typographic quote closes a string, a bare word may be an alias, and a cast
can create a file. This module reads such a line on its own and vouches for
far less than PowerShell can express:

- commands made of bare words, parameters, single- and double-quoted strings,
  ``$env:NAME`` and a few variables PowerShell sets itself;
- joined by ``;``, a new line, ``|``, ``&&`` and ``||``;
- with output discarded or merged (``2>$null``, ``2>&1``) and nothing else
  redirected.

Everything else is :attr:`Line.opaque`: a backtick, parentheses, braces,
brackets, the call operator, a here-string, a comment, a keyword, an
assignment, any other variable, any character outside ASCII. An opaque line
is never run unasked, and no allow pattern covers it.

A program is known by one name: lower case, without ``.exe``, an alias turned
into its command (``gci`` is ``get-childitem``). :attr:`Line.candidates`
carries each command under every name it goes by, so a deny rule for ``rm``
covers ``Remove-Item``, ``del`` and ``ri`` as well.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from locus_code.engine.shellguard.harmless import harmless as _posix_harmless
from locus_code.engine.shellguard.reading import (
    DULL_VARIABLES,
    MAX_COMMANDS,
    MAX_LINE,
    UNREAD_LANGUAGE,
    Line,
    Unsettled,
)
from locus_code.engine.shellguard.readonly import reads as _posix_reads
from locus_code.engine.winpaths import on_windows

#: What PowerShell calls by another name, as shipped (5.1 and 7 together).
ALIASES = {
    "%": "foreach-object", "?": "where-object", "ac": "add-content", "cat": "get-content",
    "cd": "set-location", "chdir": "set-location", "clc": "clear-content", "clear": "clear-host",
    "clhy": "clear-history", "cli": "clear-item", "clp": "clear-itemproperty", "cls": "clear-host",
    "clv": "clear-variable", "cnsn": "connect-pssession", "compare": "compare-object",
    "copy": "copy-item", "cp": "copy-item", "cpi": "copy-item", "cpp": "copy-itemproperty",
    "curl": "invoke-webrequest", "cvpa": "convert-path", "dbp": "disable-psbreakpoint",
    "del": "remove-item", "diff": "compare-object", "dir": "get-childitem",
    "dnsn": "disconnect-pssession", "ebp": "enable-psbreakpoint", "echo": "write-output",
    "epal": "export-alias", "epcsv": "export-csv", "erase": "remove-item",
    "etsn": "enter-pssession", "exsn": "exit-pssession", "fc": "format-custom",
    "fhx": "format-hex", "fl": "format-list", "foreach": "foreach-object", "ft": "format-table",
    "fw": "format-wide", "gal": "get-alias", "gbp": "get-psbreakpoint", "gc": "get-content",
    "gci": "get-childitem", "gcm": "get-command", "gcs": "get-pscallstack", "gdr": "get-psdrive",
    "ghy": "get-history", "gi": "get-item", "gin": "get-computerinfo", "gjb": "get-job",
    "gl": "get-location", "gm": "get-member", "gmo": "get-module", "gp": "get-itemproperty",
    "gps": "get-process", "gpv": "get-itempropertyvalue", "group": "group-object",
    "gsn": "get-pssession", "gsv": "get-service", "gtz": "get-timezone", "gu": "get-unique",
    "gv": "get-variable", "gwmi": "get-wmiobject", "h": "get-history", "history": "get-history",
    "icm": "invoke-command", "iex": "invoke-expression", "ihy": "invoke-history",
    "ii": "invoke-item", "ipal": "import-alias", "ipcsv": "import-csv", "ipmo": "import-module",
    "irm": "invoke-restmethod", "ise": "powershell_ise", "iwmi": "invoke-wmimethod",
    "iwr": "invoke-webrequest", "kill": "stop-process", "lp": "out-printer", "ls": "get-childitem",
    "man": "help", "md": "mkdir", "measure": "measure-object", "mi": "move-item",
    "mount": "new-psdrive", "move": "move-item", "mp": "move-itemproperty", "mv": "move-item",
    "nal": "new-alias", "ndr": "new-psdrive", "ni": "new-item", "nmo": "new-module",
    "nsn": "new-pssession", "nv": "new-variable", "ogv": "out-gridview", "oh": "out-host",
    "popd": "pop-location", "ps": "get-process", "pushd": "push-location", "pwd": "get-location",
    "r": "invoke-history", "rbp": "remove-psbreakpoint", "rcjb": "receive-job",
    "rcsn": "receive-pssession", "rd": "remove-item", "rdr": "remove-psdrive",
    "ren": "rename-item", "ri": "remove-item", "rjb": "remove-job", "rm": "remove-item",
    "rmdir": "remove-item", "rmo": "remove-module", "rni": "rename-item",
    "rnp": "rename-itemproperty", "rp": "remove-itemproperty", "rsn": "remove-pssession",
    "rv": "remove-variable", "rvpa": "resolve-path", "rwmi": "remove-wmiobject",
    "sajb": "start-job", "sal": "set-alias", "saps": "start-process", "sasv": "start-service",
    "sbp": "set-psbreakpoint", "sc": "set-content", "scb": "set-clipboard",
    "select": "select-object", "set": "set-variable", "shcm": "show-command", "si": "set-item",
    "sl": "set-location", "sleep": "start-sleep", "sls": "select-string", "sort": "sort-object",
    "sp": "set-itemproperty", "spjb": "stop-job", "spps": "stop-process", "spsv": "stop-service",
    "start": "start-process", "stz": "set-timezone", "sv": "set-variable",
    "swmi": "set-wmiinstance", "tee": "tee-object", "type": "get-content", "wget":
    "invoke-webrequest", "where": "where-object", "wjb": "wait-job", "write": "write-output",
}  # fmt: skip

#: Aliases PowerShell leaves out on macOS and Linux, where the name is the
#: system's own program. A read is vouched for there only when both agree.
NATIVE_ELSEWHERE = frozenset(
    {
        "ac", "cat", "clear", "compare", "cp", "cpp", "curl", "diff", "kill", "ls", "man",
        "mount", "mv", "ps", "rm", "rmdir", "sc", "sleep", "sort", "start", "tee", "wget", "write",
    }
)  # fmt: skip

#: Commands of PowerShell that read, print or move within the session, and nothing else.
READS = frozenset(
    {
        "compare-object", "convert-path", "convertfrom-csv", "convertfrom-json",
        "convertfrom-stringdata", "convertto-csv", "convertto-html", "convertto-json",
        "convertto-xml", "format-custom", "format-hex", "format-list", "format-table",
        "format-wide", "get-alias", "get-childitem", "get-command", "get-computerinfo",
        "get-content", "get-culture", "get-date", "get-filehash", "get-history", "get-host",
        "get-item", "get-itemproperty", "get-itempropertyvalue", "get-location", "get-member",
        "get-module", "get-process", "get-psdrive", "get-psprovider", "get-random",
        "get-service", "get-timezone", "get-uiculture", "get-unique", "get-uptime",
        "get-variable", "get-verb", "group-object", "join-path", "measure-object", "out-default",
        "out-host", "out-null", "out-string", "pop-location", "push-location", "resolve-path",
        "select-object", "select-string", "set-location", "sort-object",
        "split-path", "start-sleep", "test-path", "where-object", "write-error",
        "write-host", "write-output", "write-warning", "clear-host",
    }
)  # fmt: skip

#: Functions PowerShell defines itself; ``cd..`` and a drive letter only move.
_MOVES = re.compile(r"cd\.\.|cd\\|[a-z]:")

#: Words that start a statement of the language, not a command.
KEYWORDS = frozenset(
    {
        "begin", "break", "catch", "class", "configuration", "continue", "data", "define", "do",
        "dynamicparam", "else", "elseif", "end", "enum", "exit", "filter", "finally", "for",
        "foreach",
        "from", "function", "hidden", "if", "in", "inlinescript", "parallel", "param", "process",
        "return", "sequence", "static", "switch", "throw", "trap", "try", "until", "using",
        "var", "while", "workflow",
    }
)  # fmt: skip

#: Commands that run text, a file or another command language. What they run
#: is not read here, so a line with one of them is not accounted for.
RUNS_ANYTHING = frozenset(
    {
        "invoke-expression", "invoke-command", "invoke-item", "invoke-history", "start-process",
        "start-job", "import-module", "new-module", "set-alias", "new-alias", "import-alias",
        "powershell", "pwsh", "powershell_ise", "cmd", "wsl", "winpty", "bash", "sh", "zsh",
        "dash", "ksh", "fish", "wscript", "cscript", "mshta", "rundll32", "regsvr32",
    }
)  # fmt: skip

#: The variables a vouched line may use: PowerShell sets them, and no line here can.
_VARIABLES = frozenset(
    {"home", "pwd", "null", "true", "false", "pshome", "pid", "psversiontable", "lastexitcode"}
)
_VARIABLE = re.compile(r"\$(env:[A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*)", re.I)
_SUFFIXES = (".exe", ".cmd", ".bat", ".com", ".ps1")
#: How PowerShell names its own commands: an approved verb, a dash, a noun.
_VERB_NOUN = re.compile(
    r"(add|clear|compare|convert|convertfrom|convertto|copy|disable|enable|enter|exit|export|"
    r"format|get|import|invoke|join|measure|move|new|out|pop|push|read|receive|register|"
    r"remove|rename|reset|resolve|restart|resume|select|send|set|show|sort|split|start|stop|"
    r"suspend|tee|test|trace|unregister|update|use|wait|where|write|foreach|group)-[a-z]+"
)
#: A number written out: ``42``, ``1.5``, ``0x1f``, ``10mb``. ``7z`` is a program.
_NUMBER = re.compile(r"(\d[\d.]*(e[+-]?\d+)?(kb|mb|gb|tb|pb|l|d)?|0x[0-9a-f]+)", re.I)

_OPAQUE_CHARACTERS = {
    "`": "a backtick",
    "(": "an expression in parentheses",
    ")": "an expression in parentheses",
    "{": "a script block",
    "}": "a script block",
    "[": "a type or an index in brackets",
    "]": "a type or an index in brackets",
    "<": "a redirection of input",
    "#": "a comment",
    "@": "a splatted variable, an array or a here-string",
}

#: Deleting with ``-Recurse`` or ``-Force``, however short the parameter is written.
_RECURSE = "|".join([*("recurse"[:n] for n in range(1, 8)), *("force"[:n] for n in range(2, 6))])
_RECURSE_OR_FORCE = re.compile(rf"-({_RECURSE})(:|$)")
_DESTROYS = frozenset(
    {"format-volume", "clear-disk", "initialize-disk", "remove-partition", "format", "diskpart"}
)
_STOPS = frozenset({"stop-computer", "restart-computer"})
_DOWNLOADS = frozenset({"invoke-webrequest", "invoke-restmethod", "curl", "wget"})
_DELETES = r"remove-item|rm|ri|del|erase|rd|rmdir"
_FETCHES = r"irm|iwr|invoke-restmethod|invoke-webrequest|curl|wget|downloadstring"
_RUNS = r"iex|invoke-expression"
_BOTH = re.I | re.S
_RAW_FLOOR = (
    (re.compile(rf"\b({_DELETES})\b[^;|\n]*\s-({_RECURSE})\b", re.I), "recursive delete"),
    (re.compile(rf"\b({_FETCHES})\b.*\|\s*({_RUNS})\b", _BOTH), "runs a download"),
    (re.compile(rf"\b({_RUNS})\b.*\b({_FETCHES})\b", _BOTH), "runs a download"),
)


def _bare(word: str) -> tuple[str, bool]:
    """``word`` in lower case without a program suffix, and whether it had one."""
    name = word.lower()
    for suffix in _SUFFIXES:
        if name.endswith(suffix) and name != suffix:
            return name[: -len(suffix)], True
    return name, False


def canonical(word: str) -> str:
    """The one name of the program a command word starts.

    ``where`` is PowerShell's ``Where-Object``; ``where.exe`` is the program
    of that name: a word with a suffix is never an alias.
    """
    name, suffixed = _bare(word)
    return name if suffixed else ALIASES.get(name, name)


def is_native(word: str) -> bool:
    """Whether ``word`` starts a program of the system, not a command of PowerShell."""
    name, suffixed = _bare(word)
    if suffixed:
        return True
    if name in ALIASES:
        return name in NATIVE_ELSEWHERE and not on_windows()
    return "-" not in name or (name not in READS and not _VERB_NOUN.fullmatch(name))


def names_of(word: str) -> list[str]:
    """Every name the program of ``word`` goes by: as written, its command, its aliases."""
    written, suffixed = _bare(word)
    name = canonical(word)
    others = () if suffixed else (alias for alias, command in ALIASES.items() if command == name)
    return list(dict.fromkeys((written, name, *others)))


@dataclass
class _Scan:
    """One pass over a line: the statements found, and what on it is not read."""

    opaque: list[str] = field(default_factory=list)
    barred: list[str] = field(default_factory=list)
    #: The pipelines of the line, each a list of commands, each a list of words.
    pipelines: list[list[list[str]]] = field(default_factory=lambda: [[[]]])
    word: str | None = None
    #: Whether the word being read holds a variable, or a wildcard outside quotes:
    #: a program of the system is handed something other than the text written.
    unsettled: bool = False
    #: The commands that begin with a quoted string: a value written out, not a program.
    values: list[list[str]] = field(default_factory=list)

    def note(self, why: str, *, bars: bool = False) -> None:
        into = self.barred if bars else self.opaque
        if why not in into:
            into.append(why)

    def add(self, text: str) -> None:
        self.word = (self.word or "") + text

    def drop_word(self) -> None:
        """Forget the word being read: it was not an argument."""
        self.word = None
        self.unsettled = False

    def end_word(self) -> None:
        if self.word is not None:
            word = Unsettled(self.word) if self.unsettled else self.word
            self.pipelines[-1][-1].append(word)
        self.drop_word()

    def end_command(self) -> None:
        self.end_word()
        self.pipelines[-1].append([])

    def end_pipeline(self) -> None:
        self.end_word()
        self.pipelines.append([[]])


def _quoted(source: str, at: int, scan: _Scan) -> int:
    """Read the string that opens at ``source[at]``. The index after it."""
    quote = source[at]
    i = at + 1
    text: list[str] = []
    if scan.word is None and not scan.pipelines[-1][-1]:
        scan.values.append(scan.pipelines[-1][-1])
    while i < len(source):
        char = source[i]
        if char == quote:
            if source[i + 1 : i + 2] == quote:  # a doubled quote is the quote itself
                text.append(quote)
                i += 2
                continue
            scan.add("".join(text))
            return i + 1
        fills = quote == '"' and char in "`$"
        if fills and (char == "`" or not _plain_variable(source, i)):
            scan.note("something PowerShell fills in inside a string")
        if fills:
            scan.unsettled = True
        text.append(char)
        i += 1
    scan.note("an unbalanced quote")
    scan.add("".join(text))
    return i


def _plain_variable(source: str, at: int) -> bool:
    """Whether the ``$`` at ``source[at]`` starts a variable a vouched line may use."""
    found = _VARIABLE.match(source, at)
    if found is None:
        return False
    name = found.group(1).lower()
    # A second colon is another drive ($function:, $variable:); a dot goes into the value.
    after = source[found.end() : found.end() + 1]
    return (name.startswith("env:") or name in _VARIABLES) and after != ":"


_DISCARDS = re.compile(r"\s*\$null(?![\w:])|&1(?![\w])", re.I)


def _redirection(source: str, at: int, scan: _Scan) -> int:
    """Read the ``>`` at ``source[at]``. The index after what it took."""
    stream = scan.word or ""
    discards = _DISCARDS.match(source, at + 1)
    if stream in ("", "1", "2", "3", "4", "5", "6", "*") and discards is not None:
        scan.drop_word()  # the stream number belongs to the redirection
        return discards.end()
    scan.note("a redirection, which writes a file", bars=True)
    scan.end_word()
    return at + 2 if source[at + 1 : at + 2] == ">" else at + 1


def _scan(source: str) -> _Scan:
    scan = _Scan()
    i = 0
    while i < len(source):
        char = source[i]
        if char in " \t\r":
            scan.end_word()
        elif char in ";\n":
            scan.end_pipeline()
        elif char == "|":
            if source[i + 1 : i + 2] == "|":
                scan.end_pipeline()
                i += 1
            else:
                scan.end_command()
        elif char == "&":
            if source[i + 1 : i + 2] == "&":
                scan.end_pipeline()
                i += 1
            else:
                scan.note("the call operator, or a job in the background")
                scan.end_command()
        elif char in "'\"":
            i = _quoted(source, i, scan)
            continue
        elif char == ">":
            i = _redirection(source, i, scan)
            continue
        elif char in _OPAQUE_CHARACTERS and not (char in "#@" and scan.word):
            scan.note(_OPAQUE_CHARACTERS[char])
            scan.end_command()
        elif char == "$":
            if not _plain_variable(source, i):
                scan.note("a variable this check does not know the value of")
            scan.unsettled = True
            scan.add(char)
        elif not " " < char < "\x7f":
            scan.note("a character outside plain ASCII, which PowerShell may read as a quote")
            scan.end_word()
        else:
            if char in "*?":
                scan.unsettled = True
            scan.add(char)
        i += 1
    scan.end_word()
    return scan


def _is_value(words: Sequence[str], scan: _Scan) -> bool:
    """Whether a statement is a value written out, not a command: ``$env:PATH``, ``"x"``."""
    first = words[0]
    return (
        any(words is value for value in scan.values)
        or first.startswith("$")
        or _NUMBER.fullmatch(first) is not None
    )


def _judge(words: list[str], scan: _Scan) -> tuple[str, tuple[str, ...]] | None:
    """Name the program of one command, noting what bars or hides it. ``None``: no program."""
    first = words[0]
    if _is_value(words, scan):
        if any("=" in word for word in words):
            scan.note("a variable being set")
        return None
    name = canonical(first)
    if _MOVES.fullmatch(first.lower()):
        return name, tuple(words[1:])
    if "\\" in first or "/" in first or first[1:2] == ":":
        scan.note("a program named by its path", bars=True)
    if first in (".", "&") or first.startswith("-") or first.lower() in KEYWORDS:
        scan.note("a statement of the language, which this check does not follow")
    elif name in RUNS_ANYTHING:
        scan.note(f"`{first}`, {UNREAD_LANGUAGE}")
    return name, tuple(words[1:])


def inspect(command: str) -> Line:
    """Read ``command`` as PowerShell. Never raises."""
    if len(command) > MAX_LINE:
        return Line(source=command, too_long=True)
    scan = _scan(command)
    if not all(" " <= char < "\x7f" or char in "\t\r\n" for char in command):
        # Inside a string as well: a typographic quote closes it for PowerShell.
        scan.note("a character outside plain ASCII, which PowerShell may read as a quote")
    commands = [words for pipeline in scan.pipelines for words in pipeline if words]
    if len(commands) > MAX_COMMANDS:
        return Line(source=command, opaque=("more commands than this check reads",))
    programs: list[tuple[str, tuple[str, ...]]] = []
    candidates: list[str] = []
    for words in commands:
        judged = _judge(words, scan)
        if judged is None:
            continue
        programs.append(judged)
        for name in names_of(words[0]):
            candidates.append(shlex.join([name, *words[1:]]))
    return Line(
        source=command,
        opaque=tuple(scan.opaque),
        barred=tuple(scan.barred),
        commands=tuple(tuple(words) for words in commands),
        candidates=tuple(dict.fromkeys(candidates)),
        programs=tuple(programs),
    )


def _native_reads(name: str, arguments: Sequence[str]) -> bool:
    """Whether the POSIX reading calls a program of the system a read or harmless."""
    return _posix_harmless(name, arguments) or _posix_reads(name, arguments)


def _reaches_out(arguments: Sequence[str]) -> bool:
    r"""Whether an argument names another machine: ``\\host\share``.

    Reading such a path signs this person in to that machine, which is how a
    read gives something away.
    """
    return any(_other_machine(argument) for argument in arguments)


def _other_machine(argument: str) -> bool:
    r"""Whether ``argument`` holds a path that starts at another machine.

    Windows reads ``/`` as ``\``, so the two leading separators may be mixed.
    A parameter may carry the path after a colon (``-Path:\\host\share``), the
    path may name its provider first (``FileSystem::\\host\share``), and an
    argument may be a list of paths set apart by commas: each one is tested.
    """
    if argument.startswith("-") and ":" in argument:
        argument = argument.split(":", 1)[1]
    for element in argument.split(","):
        path = element.rsplit("::", 1)[-1]
        if len(path) > 1 and path[0] in "\\/" and path[1] in "\\/":
            return True
    return False


_ENVIRONMENT_VARIABLE = re.compile(r"\$env:([A-Za-z_][A-Za-z0-9_]*)", re.I)
#: The drive that holds every environment variable, by its own name or its provider's.
_ENVIRONMENT_DRIVE = re.compile(r"(?<![\w$])env:|environment::", re.I)


def _shows_nothing_private(line: Line) -> bool:
    """Whether the line reads no environment variable beyond the dull ones.

    Nearly every command of PowerShell prints what it is handed, as its
    result or in its error, so a variable that may hold a secret is asked
    for wherever it stands on the line: the POSIX reading asks for ``echo``
    of the same variable. The ``Env:`` drive lists them all, as ``env`` does.
    The whole text is searched, quoted or not.
    """
    names = _ENVIRONMENT_VARIABLE.findall(line.source)
    if any(name.upper() not in DULL_VARIABLES for name in names):
        return False
    return _ENVIRONMENT_DRIVE.search(_ENVIRONMENT_VARIABLE.sub("", line.source)) is None


def reads(word: str, arguments: Sequence[str]) -> bool:
    """Whether the command that ``word`` starts only reads, as written."""
    written, _ = _bare(word)
    if _MOVES.fullmatch(written):
        return True
    if _reaches_out(arguments):
        return False
    if is_native(word):
        if written in ("mkdir", "more", "help", "oss", "pause", "prompt"):
            return False  # functions PowerShell defines: they write, or wait for a key
        return _native_reads(written, arguments)
    if canonical(word) not in READS:
        return False
    # Where the alias may not exist, the program of that name has to read too.
    return on_windows() or written not in NATIVE_ELSEWHERE or _native_reads(written, arguments)


def reads_only(line: Line) -> bool:
    """Whether every command on a plain line only reads.

    A line on which no program was found is not vouched for: there is
    nothing on it that the lists of reading commands speak for.
    """
    if not line.plain or not line.programs:
        return False
    if not _shows_nothing_private(line):
        return False
    return all(reads(word, arguments) for word, arguments in written(line))


def written(line: Line) -> Iterator[tuple[str, tuple[str, ...]]]:
    """Each command of ``line`` that starts a program, by the word it was written with."""
    names = iter(line.programs)
    for words in line.commands:
        if _starts_program(words[0], line):
            next(names, None)
            yield words[0], tuple(words[1:])


def _starts_program(first: str, line: Line) -> bool:
    name = canonical(first)
    return any(name == program for program, _ in line.programs)


def native_candidates(line: Line) -> list[str]:
    """The commands of ``line`` that start a program of the system, each as a line of its own.

    These are what the SDK's never-run list is asked about. A command of
    PowerShell is not: ``rm -LiteralPath x`` is no ``rm -r``.
    """
    return [
        shlex.join([_bare(word)[0], *arguments])
        for word, arguments in written(line)
        if is_native(word)
    ]


def never(line: Line) -> list[str]:
    """Why a command on ``line`` is never run, as far as PowerShell's own commands go.

    A program of the system (``git``, ``shutdown``) is judged by the SDK's
    list, from the candidates. This is the same floor for the commands only
    PowerShell has.
    """
    reasons: list[str] = []
    if not line.accountable:
        # Not every command was found: the text is all there is to go by.
        reasons += [reason for pattern, reason in _RAW_FLOOR if pattern.search(line.source)]
    names = [name for name, _ in line.programs]
    for name, arguments in line.programs:
        if name == "remove-item" and any(
            _RECURSE_OR_FORCE.match(argument.lower()) for argument in arguments
        ):
            reasons.append("recursive delete")
        elif name in _DESTROYS:
            reasons.append("destroys a filesystem")
        elif name in _STOPS:
            reasons.append("stops the machine")
    if "invoke-expression" in names and any(name in _DOWNLOADS for name in names):
        reasons.append("runs a download")
    return list(dict.fromkeys(reasons))
