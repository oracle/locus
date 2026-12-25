# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The scanner: one pass over a command line, word by word, that stops at anything it cannot
read with certainty; and :func:`inspect`, which runs it.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from locus_code.engine.shellguard.reading import (
    _ASSIGNMENT,
    _FIND_RUNS,
    _NAME,
    _PLACEHOLDER,
    _SIMPLE_PARAMETER,
    _SPECIAL,
    _SPECIAL_IN_DOUBLE,
    FOREIGN_SHELLS,
    KEYWORDS,
    MAX_COMMANDS,
    MAX_DEPTH,
    MAX_LINE,
    MAX_SUFFIXES,
    PREFIXES,
    REDEFINING,
    SHELLS,
    UNREAD_LANGUAGE,
    WRAPPERS,
    Line,
)
from locus_code.engine.shellguard.words import _assigns, _closing_brace, _closing_paren, _Word
from locus_code.engine.winpaths import names_folder, on_windows, program_name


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


class _Scan:
    def __init__(self, source: str, *, depth: int) -> None:
        self.s = source
        self.depth = depth
        self.opaque: list[str] = []
        self.barred: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.candidates: list[str] = []
        self.programs: list[tuple[str, tuple[str, ...]]] = []
        self.inputs: list[str] = []
        #: The words of the command being read, and the word being read.
        self.words: list[_Word] = []
        self.word: _Word | None = None
        #: A redirection operator whose target has not been read yet.
        self.redirect: str | None = None
        #: The here-documents opened on this line: delimiter, tabs stripped, expands.
        self.heredocs: list[tuple[str, bool, bool]] = []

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
        self.inputs.extend(sub.inputs)
        # What a nested line hands to cmd or PowerShell is as unread as on this one.
        for why in sub.opaque:
            if why.endswith(UNREAD_LANGUAGE):
                self._opaque(why)

    # ------------------------------------------------------------- run --

    def run(self) -> Line:
        s, n = self.s, len(self.s)
        i = 0
        while i < n:
            c = s[i]
            if c == "\\":
                i = self._escape(i)
            elif c == "'":
                i = self._single(i)
            elif c == '"':
                word = self._open()
                if word.quoted_at is None:
                    word.quoted_at = word.size
                i = self._double(i + 1, word)
            elif c == "$":
                i = self._dollar(i, self._open(), in_double=False)
            elif c == "`":
                i = self._backtick(i, self._open())
            elif c == "#" and self.word is None:
                end = s.find("\n", i)
                i = n if end < 0 else end
            elif c in " \t":
                self._end_word()
                i += 1
            elif c == "\n":
                i = self._newline(i)
            elif c in ";&|()":
                i = self._operator(i)
            elif c in "<>":
                i = self._angle(i)
            else:
                i = self._plain(i)
        self._end_command()
        return Line(
            source=s,
            opaque=tuple(self.opaque),
            barred=tuple(self.barred),
            commands=tuple(self.commands),
            candidates=tuple(dict.fromkeys(self.candidates)),
            programs=tuple(self.programs),
            inputs=tuple(self.inputs),
        )

    # ------------------------------------------------------------ words --

    def _open(self) -> _Word:
        """The word being read, begun now when none is."""
        if self.word is None:
            self.word = _Word()
        return self.word

    def _end_word(self) -> None:
        if self.word is None:
            return
        if self.redirect is not None:
            self._redirect(self.redirect, self.word)
            self.redirect = None
        else:
            self.words.append(self.word)
        self.word = None

    def _end_command(self) -> None:
        self._end_word()
        if self.redirect is not None:
            self._opaque("a redirection with no target")
            self.redirect = None
        if self.words:
            self._command(self.words)
            self.words.clear()

    def _escape(self, i: int) -> int:
        """A backslash: the character after it is taken as it is."""
        s = self.s
        if i + 1 >= len(s):
            self._opaque("a line that ends in a backslash")
            return i + 1
        if s[i + 1] == "\n":
            return i + 2  # a continued line
        self._open().add(s[i + 1], quoted=True)
        return i + 2

    def _single(self, i: int) -> int:
        """A part in single quotes: everything up to the closing quote, as it is."""
        s = self.s
        end = s.find("'", i + 1)
        word = self._open()
        if end < 0:
            self._opaque("an unbalanced quote")
            word.add(s[i + 1 :], quoted=True)
            return len(s)
        word.add(s[i + 1 : end], quoted=True)
        if word.quoted_at is None:
            word.quoted_at = word.size
        return end + 1

    def _plain(self, i: int) -> int:
        """A run of ordinary characters, up to the next one that means something."""
        s = self.s
        special = _SPECIAL.search(s, i + 1)
        stop = special.start() if special else len(s)
        run = s[i:stop]
        word = self._open()
        if any(ch in run for ch in "*?["):
            word.globs = True
        if "{" in run:
            word.braces = True
        word.add_plain(run)
        return stop

    # -------------------------------------------------------- operators --

    def _newline(self, i: int) -> int:
        """The end of a line: the command ends, and the here-documents it opened follow."""
        self._end_command()
        i += 1
        for delimiter, strip_tabs, expands in self.heredocs:
            i = self._heredoc_body(i, delimiter, strip_tabs, expands)
        self.heredocs = []
        return i

    def _operator(self, i: int) -> int:
        """``;``, ``&``, ``|`` or a parenthesis: where one command ends and another begins."""
        s, c = self.s, self.s[i]
        if c == ";":
            self._end_command()
            if s.startswith((";;", ";&"), i):
                self._opaque("a case statement")
                i += 1
            return i + 1
        if c == "&":
            if s.startswith("&&", i):
                self._end_command()
                return i + 2
            if s.startswith("&>", i):
                self._end_word()
                self.redirect = "&>"
                return i + (3 if s.startswith("&>>", i) else 2)
            self._end_command()
            self._bar("it starts a command in the background")
            return i + 1
        if c == "|":
            self._end_command()
            return i + (2 if s.startswith(("||", "|&"), i) else 1)
        if c == "(" and self.word is not None:
            self._opaque("a function definition or a pattern in parentheses")
        else:
            self._opaque("a subshell or command group")
        self._end_command()
        return i + 1

    def _angle(self, i: int) -> int:
        """``<`` or ``>``: a redirection, a here-document or a process substitution."""
        s = self.s
        if self.word is not None and self.word.bare and self.word.text.isdigit():
            self.word = None  # the descriptor in `2>`, not an argument
        else:
            self._end_word()
        if self.redirect is not None:
            self._opaque("a redirection with no target")
            self.redirect = None
        if s.startswith(("<(", ">("), i):
            self._opaque("a process substitution")
            end = _closing_paren(s, i + 2)
            word = self.word = _Word()
            word.expands = True
            word.add(_PLACEHOLDER)
            if end < 0:
                self._opaque("an unbalanced parenthesis")
                return len(s)
            self._nested(s[i + 2 : end - 1])
            return end
        if s.startswith("<<", i) and not s.startswith("<<<", i):
            self._opaque("a here-document")
            strip_tabs = s.startswith("<<-", i)
            delimiter, quoted, i = self._heredoc_word(i + (3 if strip_tabs else 2))
            if delimiter:
                self.heredocs.append((delimiter, strip_tabs, not quoted))
            return i
        for op in ("<<<", "<&", "<>", "<", ">>", ">&", ">|", ">"):
            if s.startswith(op, i):
                self.redirect = op
                return i + len(op)
        return i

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
            word.add_variable(inner, s[i : end + 1])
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
            word.add_variable(name.group(), s[i : name.end()])
            return name.end()
        if nxt and (nxt.isdigit() or nxt in "@*#?$!-"):
            word.expands = True
            word.add_variable(nxt, s[i : i + 2])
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
        if op in ("<", "<>", "<<<"):
            self.inputs.append(target.argument)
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
        if on_windows():
            base = self._on_windows(name, base)
        if base in REDEFINING:
            self._opaque(f"{base}, which evaluates text or redefines commands")
        # Each argument as the read-only check is to read it: a word the
        # shell rewrites before the program sees it is marked as one.
        arguments = tuple(w.argument for w in rest[1:])
        self.programs.append((name, arguments))
        if base and _PLACEHOLDER not in base:
            self._candidate([base, *arguments])
        self._wrapped(base, arguments)

    def _candidate(self, words: Sequence[str]) -> None:
        self.candidates.append(shlex.join(words).replace(_PLACEHOLDER, "x"))

    def _on_windows(self, name: str, base: str) -> str:
        r"""The program ``name`` starts on Windows, where one program goes by several names.

        ``GIT.EXE`` and ``C:\Git\cmd\git`` both start ``git``, and the rules
        are tested against that. A line that spells a program any other way
        than by its bare name is not approved by itself.
        """
        found = program_name(name)
        if names_folder(name):
            self._bar("it names a program by its path")
        elif found != base:
            self._bar("it names a program by its Windows file name")
        self._foreign(found)
        return found

    def _foreign(self, base: str) -> None:
        if base in FOREIGN_SHELLS:
            self._opaque(f"{base}, {UNREAD_LANGUAGE}")

    def _bare(self, word: str) -> str:
        """The program a word handed to a wrapper would start, without its folder."""
        if not on_windows():
            return word.rsplit("/", 1)[-1] or word
        found = program_name(word) or word
        self._foreign(found)
        return found

    def _wrapped(self, base: str, arguments: Sequence[str]) -> None:
        """The commands a wrapper, a shell or ``find -exec`` is handed."""
        if base in WRAPPERS:
            tried = 0
            for at, argument in enumerate(arguments):
                if argument.startswith("-") or _ASSIGNMENT.match(argument):
                    continue
                self._candidate([self._bare(argument), *arguments[at + 1 :]])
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
                        self._candidate([self._bare(run[0]), *run[1:]])
