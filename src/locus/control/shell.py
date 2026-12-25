# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a shell command line will actually run.

A gate that decides about shell commands has to know which programs a line
starts. Matching patterns against the raw text gets this wrong in both
directions, and both directions have been observed:

- **Refusing what is harmless.** ``pytest -k shutdown`` and
  ``git commit -m "handle shutdown"`` mention a dangerous word without running
  it. A deny list matched against the text refuses both, and a gate that
  refuses ordinary work gets switched off.
- **Allowing what is not.** ``find . -exec rm -rf {} ;`` starts with a
  read-only program, and so does ``env rm -rf build``. An allow list anchored
  at the start of the line waves both through.

:func:`parse_command` splits a line into the simple commands it runs — across
``;``, ``&&``, ``||``, pipes and newlines, inside ``$(...)``, backticks and
``<(...)``, behind ``sudo``/``env``/``timeout``-style wrappers, behind the
shell's keywords (``then``, ``do``), after ``find -exec``, ``xargs``,
``sh -c`` and ``eval`` — and says which program each one is. Behind a
wrapper whose options it does not model (``flock``, ``su``, ``watch`` …) it
does not guess where the command starts: every argument that could start
one is reported as a command the line may run. Quoted text
stays a word, so a commit message is never mistaken for a command, and a
quoted ``;`` is never mistaken for the end of one.

It is a seatbelt, not a shell. It reads the grammar it models: words with
single quotes, double quotes and backslashes, variables, the substitutions
and wrappers above, redirections and here-documents. Anything else comes back
with ``parsed=False``: an unbalanced quote, ANSI-C or locale quoting
(``$'...'``, ``$"..."``), a quote inside ``${...}``, a here-document
delimiter the shell would expand. Callers are expected to fail closed on
that: treat the line as unknown rather than as harmless.

What it reports is what the line starts, as written. It does not know what a
variable holds or which files a pattern matches, so it says which words the
shell will rewrite (:attr:`SimpleCommand.expanded`) and leaves the caller to
treat them as unknown. It does not follow aliases or functions, and it cannot
say what a started program goes on to do. Confining that is the job of a
sandbox.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field


__all__ = ["ShellCommand", "SimpleCommand", "parse_command"]

#: Deeper than this, nested ``sh -c "sh -c ..."`` stops being unpacked and the
#: line is reported as not parsed. Nobody writes eight levels on purpose.
_MAX_DEPTH = 8

#: Shells whose ``-c`` argument is itself a command line.
SHELLS = frozenset({"sh", "bash", "zsh", "ksh", "dash", "ash", "mksh", "fish", "busybox"})

#: Words that run the command after them: ``sudo rm`` runs ``rm``.
_WRAPPERS = frozenset(
    {
        "sudo",
        "doas",
        "env",
        "nohup",
        "time",
        "command",
        "builtin",
        "exec",
        "nice",
        "ionice",
        "stdbuf",
        "timeout",
        "gtimeout",
        "unbuffer",
        "chronic",
        "setsid",
    }
)

#: Wrappers read loosely. Each takes the command it runs after options and
#: values of its own (a lock file, a priority, a user), or as one argument
#: that holds a whole command line. The reader does not model those options.
#: It takes every argument that could start the command as a command the line
#: may run (:func:`_handed_on`), which finds the real one and a few that are
#: not; the extra ones can only make a label stricter.
_LOOSE_WRAPPERS = frozenset(
    {
        "su",
        "runuser",
        "chrt",
        "taskset",
        "caffeinate",
        "watch",
        "strace",
        "ltrace",
        "flock",
        "chroot",
        "arch",
        "noglob",
        "parallel",
    }
)

#: How many arguments of a loosely read wrapper are tried as the start of the
#: command it runs. A wrapper given more than this is reported as not parsed.
_MAX_CANDIDATES = 8

#: What tells an argument that is a command line from one that is a word.
_COMMAND_LINE = re.compile(r"[\s;|&$`()<>]")

#: ``sudo`` options that take a value, in their short and their long spelling.
_SUDO_VALUES = (
    frozenset({"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "-R"})
    | frozenset({"--user", "--group", "--host", "--prompt", "--chdir", "--role", "--type"})
    | frozenset({"--close-from", "--other-user", "--command-timeout", "--chroot"})
)

#: Options of a wrapper that take a value, so the value is not taken for the
#: wrapped program's name.
_OPTION_VALUES: dict[str, frozenset[str]] = {
    "sudo": _SUDO_VALUES,
    "doas": frozenset({"-u", "-C"}),
    "env": frozenset(
        {"-u", "-C", "-S", "-P", "-a", "--unset", "--chdir", "--split-string", "--argv0"}
    ),
    "exec": frozenset({"-a"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset(
        {"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"}
    ),
    "stdbuf": frozenset({"-i", "-o", "-e", "--input", "--output", "--error"}),
    "time": frozenset({"-o", "-f", "--output", "--format"}),
    "timeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "gtimeout": frozenset({"-s", "-k", "--signal", "--kill-after"}),
    "xargs": frozenset({"-I", "-n", "-P", "-L", "-l", "-s", "-d", "-E", "-e", "-a", "--max-args"}),
}

#: ``find`` actions that run a program, up to a ``;`` or ``+``.
_FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})

#: Words in front of a command that leave what it runs unchanged: grouping,
#: negation and the control-flow keywords. ``then touch x`` runs ``touch``.
#: ``for``, ``select``, ``case``, ``function`` and ``coproc`` take words of
#: their own first and are handled where the keywords are stepped over.
_KEYWORDS = frozenset(
    {"{", "}", "!", "if", "then", "elif", "else", "fi", "while", "until", "do", "done", "esac"}
)

_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PUNCTUATION = frozenset("();<>|&")
#: Stands in for a substitution's text in the outer line, so the outer line
#: tokenises as the shell would see it before expansion.
_PLACEHOLDER = "__locus_substitution__"

#: Characters the shell acts on when nothing quotes them: the operators, and
#: the characters that start an expansion or a file-name pattern. The scan
#: writes a quoted or escaped one as its stand-in from the Unicode
#: private-use area, so that after the quotes are gone a token still says
#: whether its ``;`` was an operator or an argument.
_MARK = {char: chr(0xE000 + n) for n, char in enumerate("();<>|&$*?[{},")}
_UNMARK = {mark: char for char, mark in _MARK.items()}
_RESTORE = str.maketrans(_UNMARK)

#: A brace group the shell expands into several words: ``{a,b}``, ``{1..3}``.
#: ``{}`` and ``{a}`` hold nothing to choose between and stay as written.
_BRACE_GROUP = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")

#: Inside backticks, a backslash before one of these is removed.
_BACKTICK_ESCAPE = re.compile(r"\\([$`\\])")


@dataclass(frozen=True)
class SimpleCommand:
    """One program the line runs, with its arguments.

    Attributes:
        argv: The program and its arguments, with assignments (``A=1``) and
            wrappers (``sudo``, ``env``, ``timeout 5``…) taken off the front.
            ``argv[0]`` is what will actually run.
        words: The words as written, wrappers included, redirections not.
        wrappers: The wrappers taken off, in order.
        redirects: ``(operator, target)`` pairs: ``(">", "out.txt")``.
        connector: The operator that joined this command to the one before
            it: ``""`` for the first, else ``;``, ``&&``, ``||``, ``|``, ``&``.
        pipeline: Commands sharing a number are one pipeline.
        origin: How it was reached: ``""`` at top level, else
            ``"substitution"``, ``"exec"`` (find), ``"xargs"``, ``"shell -c"``,
            ``"eval"`` or ``"wrapper"``. A ``"wrapper"`` command is one the
            line *may* run: an argument of a loosely read wrapper (``flock``,
            ``su``, ``watch`` …) that could be the start of its command, or
            a command line a wrapper is handed in an option (``env -S``).
        expanded: The words the shell rewrites before the program gets them,
            in the order written: a word with a ``$`` expansion or a
            substitution in it (in double quotes too), an unquoted file-name
            pattern (``*.py``) or an unquoted brace group (``{a,b}``). What
            such a word becomes is not known from the line: it may be several
            words, and any of them may be an option.
    """

    argv: tuple[str, ...]
    words: tuple[str, ...]
    wrappers: tuple[str, ...] = ()
    redirects: tuple[tuple[str, str], ...] = ()
    connector: str = ""
    pipeline: int = 0
    origin: str = ""
    expanded: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """The program's bare name — ``/usr/bin/rm`` and ``rm`` are both ``rm``."""
        return _basename(self.argv[0]) if self.argv else ""

    @property
    def text(self) -> str:
        """The command as written, words joined by single spaces."""
        return " ".join(self.words)

    @property
    def nested(self) -> bool:
        """Whether something else on the line runs this one."""
        return bool(self.origin)

    @property
    def writes_files(self) -> bool:
        """Whether a redirection writes somewhere other than ``/dev/null``.

        ``2>&1`` duplicates a descriptor and writes nothing new.
        """
        for op, target in self.redirects:
            if ">" not in op:
                continue
            if target == "/dev/null":
                continue
            if op.endswith("&") and (target.isdigit() or target == "-"):
                continue
            return True
        return False


@dataclass(frozen=True)
class ShellCommand:
    """A command line, split into the simple commands it runs.

    Attributes:
        source: The line as given.
        commands: Every simple command, nested ones included, in the order
            they appear.
        parsed: ``False`` when the line (or something nested in it) could not
            be tokenised. Treat such a line as unknown, never as harmless.
        has_substitution: Whether ``$(...)``, backticks or ``<(...)`` occur.
    """

    source: str
    commands: tuple[SimpleCommand, ...] = field(default_factory=tuple)
    parsed: bool = True
    has_substitution: bool = False

    @property
    def top_level(self) -> tuple[SimpleCommand, ...]:
        """The commands the line runs directly, not via another command."""
        return tuple(c for c in self.commands if not c.nested)

    @property
    def is_single(self) -> bool:
        """One plain command: nothing chained, piped, nested or redirected."""
        return (
            self.parsed
            and not self.has_substitution
            and len(self.commands) == 1
            and not self.commands[0].redirects
        )


def parse_command(source: str) -> ShellCommand:
    """Split ``source`` into the simple commands it runs. Never raises."""
    return _parse(source, depth=0, origin="", pipeline_base=0)


# ----------------------------------------------------------------- parsing --


class _UnreadableError(Exception):
    """The line holds a form this reader does not model.

    Raised inside the scan and caught there. The line comes back with
    ``parsed=False``, which callers treat as a command to ask about: a reader
    that is not sure what a line runs says so instead of guessing.
    """


def _parse(source: str, *, depth: int, origin: str, pipeline_base: int) -> ShellCommand:
    if depth > _MAX_DEPTH:
        return ShellCommand(source=source, parsed=False)
    scanned = _scan(source)
    tokens = _tokenise(scanned.outer) if scanned.ok else None
    unread = ShellCommand(source=source, parsed=False, has_substitution=bool(scanned.substitutions))
    if tokens is None:
        return unread
    try:
        commands, nested_strings, pipeline = _simple_commands(tokens, origin, pipeline_base)
    except _UnreadableError:
        return unread

    parsed = True
    nested_strings = [(s, "substitution") for s in scanned.substitutions] + nested_strings
    for line, how in nested_strings:
        sub = _parse(line, depth=depth + 1, origin=how, pipeline_base=pipeline + 1000)
        parsed = parsed and sub.parsed
        commands.extend(sub.commands)
        pipeline = max([pipeline, *(c.pipeline for c in sub.commands)])

    return ShellCommand(
        source=source,
        commands=tuple(commands),
        parsed=parsed,
        has_substitution=bool(scanned.substitutions),
    )


def _simple_commands(
    tokens: list[_Token], origin: str, pipeline_base: int
) -> tuple[list[SimpleCommand], list[tuple[str, str]], int]:
    """The commands of one tokenised line: ``(commands, nested lines, last pipeline)``.

    The nested lines are the command lines found in arguments (``sh -c``,
    ``eval``, a wrapper's), each with how it was reached, still to be parsed.
    """
    commands: list[SimpleCommand] = []
    nested_strings: list[tuple[str, str]] = []
    pipeline = pipeline_base
    for words, redirects, connector, expanded in _segments(tokens):
        if connector not in ("|", "|&"):
            pipeline += 1
        argv, wrappers, nested_argvs, nested_lines = _unwrap(words)
        if not argv and not wrappers and not words:
            continue
        commands.append(
            SimpleCommand(
                argv=tuple(argv),
                words=tuple(words),
                wrappers=tuple(wrappers),
                redirects=tuple(redirects),
                connector=connector,
                pipeline=pipeline,
                origin=origin,
                expanded=tuple(expanded),
            )
        )
        # What a wrapper runs takes the wrapper's place in the pipeline: it
        # reads what was piped to the wrapper. What ``find`` and ``xargs``
        # run is started once per file and stands by itself.
        place = pipeline
        for how, nested in nested_argvs:
            shares = how == "wrapper"
            if not shares:
                pipeline += 1
            inner, inner_wrappers, more_argvs, more_lines = _unwrap(nested)
            commands.append(
                SimpleCommand(
                    argv=tuple(inner),
                    words=tuple(nested),
                    wrappers=tuple(inner_wrappers),
                    connector=connector if shares else "",
                    pipeline=place if shares else pipeline,
                    origin=how,
                    expanded=_those_in(nested, expanded),
                )
            )
            # ``xargs sh -c '...'`` and ``find -exec sh -c '...'``: one more level.
            nested_lines.extend(more_lines)
            for more_how, more in more_argvs:
                pipeline += 1
                commands.append(
                    SimpleCommand(
                        argv=tuple(more),
                        words=tuple(more),
                        pipeline=pipeline,
                        origin=more_how,
                        expanded=_those_in(more, expanded),
                    )
                )
        nested_strings.extend(nested_lines)
    return commands, nested_strings, pipeline


def _those_in(words: list[str], expanded: list[str]) -> tuple[str, ...]:
    """The words of a nested command that its line marked as rewritten by the shell."""
    return tuple(word for word in words if word in expanded)


# ---------------------------------------------------------------- the scan --


@dataclass
class _Scanned:
    """A line after the scan.

    ``outer`` is the line with each substitution replaced by a placeholder,
    comments and here-document bodies dropped, and newlines turned into
    ``;``. ``ok`` is ``False`` when the line could not be read.
    """

    outer: str
    substitutions: list[str]
    ok: bool


@dataclass(frozen=True)
class _Heredoc:
    """A here-document opened on the line being scanned."""

    delimiter: str
    strip_tabs: bool
    #: Whether the body is expanded, which an unquoted delimiter asks for.
    expands: bool
    #: Index just past the delimiter word.
    end: int


def _quoted(char: str) -> str:
    """``char`` as it is written into the scan's output when a quote or a backslash covers it."""
    return _MARK.get(char, char)


def _literal(word: str) -> str:
    """``word`` written so that the tokeniser reads it back as one word, with nothing special in it."""
    return shlex.quote("".join(_quoted(char) for char in word))


def _scan(text: str) -> _Scanned:
    """Lift substitutions out of ``text``, drop comments, honour newlines.

    Quote-aware: inside single quotes nothing is special; inside double quotes
    ``$(...)`` and backticks still run, exactly as in a shell. A here-document
    body is skipped, except for the substitutions an unquoted delimiter
    expands. A form the scan does not model ends it with ``ok=False``.
    """
    if any(char in _UNMARK for char in text):
        # The stand-ins the scan writes for quoted characters. Nobody types
        # them, and a line that holds one cannot be read back faithfully.
        return _Scanned(outer="", substitutions=[], ok=False)
    scanner = _Scanner(text)
    try:
        scanner.run()
    except _UnreadableError:
        return _Scanned(outer="", substitutions=scanner.substitutions, ok=False)
    return _Scanned(outer="".join(scanner.out), substitutions=scanner.substitutions, ok=True)


class _Scanner:
    """One pass over a command line, a character at a time.

    Every character a quote or a backslash covers is written as its stand-in
    (:data:`_MARK`), so the tokeniser that runs next can tell ``;`` the
    operator from ``';'`` the argument.
    """

    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0
        self.out: list[str] = []
        self.substitutions: list[str] = []
        #: The quote the scan is inside: ``'``, ``"`` or none.
        self.quote: str | None = None
        #: Whether a ``#`` here would start a comment.
        self.word_start = True
        #: Parentheses open since a ``((``: arithmetic, where ``<<`` is a shift.
        self.arithmetic = 0
        #: Here-documents opened on this line, whose bodies start at the next newline.
        self.heredocs: list[_Heredoc] = []

    def run(self) -> None:
        text = self.text
        while self.i < len(text):
            if self.quote == "'":
                self._in_single_quotes()
            elif text[self.i] == "\\" and self.i + 1 < len(text):
                self._backslash()
            elif self._substitution() or self._parameter():
                self.word_start = False
            elif self.quote == '"':
                self._in_double_quotes()
            else:
                self._unquoted()
        if self.quote is not None:
            raise _UnreadableError("a quote is never closed")

    def _in_single_quotes(self) -> None:
        char = self.text[self.i]
        if char == "'":
            self.quote = None
            self.out.append(char)
        else:
            self.out.append(_quoted(char))
        self.i += 1

    def _in_double_quotes(self) -> None:
        char = self.text[self.i]
        if char == '"':
            self.quote = None
            self.out.append(char)
        else:
            # ``$`` stays as written: a variable is expanded inside double quotes.
            self.out.append(char if char == "$" else _quoted(char))
        self.i += 1

    def _backslash(self) -> None:
        """A backslash and the character after it."""
        following = self.text[self.i + 1]
        self.i += 2
        if following == "\n":
            return  # a line continuation, inside double quotes or outside
        if self.quote != '"':
            self.out.append("\\" + _quoted(following))
        elif following in "$`":
            self.out.append(_quoted(following))
        elif following in '"\\':
            self.out.append("\\" + following)
        else:
            # Inside double quotes a backslash before any other character stays.
            self.out.append("\\" + _quoted(following))
        self.word_start = False

    def _substitution(self) -> bool:
        """Lift a ``$(...)``, a backtick pair or a ``<(...)`` out, leaving a placeholder."""
        lifted = _substitution_at(self.text, self.i, unquoted=self.quote is None)
        if lifted is None:
            return False
        inner, self.i = lifted
        self.substitutions.append(inner)
        self.out.append(_PLACEHOLDER)
        return True

    def _parameter(self) -> bool:
        """Take a ``${...}`` as one piece of a word.

        What is inside follows the expansion's own rules, which this reader
        does not model: an operator or a space in it belongs to the expansion,
        so the piece is written as quoted text. Substitutions inside it still
        run and are lifted out.
        """
        if not self.text.startswith("${", self.i):
            return False
        end = _parameter_end(self.text, self.i)
        self.substitutions.extend(_scan_expansions(self.text[self.i + 2 : end - 1]))
        piece = "$" + "".join(_quoted(char) for char in self.text[self.i + 1 : end])
        self.out.append(piece if self.quote == '"' else f'"{piece}"')
        self.i = end
        return True

    def _unquoted(self) -> None:
        text, i = self.text, self.i
        char = text[i]
        if char in "'\"":
            self.quote = char
            self.out.append(char)
            self.i += 1
            self.word_start = False
            return
        if char == "#" and self.word_start:
            while self.i < len(text) and text[self.i] != "\n":
                self.i += 1
            return
        if char == "$" and text[i + 1 : i + 2] in ("'", '"', "["):
            # ANSI-C quoting, locale quoting and the old arithmetic form. Shells
            # disagree on where the first two end, so the rest of the line
            # cannot be split with confidence.
            raise _UnreadableError("a quoting form this reader does not model")
        if char == "\n":
            self._newline()
            return
        if char == "(" and (self.arithmetic or text.startswith("((", i)):
            self.arithmetic += 1
        elif char == ")" and self.arithmetic:
            self.arithmetic -= 1
        elif text.startswith("<<", i) and not text.startswith("<<<", i) and not self.arithmetic:
            if self._heredoc():
                return
        self.out.append(char)
        self.word_start = char in " \t" or char in _PUNCTUATION
        self.i += 1

    def _heredoc(self) -> bool:
        """Read the ``<<[-] WORD`` at the scan position; ``False`` when no word follows."""
        opened = _heredoc_header(self.text, self.i + 2)
        if opened is None:
            return False
        self.heredocs.append(opened)
        self.out.append(" << " + _literal(opened.delimiter) + " ")
        self.i = opened.end
        self.word_start = True
        return True

    def _newline(self) -> None:
        """End the command at a newline, and skip the bodies of the here-documents it opened."""
        self.i += 1
        # After ``|``, ``||`` and ``&&`` the command goes on to the next line.
        self.out.append(" " if self._ends_in_a_joining_operator() else " ; ")
        for opened in self.heredocs:
            body, self.i = _heredoc_body(self.text, self.i, opened.delimiter, opened.strip_tabs)
            if opened.expands:
                self.substitutions.extend(_scan_expansions(body))
        self.heredocs = []
        self.word_start = True

    def _ends_in_a_joining_operator(self) -> bool:
        tail = ""
        for piece in reversed(self.out):
            tail = piece + tail
            if len(tail.strip(" \t")) >= 2:
                break
        return tail.rstrip(" \t").endswith(("|", "&&"))


def _substitution_at(text: str, i: int, *, unquoted: bool) -> tuple[str, int] | None:
    """``(inner, end)`` for a substitution starting at ``i``, or ``None``.

    Raises :class:`_UnreadableError` when it never closes. ``$((`` is arithmetic
    and is left alone.
    """
    if text.startswith("$(", i) and not text.startswith("$((", i):
        end = _closing_paren(text, i + 2)
        return text[i + 2 : end - 1], end
    if unquoted and (text.startswith("<(", i) or text.startswith(">(", i)):
        end = _closing_paren(text, i + 2)
        return text[i + 2 : end - 1], end
    if text[i] == "`":
        j = i + 1
        while j < len(text):
            if text[j] == "\\":
                j += 2
                continue
            if text[j] == "`":
                # Inside backticks a backslash before ``$``, a backtick or a
                # backslash is removed before the text is run, which is how
                # one backtick substitution holds another.
                return _BACKTICK_ESCAPE.sub(r"\1", text[i + 1 : j]), j + 1
            j += 1
        raise _UnreadableError("a backtick is never closed")
    return None


def _closing_paren(text: str, start: int) -> int:
    """Index just past the ``)`` closing a group opened before ``start``."""
    depth = 1
    quote: str | None = None
    j = start
    while j < len(text):
        c = text[j]
        if quote == "'":
            if c == "'":
                quote = None
        elif c == "\\":
            j += 1
        elif quote == '"':
            if c == '"':
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise _UnreadableError("a parenthesis is never closed")


def _parameter_end(text: str, start: int) -> int:
    """Index just past the ``}`` closing the ``${`` at ``start``.

    A quote or a backslash inside the braces is read by rules that depend on
    the operator and on the shell, so an expansion that holds one is not
    modelled.
    """
    depth = 0
    j = start
    while j < len(text):
        if text.startswith("${", j):
            depth += 1
            j += 2
            continue
        char = text[j]
        if char in "'\"\\\n":
            break
        if char == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    raise _UnreadableError("a parameter expansion this reader does not model")


def _heredoc_header(text: str, i: int) -> _Heredoc | None:
    """The here-document opened by ``<<[-] WORD`` at ``i``; ``None`` when no word follows.

    The delimiter is the whole word with its quoting removed: ``E'O'F``,
    ``"EOF"`` and ``\\EOF`` all end at a line that says ``EOF``. Quoting any
    part of it stops the body from being expanded. A word the shell would
    expand (``$X``, a backtick) is not modelled, because shells disagree on
    where such a word ends.
    """
    strip_tabs = text.startswith("-", i)
    if strip_tabs:
        i += 1
    while i < len(text) and text[i] in " \t":
        i += 1
    delimiter: list[str] = []
    quoted = False
    j = i
    while j < len(text):
        char = text[j]
        if char in " \t\n" or char in _PUNCTUATION:
            break
        if char in "$`":
            raise _UnreadableError("a here-document delimiter that holds an expansion")
        if char == "\\":
            if j + 1 >= len(text):
                raise _UnreadableError("a here-document delimiter that ends in a backslash")
            delimiter.append(text[j + 1])
            j += 2
        elif char == "'":
            close = text.find("'", j + 1)
            if close < 0:
                raise _UnreadableError("a quote in a here-document delimiter is never closed")
            delimiter.append(text[j + 1 : close])
            j = close + 1
        elif char == '"':
            inner, j = _double_quoted(text, j + 1)
            delimiter.append(inner)
        else:
            delimiter.append(char)
            j += 1
            continue
        quoted = True
    if j == i:
        return None
    word = "".join(delimiter)
    if "\n" in word:
        raise _UnreadableError("a here-document delimiter that spans lines")
    return _Heredoc(delimiter=word, strip_tabs=strip_tabs, expands=not quoted, end=j)


def _double_quoted(text: str, start: int) -> tuple[str, int]:
    """The text of a double-quoted string opened before ``start``, and the index after it."""
    out: list[str] = []
    j = start
    while j < len(text):
        char = text[j]
        if char == '"':
            return "".join(out), j + 1
        if char == "\\" and text[j + 1 : j + 2] in ('"', "\\", "$", "`"):
            out.append(text[j + 1])
            j += 2
            continue
        out.append(char)
        j += 1
    raise _UnreadableError("a quote in a here-document delimiter is never closed")


def _heredoc_body(text: str, i: int, delimiter: str, strip_tabs: bool) -> tuple[str, int]:
    """The body of a heredoc starting at ``i``, and the index after its end line."""
    lines: list[str] = []
    while i < len(text):
        end = text.find("\n", i)
        line = text[i:] if end < 0 else text[i:end]
        i = len(text) if end < 0 else end + 1
        if (line.lstrip("\t") if strip_tabs else line) == delimiter:
            break
        lines.append(line)
    return "\n".join(lines), i


def _scan_expansions(body: str) -> list[str]:
    """Substitutions in an expanding heredoc body, which runs them like ``"..."``."""
    found: list[str] = []
    i = 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
            continue
        lifted = _substitution_at(body, i, unquoted=False)
        if lifted is None:
            i += 1
            continue
        inner, i = lifted
        found.append(inner)
    return found


# -------------------------------------------------------------- the tokens --


@dataclass(frozen=True)
class _Token:
    """One token of a scanned line.

    Attributes:
        text: The token as the shell hands it on, quotes removed.
        operator: Whether it is a control or redirection operator. ``;`` is
            one; ``';'`` and ``\\;`` are words that say ``;``.
        expands: Whether the shell rewrites the word before a program gets it.
    """

    text: str
    operator: bool
    expands: bool = False


def _tokenise(outer: str) -> list[_Token] | None:
    lexer = shlex.shlex(outer, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        raw = list(lexer)
    except ValueError:
        return None
    return [
        _Token(
            text=token.translate(_RESTORE), operator=_is_operator(token), expands=_expands(token)
        )
        for token in raw
    ]


def _is_operator(token: str) -> bool:
    """Whether a raw token is made of operator characters the scan left unquoted."""
    return bool(token) and all(ch in _PUNCTUATION for ch in token)


def _expands(token: str) -> bool:
    """Whether the shell rewrites a raw word before a program gets it.

    The scan wrote every quoted or escaped ``$``, ``*``, ``?``, ``[``, brace
    and comma as its stand-in, so the ones still in the token are the shell's
    to act on: an expansion, a file-name pattern, a brace group. A ``$``
    inside double quotes is among them, because a variable is expanded there.
    """
    if _PLACEHOLDER in token or any(char in token for char in "$*?["):
        return True
    return _BRACE_GROUP.search(token) is not None


def _segments(
    tokens: list[_Token],
) -> list[tuple[list[str], list[tuple[str, str]], str, list[str]]]:
    """``(words, redirects, connector, expanded words)`` per simple command, in order."""
    out: list[tuple[list[str], list[tuple[str, str]], str, list[str]]] = []
    words: list[str] = []
    expanded: list[str] = []
    redirects: list[tuple[str, str]] = []
    connector = ""
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not token.operator:
            words.append(token.text)
            if token.expands:
                expanded.append(token.text)
            i += 1
            continue
        if "<" in token.text or ">" in token.text:
            if words and words[-1].isdigit():
                words.pop()  # the descriptor in `2>`, not an argument
            target = tokens[i + 1].text if i + 1 < len(tokens) else ""
            redirects.append((token.text.strip("()"), target))
            i += 2
            continue
        if words or redirects:
            out.append((words, redirects, connector, expanded))
        words, redirects, expanded = [], [], []
        # `(`/`)` group commands; what joins the next one is the last
        # real operator in the run.
        stripped = token.text.strip("()")
        connector = stripped or (connector if token.text.startswith(")") else ";")
        i += 1
    if words or redirects:
        out.append((words, redirects, connector, expanded))
    return out


# ------------------------------------------------------------ the commands --


def _skip_options(words: list[str], i: int, takes_value: frozenset[str]) -> int:
    """Index of the first word after a wrapper's options, starting at ``i``."""
    while i < len(words):
        word = words[i]
        if word == "--":
            return i + 1
        if not word.startswith("-") or word == "-":
            return i
        i += 2 if word in takes_value else 1
    return i


def _after_keywords(words: list[str], i: int) -> int:
    """Index of the first word at or after ``i`` that could name a program.

    Assignments and the shell's own keywords are stepped over: ``then touch
    x`` runs ``touch``, and ``A=1 touch x`` does too.
    """
    while i < len(words):
        word = words[i]
        if _ASSIGNMENT.match(word) or word in _KEYWORDS:
            i += 1
        elif word in ("for", "select"):
            # ``for NAME in WORDS`` names no program. One follows a ``do``.
            i = words.index("do", i) if "do" in words[i:] else len(words)
        elif word == "case":
            # ``case WORD in PATTERN``: the commands come after the ``)``.
            i = len(words)
        elif word == "function":
            i += 2  # ``function NAME``
        elif word == "coproc":
            i += 2 if words[i + 2 : i + 3] == ["{"] else 1  # ``coproc NAME {``
        else:
            break
    return i


def _unwrap(
    words: list[str],
) -> tuple[list[str], list[str], list[tuple[str, list[str]]], list[tuple[str, str]]]:
    """``(argv, wrappers, nested argvs, nested lines)`` for one command's words."""
    wrappers: list[str] = []
    nested_argvs: list[tuple[str, list[str]]] = []
    nested_lines: list[tuple[str, str]] = []
    i = 0
    while True:
        i = _after_keywords(words, i)
        if i >= len(words):
            break
        base = _basename(words[i])
        if base not in _WRAPPERS and base not in _LOOSE_WRAPPERS and base != "xargs":
            break
        wrappers.append(base)
        if base == "env":
            first = i + 1
            i = _skip_options(words, first, _OPTION_VALUES["env"])
            nested_lines.extend((line, "wrapper") for line in _split_strings(words[first:i]))
            while i < len(words) and _ASSIGNMENT.match(words[i]):
                i += 1
            continue
        if base in ("timeout", "gtimeout"):
            i = _skip_options(words, i + 1, _OPTION_VALUES[base]) + 1  # the duration
            continue
        if base in _LOOSE_WRAPPERS:
            argvs, lines = _handed_on(words[i + 1 :])
            nested_argvs.extend(("wrapper", argv) for argv in argvs)
            nested_lines.extend((line, "wrapper") for line in lines)
            return [], wrappers, nested_argvs, nested_lines
        if base == "xargs":
            start = _skip_options(words, i + 1, _OPTION_VALUES["xargs"])
            if start < len(words):
                nested_argvs.append(("xargs", words[start:]))
            return [], wrappers, nested_argvs, nested_lines
        i = _skip_options(words, i + 1, _OPTION_VALUES.get(base, frozenset()))
    argv = words[i:]
    if not argv:
        return argv, wrappers, nested_argvs, nested_lines
    name = _basename(argv[0])
    if name == "find":
        nested_argvs.extend(("exec", run) for run in _find_runs(argv))
    elif name in SHELLS:
        script = _shell_script(argv)
        if script is not None:
            nested_lines.append((script, "shell -c"))
    elif name == "eval" and len(argv) > 1:
        nested_lines.append((" ".join(argv[1:]), "eval"))
    return argv, wrappers, nested_argvs, nested_lines


def _split_strings(options: list[str]) -> list[str]:
    """The command lines ``env`` is handed in an option: ``-S``, ``--split-string``."""
    lines: list[str] = []
    for at, option in enumerate(options):
        if option in ("-S", "--split-string"):
            lines.extend(options[at + 1 : at + 2])
        elif option.startswith("--split-string="):
            lines.append(option.partition("=")[2])
        elif option.startswith("-S"):
            lines.append(option[2:])
    return lines


def _handed_on(arguments: list[str]) -> tuple[list[list[str]], list[str]]:
    """What a loosely read wrapper may run: ``(argvs, command lines)``.

    Every argument that is not an option or an assignment may be where the
    wrapped command starts, so each is returned with the words after it.
    The value of a ``--name=value`` option is tried the same way. An
    argument that holds blanks or shell syntax is returned as a command
    line too, the way ``su -c`` and ``watch`` are given one.

    Raises :class:`_UnreadableError` when more than :data:`_MAX_CANDIDATES`
    arguments could start the command: the reader says so, it does not stop
    looking and call the rest arguments.
    """
    argvs: list[list[str]] = []
    lines: list[str] = []
    for at, argument in enumerate(arguments):
        rest = arguments[at + 1 :]
        start = argument
        if argument.startswith("-"):
            start = _option_value(argument)
        elif _ASSIGNMENT.match(argument):
            start = ""
        if not start:
            continue
        if _COMMAND_LINE.search(start):
            lines.append(start)
        if len(argvs) == _MAX_CANDIDATES:
            raise _UnreadableError("more arguments than are tried as a command")
        argvs.append([start, *rest])
    return argvs, lines


def _option_value(option: str) -> str:
    """The value written into an option word: ``--name=value``, or ``-c'a b'``.

    Empty for an option that carries none. A short option is taken to carry
    one only when the rest of the word holds a blank, which a cluster of
    flags never does.
    """
    if option.startswith("--"):
        return option.partition("=")[2]
    attached = option[2:]
    return attached if any(ch.isspace() for ch in attached) else ""


def _find_runs(argv: list[str]) -> list[list[str]]:
    """The commands ``find`` is told to run: the words after each ``-exec``.

    Each runs up to the ``;`` or ``+`` that ends it. That terminator is a word
    of ``find``'s own, written ``\\;`` or ``';'``; a bare ``;`` ended the
    ``find`` command before it got here.
    """
    runs: list[list[str]] = []
    j = 1
    while j < len(argv):
        if argv[j] in _FIND_EXEC:
            end = j + 1
            while end < len(argv) and argv[end] not in (";", "+"):
                end += 1
            if end > j + 1:
                runs.append(argv[j + 1 : end])
            j = end
        j += 1
    return runs


def _basename(word: str) -> str:
    """``/usr/bin/rm`` → ``rm``: a program is the same program by any path."""
    return word.rsplit("/", 1)[-1]


def _shell_script(argv: list[str]) -> str | None:
    """The script a shell is handed with ``-c`` (``-c``, ``-lc``, ``-ec``…)."""
    for j, word in enumerate(argv[1:], start=1):
        if word.startswith("-") and not word.startswith("--") and "c" in word[1:]:
            return argv[j + 1] if j + 1 < len(argv) else ""
        if not word.startswith("-"):
            return None
    return None
