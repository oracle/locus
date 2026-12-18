# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A second, deliberately narrow reading of a shell command line.

The permission gate lets some command lines run without asking: lines that
only read, and lines an allow rule covers. Both depend on knowing every
command a line runs. The SDK's parser answers that for the gate, and a parser
that is wrong about one quoting rule hides a command behind an allowed one.

This module reads the line again, on its own, and only vouches for a small
grammar it fully understands:

- words, with single quotes, double quotes and backslashes;
- variables used as arguments (``$HOME``, ``${HOME}``);
- commands joined by ``;``, ``&&``, ``||``, ``|``, ``|&`` and newlines;
- comments, and redirections.

Anything else is named and reported, never guessed at:

``opaque``
    The line holds something outside that grammar, so not every command on it
    can be accounted for: ANSI-C quoting (``$'…'``), a here-document, a
    command, process or arithmetic substitution, backticks, a subshell or
    group, a shell keyword (``if``, ``for``, ``while``, ``case``,
    ``function`` …), a program named by an expansion or a pattern, a builtin
    that evaluates text or redefines commands (``eval``, ``source``,
    ``alias``, ``trap``), or an unbalanced quote.
``barred``
    Every command is accounted for, but the line does something that must not
    be approved automatically: it starts a command in the background, writes
    a file through a redirection, sets a variable in front of a command, or
    names a program by its path.

A line that is neither is :attr:`Line.plain`. The gate approves a line
automatically only when it is plain *and* the SDK's parser found the same
words (:func:`agrees`).

Whatever the line is, :attr:`Line.candidates` lists every command the scan
could find, keywords and assignments taken off the front and the program
reduced to its bare name, so that deny and ask rules are tested against
``touch x`` whether it was written ``/usr/bin/touch x``, ``then touch x`` or
on the line after a here-document.

A line longer than :data:`MAX_LINE` is not read at all.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

__all__ = ["MAX_LINE", "Line", "agrees", "harmless", "inspect", "reads", "reads_only"]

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
    programs: tuple[tuple[str, tuple[str, ...]], ...] = ()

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


def inspect(source: str) -> Line:
    """Read ``source``. Never raises, never runs anything."""
    if len(source) > MAX_LINE:
        return Line(source=source, too_long=True)
    return _inspect(source)


@lru_cache(maxsize=256)
def _inspect(source: str) -> Line:
    return _Scan(source, depth=0).run()


def agrees(line: Line, parsed: Any) -> bool:
    """Whether the SDK's parser found the same commands, word for word.

    ``parsed`` is a :class:`locus.control.shell.ShellCommand`. Two readings
    that differ mean one of them is wrong, and the line is not vouched for.
    """
    if not line.plain or not getattr(parsed, "parsed", False):
        return False
    if getattr(parsed, "has_substitution", False):
        return False
    theirs = [tuple(c.words) for c in parsed.commands if not getattr(c, "origin", "")]
    return theirs == list(line.commands)


# ------------------------------------------------------------------- scan --


class _Word:
    __slots__ = ("braces", "expands", "globs", "parts", "quoted_at", "size")

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0
        #: Length of the word when its first quoted or escaped part began.
        self.quoted_at: int | None = None
        self.expands = False
        self.globs = False
        self.braces = False

    def add(self, text: str, *, quoted: bool = False) -> None:
        if quoted and self.quoted_at is None:
            self.quoted_at = self.size
        if text:
            self.parts.append(text)
            self.size += len(text)

    @property
    def text(self) -> str:
        return "".join(self.parts)

    @property
    def bare(self) -> bool:
        """No quote, escape or expansion anywhere in it."""
        return self.quoted_at is None and not self.expands


class _Scan:
    def __init__(self, source: str, *, depth: int) -> None:
        self.s = source
        self.depth = depth
        self.opaque: list[str] = []
        self.barred: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.candidates: list[str] = []
        self.programs: list[tuple[str, tuple[str, ...]]] = []

    # ------------------------------------------------------------ notes --

    def _opaque(self, why: str) -> None:
        if why not in self.opaque:
            self.opaque.append(why)

    def _bar(self, why: str) -> None:
        if why not in self.barred:
            self.barred.append(why)

    def _nested(self, inner: str) -> None:
        """A substitution's text: its commands are candidates too."""
        if self.depth >= MAX_DEPTH:
            self._opaque("substitutions nested too deep to follow")
            return
        sub = _Scan(inner, depth=self.depth + 1).run()
        self.candidates.extend(sub.candidates)

    # ------------------------------------------------------------- run --

    def run(self) -> Line:
        s, n = self.s, len(self.s)
        words: list[_Word] = []
        word: _Word | None = None
        redirect: str | None = None
        heredocs: list[tuple[str, bool, bool]] = []
        i = 0

        def end_word() -> None:
            nonlocal word, redirect
            if word is None:
                return
            if redirect is not None:
                self._redirect(redirect, word)
                redirect = None
            else:
                words.append(word)
            word = None

        def end_command() -> None:
            nonlocal redirect
            end_word()
            if redirect is not None:
                self._opaque("a redirection with no target")
                redirect = None
            if words:
                self._command(words)
                words.clear()

        while i < n:
            c = s[i]
            if c == "\\":
                if i + 1 >= n:
                    self._opaque("a line that ends in a backslash")
                    i += 1
                elif s[i + 1] == "\n":
                    i += 2  # a continued line
                else:
                    word = word or _Word()
                    word.add(s[i + 1], quoted=True)
                    i += 2
            elif c == "'":
                end = s.find("'", i + 1)
                word = word or _Word()
                if end < 0:
                    self._opaque("an unbalanced quote")
                    word.add(s[i + 1 :], quoted=True)
                    i = n
                else:
                    word.add(s[i + 1 : end], quoted=True)
                    if word.quoted_at is None:
                        word.quoted_at = word.size
                    i = end + 1
            elif c == '"':
                word = word or _Word()
                if word.quoted_at is None:
                    word.quoted_at = word.size
                i = self._double(i + 1, word)
            elif c == "$":
                word = word or _Word()
                i = self._dollar(i, word, in_double=False)
            elif c == "`":
                word = word or _Word()
                i = self._backtick(i, word)
            elif c == "#" and word is None:
                end = s.find("\n", i)
                i = n if end < 0 else end
            elif c in " \t":
                end_word()
                i += 1
            elif c == "\n":
                end_command()
                i += 1
                for delimiter, strip_tabs, expands in heredocs:
                    i = self._heredoc_body(i, delimiter, strip_tabs, expands)
                heredocs = []
            elif c == ";":
                end_command()
                if s.startswith((";;", ";&"), i):
                    self._opaque("a case statement")
                    i += 1
                i += 1
            elif c == "&":
                if s.startswith("&&", i):
                    end_command()
                    i += 2
                elif s.startswith("&>", i):
                    end_word()
                    redirect = "&>"
                    i += 3 if s.startswith("&>>", i) else 2
                else:
                    end_command()
                    self._bar("it starts a command in the background")
                    i += 1
            elif c == "|":
                end_command()
                i += 2 if s.startswith(("||", "|&"), i) else 1
            elif c in "()":
                if c == "(" and word is not None:
                    self._opaque("a function definition or a pattern in parentheses")
                else:
                    self._opaque("a subshell or command group")
                end_command()
                i += 1
            elif c in "<>":
                if word is not None and word.bare and word.text.isdigit():
                    word = None  # the descriptor in `2>`, not an argument
                else:
                    end_word()
                if redirect is not None:
                    self._opaque("a redirection with no target")
                    redirect = None
                if s.startswith(("<(", ">("), i):
                    self._opaque("a process substitution")
                    end = _closing_paren(s, i + 2)
                    word = _Word()
                    word.expands = True
                    word.add(_PLACEHOLDER)
                    if end < 0:
                        self._opaque("an unbalanced parenthesis")
                        i = n
                    else:
                        self._nested(s[i + 2 : end - 1])
                        i = end
                elif s.startswith("<<", i) and not s.startswith("<<<", i):
                    self._opaque("a here-document")
                    strip_tabs = s.startswith("<<-", i)
                    delimiter, quoted, i = self._heredoc_word(i + (3 if strip_tabs else 2))
                    if delimiter:
                        heredocs.append((delimiter, strip_tabs, not quoted))
                else:
                    for op in ("<<<", "<&", "<>", "<", ">>", ">&", ">|", ">"):
                        if s.startswith(op, i):
                            redirect = op
                            i += len(op)
                            break
            else:
                special = _SPECIAL.search(s, i + 1)
                stop = special.start() if special else n
                run = s[i:stop]
                word = word or _Word()
                if any(ch in run for ch in "*?["):
                    word.globs = True
                if "{" in run:
                    word.braces = True
                word.add(run)
                i = stop
        end_command()
        return Line(
            source=s,
            opaque=tuple(self.opaque),
            barred=tuple(self.barred),
            commands=tuple(self.commands),
            candidates=tuple(dict.fromkeys(self.candidates)),
            programs=tuple(self.programs),
        )

    # ----------------------------------------------------------- quotes --

    def _double(self, i: int, word: _Word) -> int:
        """Read up to the closing ``"``; returns the index after it."""
        s, n = self.s, len(self.s)
        while i < n:
            found = _SPECIAL_IN_DOUBLE.search(s, i)
            if found is None:
                break
            j = found.start()
            word.add(s[i:j], quoted=True)
            c = s[j]
            if c == '"':
                return j + 1
            if c == "\\":
                nxt = s[j + 1] if j + 1 < n else ""
                if nxt == "\n":
                    pass
                elif nxt and nxt in '$`"\\':
                    word.add(nxt, quoted=True)
                else:
                    word.add("\\" + nxt, quoted=True)
                i = j + 2
            elif c == "`":
                i = self._backtick(j, word)
            else:
                i = self._dollar(j, word, in_double=True)
        self._opaque("an unbalanced quote")
        word.add(s[i:], quoted=True)
        return n

    def _backtick(self, i: int, word: _Word) -> int:
        s, n = self.s, len(self.s)
        self._opaque("a command substitution")
        word.expands = True
        word.add(_PLACEHOLDER)
        j = i + 1
        while j < n:
            if s[j] == "\\":
                j += 2
                continue
            if s[j] == "`":
                self._nested(s[i + 1 : j])
                return j + 1
            j += 1
        self._opaque("an unbalanced quote")
        return n

    def _dollar(self, i: int, word: _Word, *, in_double: bool) -> int:
        """What follows a ``$`` at ``i``; returns the index after it."""
        s, n = self.s, len(self.s)
        nxt = s[i + 1] if i + 1 < n else ""
        if nxt == "(":
            word.expands = True
            word.add(_PLACEHOLDER)
            if s.startswith("$((", i):
                self._opaque("an arithmetic expansion")
            else:
                self._opaque("a command substitution")
            end = _closing_paren(s, i + 2)
            if end < 0:
                self._opaque("an unbalanced parenthesis")
                return n
            self._nested(s[i + 2 : end - 1])
            return end
        if nxt == "{":
            end = _closing_brace(s, i + 2)
            word.expands = True
            if end < 0:
                self._opaque("an unbalanced brace")
                word.add(s[i:])
                return n
            inner = s[i + 2 : end]
            if not _SIMPLE_PARAMETER.fullmatch(inner):
                self._opaque("a parameter expansion that does more than read a variable")
            word.add(s[i : end + 1])
            return end + 1
        if nxt == "[":
            self._opaque("an arithmetic expansion")
            word.expands = True
            word.add("$")
            return i + 1
        if nxt == "'" and not in_double:
            self._opaque("ANSI-C quoting ($'…')")
            j = i + 2
            chars: list[str] = []
            while j < n and s[j] != "'":
                if s[j] == "\\" and j + 1 < n:
                    chars.append(s[j + 1])
                    j += 2
                else:
                    chars.append(s[j])
                    j += 1
            if j >= n:
                self._opaque("an unbalanced quote")
            word.add("".join(chars), quoted=True)
            if word.quoted_at is None:
                word.quoted_at = word.size
            return min(j + 1, n)
        if nxt == '"' and not in_double:
            self._opaque('locale quoting ($"…")')
            return i + 1
        name = _NAME.match(s, i + 1)
        if name is not None:
            word.expands = True
            word.add(s[i : name.end()])
            return name.end()
        if nxt and (nxt.isdigit() or nxt in "@*#?$!-"):
            word.expands = True
            word.add(s[i : i + 2])
            return i + 2
        word.add("$")
        return i + 1

    # -------------------------------------------------------- heredocs --

    def _heredoc_word(self, i: int) -> tuple[str, bool, int]:
        """The delimiter after ``<<``, quotes removed as the shell removes them."""
        s, n = self.s, len(self.s)
        while i < n and s[i] in " \t":
            i += 1
        out: list[str] = []
        quoted = False
        while i < n and s[i] not in " \t\n;&|<>()":
            c = s[i]
            if c == "\\" and i + 1 < n:
                quoted = True
                out.append(s[i + 1])
                i += 2
            elif c in "'\"":
                quoted = True
                end = s.find(c, i + 1)
                if end < 0:
                    self._opaque("an unbalanced quote")
                    out.append(s[i + 1 :])
                    i = n
                else:
                    out.append(s[i + 1 : end])
                    i = end + 1
            else:
                out.append(c)
                i += 1
        return "".join(out), quoted, i

    def _heredoc_body(self, i: int, delimiter: str, strip_tabs: bool, expands: bool) -> int:
        """Skip a here-document's body; returns the index after its last line."""
        s, n = self.s, len(self.s)
        start = i
        while i < n:
            end = s.find("\n", i)
            line = s[i:] if end < 0 else s[i:end]
            after = n if end < 0 else end + 1
            if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                if expands:
                    self._body_substitutions(s[start:i])
                return after
            i = after
        if expands:
            self._body_substitutions(s[start:])
        return n

    def _body_substitutions(self, body: str) -> None:
        """An unquoted here-document runs the substitutions in its body."""
        i, n = 0, len(body)
        while i < n:
            c = body[i]
            if c == "\\":
                i += 2
            elif body.startswith("$(", i):
                end = _closing_paren(body, i + 2)
                if end < 0:
                    return
                self._nested(body[i + 2 : end - 1])
                i = end
            elif c == "`":
                end = body.find("`", i + 1)
                if end < 0:
                    return
                self._nested(body[i + 1 : end])
                i = end + 1
            else:
                i += 1

    # -------------------------------------------------------- commands --

    def _redirect(self, op: str, target: _Word) -> None:
        text = target.text
        if op == "<" and text.startswith(("/dev/tcp/", "/dev/udp/")):
            self._bar("it opens a network connection through a redirection")
        if op in ("<", "<<<", "<&"):
            return
        if op == ">&" and target.bare and (text.isdigit() or text == "-"):
            return  # joins two descriptors, writes nothing new
        if text == "/dev/null" and not target.expands:
            return
        self._bar("it writes a file through a redirection")

    def _command(self, words: Sequence[_Word]) -> None:
        if len(self.commands) >= MAX_COMMANDS:
            self._opaque("more commands than the check follows")
            return
        self.commands.append(tuple(w.text for w in words))
        at = 0
        while at < len(words):
            w = words[at]
            if w.bare and w.text in KEYWORDS:
                self._opaque(f"the shell keyword {w.text}")
            elif w.bare and w.text in PREFIXES:
                if w.text == "time" and at + 1 < len(words) and words[at + 1].text == "-p":
                    at += 1
            elif _assigns(w):
                self._bar("it sets a variable in front of a command")
            else:
                break
            at += 1
        rest = words[at:]
        if not rest:
            return
        program = rest[0]
        name = program.text
        if program.expands:
            self._opaque("a program named by an expansion")
        elif name != "[" and (program.globs or program.braces):
            self._opaque("a program named by a pattern")
        if "/" in name or name.startswith("~"):
            self._bar("it names a program by its path")
        base = name.rsplit("/", 1)[-1]
        if base in REDEFINING:
            self._opaque(f"{base}, which evaluates text or redefines commands")
        arguments = tuple(w.text for w in rest[1:])
        self.programs.append((name, arguments))
        if base and _PLACEHOLDER not in base:
            self._candidate([base, *arguments])
        self._wrapped(base, arguments)

    def _candidate(self, words: Sequence[str]) -> None:
        self.candidates.append(shlex.join(words).replace(_PLACEHOLDER, "x"))

    def _wrapped(self, base: str, arguments: Sequence[str]) -> None:
        """The commands a wrapper, a shell or ``find -exec`` is handed."""
        if base in WRAPPERS:
            tried = 0
            for at, argument in enumerate(arguments):
                if argument.startswith("-") or _ASSIGNMENT.match(argument):
                    continue
                self._candidate([argument.rsplit("/", 1)[-1] or argument, *arguments[at + 1 :]])
                tried += 1
                if tried >= MAX_SUFFIXES:
                    break
        elif base in SHELLS:
            for at, argument in enumerate(arguments[:-1]):
                if argument.startswith("-") and not argument.startswith("--") and "c" in argument:
                    self._nested(arguments[at + 1])
                    break
        elif base == "eval":
            self._nested(" ".join(arguments))
        elif base == "find":
            for at, argument in enumerate(arguments):
                if argument in _FIND_RUNS:
                    run = list(arguments[at + 1 :])
                    for stop in (";", "+"):
                        if stop in run:
                            run = run[: run.index(stop)]
                    if run:
                        self._candidate([run[0].rsplit("/", 1)[-1] or run[0], *run[1:]])


def _assigns(word: _Word) -> bool:
    """Whether ``word`` is ``NAME=value`` with the name written plainly."""
    found = _ASSIGNMENT.match(word.text)
    if found is None:
        return False
    return word.quoted_at is None or word.quoted_at >= found.end()


def _closing_paren(text: str, start: int) -> int:
    """Index just past the ``)`` closing a group opened before ``start``; -1 if none."""
    depth = 1
    quote = ""
    j, n = start, len(text)
    while j < n:
        c = text[j]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            j += 1
        elif quote == '"':
            if c == '"':
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def _closing_brace(text: str, start: int) -> int:
    """Index of the ``}`` closing a ``${`` opened before ``start``; -1 if none."""
    depth = 1
    j, n = start, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1


# -------------------------------------------------------------- read-only --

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
    # -o FILE in any cluster (-uo, -ro, -uopb10), --output and its abbreviations,
    # and --compress-program, which names a program to run.
    return not any(
        "o" in _short(option) or option.startswith(("--o", "--co"))
        for option in _options(arguments)
    )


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
    return not any(
        "C" in _short(option) or option.startswith("--c") for option in _options(arguments)
    )


def _tree_reads(arguments: Sequence[str]) -> bool:
    # -o FILE writes the listing; -R with -H writes an index into each directory.
    return not any(
        "o" in _short(option) or "R" in _short(option) or option.startswith("--o")
        for option in _options(arguments)
    )


def _rg_reads(arguments: Sequence[str]) -> bool:
    # --pre and --hostname-bin name a program to run.
    return not any(option.startswith(("--pre", "--hostname-bin")) for option in arguments)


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


def _git_reads(arguments: Sequence[str]) -> bool:
    # The subcommand comes first: `git -c core.fsmonitor=… status` runs a program,
    # and so does `-c diff.external=…`. --output writes a file, abbreviated or not.
    if not arguments or arguments[0] not in GIT_READS:
        return False
    return not any(a.startswith("--ou") or a == "--ext-diff" for a in arguments[1:])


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


# --------------------------------------------------------------- harmless --
#
# Commands that change nothing and start nothing, beyond the SDK's read-only
# list: shell builtins that print or move within the line, programs that
# report on the machine, filters that read their input and write to their
# output, and a tool asked for its version. A person watching a coding agent
# is not helped by being asked about `echo ---` between two listings. The
# gate takes this module's word alone for these, so each is here only in the
# form that cannot write a file, start a program or reach the network.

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
    "arch": None,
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
_VERSIONED = frozenset(
    {
        "python", "python3", "node", "npm", "npx", "pnpm", "yarn", "bun", "deno", "git", "go",
        "cargo", "rustc", "rustup", "java", "javac", "mvn", "gradle", "ruby", "gem", "php",
        "pip", "pip3", "uv", "poetry", "docker", "kubectl", "helm", "terraform", "gh", "make",
        "cmake", "gcc", "g++", "cc", "clang", "tsc", "pytest", "ruff", "mypy", "jq", "rg", "oci",
        "aws", "gcloud", "az", "brew", "swift", "dotnet", "perl", "bash", "zsh", "sqlite3",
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
    "rustc": frozenset({"-V"}),
    "cargo": frozenset({"-V"}),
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
