# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Shell lines: how a command line is read, which rule covers it, and what the gate makes of
one.
"""

from __future__ import annotations

import shlex
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from locus.control import (
    PermissionMatch,
    PermissionRule,
    parse_command,
)
from locus.harness import KIND_EXEC, KIND_READ, classify_command
from locus.harness import labels as sdk_labels

from locus_code.engine import render, sandbox, shellguard, shells
from locus_code.engine.permissions import signins
from locus_code.engine.permissions.base import (
    _NAMES_TARGETS,
    _RUNS_ELSEWHERE,
    _RUNS_ITS_ARGUMENT,
    _RUNS_WHAT_FOLLOWS,
    _SUBCOMMAND_PROGRAMS,
    FILE_TOOLS,
    HIDES_TEXT,
    LINE_TOOLS,
    NAMES_SIGN_INS,
    RUNS_OUTSIDE,
    Decision,
    Pending,
    _rule_text,
    runs_anything,
)
from locus_code.engine.permissions.rulesets import _strictest, _Views
from locus_code.engine.shellguard import powershell as powershell_guard
from locus_code.engine.shellguard.reading import shows_only_dull
from locus_code.engine.shellguard.readonly import reaches_another_machine

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


@dataclass(frozen=True)
class _Reading:
    """What the gate knows about one command line before deciding on it."""

    line: shellguard.Line
    #: Plain, and the SDK's parser found the same words on it.
    vouched: bool = False
    #: Vouched for, and every program on it only reads.
    reads: bool = False
    #: Why a command found on the line is never run, vouched for or not.
    never: tuple[str, ...] = ()
    #: The language the line was read as: that of the shell that runs it.
    language: str = shells.BASH


def line_of(call: Pending) -> str | None:
    """The command line ``call`` carries, or ``None`` when its tool carries none."""
    argument = LINE_TOOLS.get(call.tool)
    return None if argument is None else str(call.arguments.get(argument, ""))


def _read(command: str, language: str = shells.BASH) -> _Reading:
    """Read ``command`` in the language of the shell that runs it.

    A POSIX line is read both ways, here and by the SDK. A line over the
    limit is not parsed at all.
    """
    if len(command) > shellguard.MAX_LINE:
        return _Reading(shellguard.inspect(command), language=language)
    if language == shells.POWERSHELL:
        return _read_powershell(command)
    return _read_cached(command)


@lru_cache(maxsize=128)
def _read_powershell(command: str) -> _Reading:
    """Read a line that PowerShell runs. The SDK's parser reads POSIX, so it is not asked.

    The never-run list is PowerShell's own for the commands only it has, and
    the SDK's for each program of the system found on the line.
    """
    line = powershell_guard.inspect(command)
    never = powershell_guard.never(line)
    for candidate in powershell_guard.native_candidates(line):
        judged = classify_command(candidate)
        if judged.never:
            never.extend(judged.reasons)
    return _Reading(
        line=line,
        vouched=line.plain,
        reads=powershell_guard.reads_only(line),
        never=tuple(dict.fromkeys(never)),
        language=shells.POWERSHELL,
    )


def _sdk_reads(simple: Any) -> bool:
    """Whether the SDK calls one command of a line a read, used as it is here.

    The SDK judges whole lines; these are the pieces it judges them with. If
    a release moves them, nothing is called a read on their account: the
    line is asked for.
    """
    patterns = getattr(sdk_labels, "AUTO_OK", None)
    writes = getattr(sdk_labels, "_writes_after_all", None)
    if not patterns or writes is None:
        return False
    if getattr(simple, "nested", None) or getattr(simple, "wrappers", None) or not simple.argv:
        return False
    if not any(pattern.search(simple.text) for pattern in patterns):
        return False
    return not writes(simple)


def _only_reads(line: shellguard.Line, parsed: Any) -> bool:
    """Whether every command on a vouched line only reads.

    A command the engine knows to be harmless (``echo``, ``cd``, a version
    question) counts on the engine's word. A program on the read-only list
    counts when the engine and the SDK both find it used to read.
    """
    theirs = [c for c in parsed.commands if not getattr(c, "origin", "")]
    if not line.programs or len(theirs) != len(line.programs):
        return False
    # What a line is fed, with ``<`` or ``<<<``, is held to the rules of an
    # argument: a command may print what it reads.
    if not shows_only_dull(line.inputs) or reaches_another_machine(line.inputs):
        return False
    for simple, (name, arguments) in zip(theirs, line.programs, strict=True):
        if shellguard.harmless(name, arguments):
            continue
        if not (shellguard.reads(name, arguments) and _sdk_reads(simple)):
            return False
    return True


@lru_cache(maxsize=128)
def _read_cached(command: str) -> _Reading:
    line = shellguard.inspect(command)
    parsed = parse_command(command)
    vouched = line.plain and shellguard.agrees(line, parsed)
    never: list[str] = []
    # The SDK judges the floor by the programs its parser found. The commands
    # this reading found are judged as well, on every line: behind a wrapper
    # only this reading knows, the two agree on the words and still the SDK
    # judged the wrapper, not the command it runs. On Windows the SDK does not
    # know ``RM.EXE`` for ``rm``, and the candidates carry the bare name.
    for candidate in line.candidates:
        judged = classify_command(candidate)
        if judged.never:
            never.extend(judged.reasons)
    return _Reading(
        line=line,
        vouched=vouched,
        reads=vouched and _only_reads(line, parsed),
        never=tuple(dict.fromkeys(never)),
    )


@lru_cache(maxsize=128)
def _sdk_floor(command: str) -> tuple[str, ...]:
    """Why the SDK's classifier holds ``command`` to the never-run list; empty when it does not."""
    judged = classify_command(command)
    if not judged.never:
        return ()
    return tuple(judged.reasons) or ("it is on the never-run list",)


def _exact_rule(command: str) -> tuple[str, str] | None:
    """A rule for exactly this line, when a rule can say exactly that.

    A line with a ``*`` in it cannot be spelled out as a rule: the ``*`` would
    be read as a wildcard and the rule would cover other lines too.
    """
    whole = command.strip()
    if not whole or "*" in whole:
        return None
    rule = f"Bash({whole})"
    try:
        parsed = PermissionRule.parse(rule)
    except ValueError:
        return None
    if parsed.specifier != whole:
        return None
    return rule, "this exact command"


def _subcommand_prefix(program: str, arguments: Sequence[str]) -> str | None:
    """The first words of a line that stand for a kind of command, for a program with
    subcommands. ``None`` when only the exact line can be a rule.

    ``git status`` is the program and its subcommand. A subcommand that runs
    what follows it (``uv run``, ``npm exec``, ``bun x``) is named with the
    word after it, which says what runs: ``uv run pytest``. No prefix stands
    for the line when that word is missing or is an option, when it is a
    program that runs whatever it is handed (``uv run python``), or when it
    is the place a command runs in and not the command (``docker exec``).
    """
    if not arguments or arguments[0].startswith("-") or "*" in arguments[0]:
        return None
    name = program.lower()
    subcommand = arguments[0]
    prefix = f"{program} {subcommand}"
    if name in _RUNS_ITS_ARGUMENT:
        return None if runs_anything(subcommand.lower()) else prefix
    if subcommand not in _RUNS_WHAT_FOLLOWS or name in _NAMES_TARGETS:
        return prefix
    if name in _RUNS_ELSEWHERE or len(arguments) < 2:
        return None
    named = arguments[1]
    if named.startswith("-") or "*" in named or runs_anything(named.lower()):
        return None
    return f"{prefix} {named}"


def _powershell_rule(reading: _Reading, exact: tuple[str, str] | None) -> tuple[str, str] | None:
    """The "don't ask again" rule for a line that PowerShell runs."""
    line = reading.line
    written = list(powershell_guard.written(line))
    if not reading.vouched or len(line.commands) != 1 or len(written) != 1:
        return exact
    program, arguments = written[0]
    if any(mark in program for mark in "/\\=*:") or runs_anything(program.lower()):
        return exact
    if program.lower() in _SUBCOMMAND_PROGRAMS:
        prefix = _subcommand_prefix(program, arguments)
        if prefix is None:
            return exact
        return f"Bash({prefix}:*)", f"{prefix} commands"
    return f"Bash({program}:*)", f"{program} commands"


def always_rule_for_command(command: str, language: str = shells.BASH) -> tuple[str, str] | None:
    """The allow rule "don't ask again" adds for ``command``, and how to say it.

    A single plain command gets a prefix rule: its program, plus the
    subcommand for programs that have them. A compound line, a line that is
    not plain (a substitution, a redirection, a variable set in front of the
    command, a program given by path), or a program that runs arbitrary input
    gets a rule for the exact line only. ``None`` when no rule can stand for
    the line: it is too long to read, or holds a ``*``.
    """
    reading = _read(command, language)
    if reading.line.too_long:
        return None
    exact = _exact_rule(command)
    if language == shells.POWERSHELL:
        return _powershell_rule(reading, exact)
    parsed = parse_command(command)
    if not reading.vouched or parsed.has_substitution or len(parsed.commands) != 1:
        return exact
    simple = parsed.commands[0]
    argv = list(simple.argv)
    if not argv or simple.redirects or simple.wrappers or list(simple.words) != argv:
        return exact
    program = argv[0]
    if "/" in program or runs_anything(program) or "=" in program or "*" in program:
        return exact
    if program in _SUBCOMMAND_PROGRAMS:
        prefix = _subcommand_prefix(program, argv[1:])
        if prefix is None:
            return exact
        return f"Bash({prefix}:*)", f"{prefix} commands"
    return f"Bash({program}:*)", f"{program} commands"


def _weighed(self: PermissionGate, call: Pending) -> Pending:
    """``call``, with a command line's kind and floor as this gate reads them.

    The SDK's label is kept unless the second reading disagrees: a line it
    calls a read is a command unless :mod:`shellguard` vouches for it, and
    a never-run command found only by the second reading is on the floor.
    """
    if call.tool == "write_stdin":
        return self._weighed_input(call)
    if call.tool in FILE_TOOLS:
        return self._weighed_change(call)
    if call.tool != "bash":
        return call
    reading = _read(str(call.arguments.get("command", "")), self.language)
    kind, tags, reasons = call.kind, call.tags, call.reasons
    if kind == KIND_READ and not reading.reads:
        kind = KIND_EXEC
    elif kind == KIND_EXEC and reading.reads and not any(tag.startswith("exec:") for tag in tags):
        # The SDK calls a line a command as soon as one program on it is
        # not on its read-only list, `echo` and `cd` included. Every
        # command on this one is accounted for and only reads, and the
        # SDK found nothing to tag (no network, nothing deleted, not in
        # the background).
        kind = KIND_READ
    if reading.never and "exec:never" not in tags:
        tags = tags | {"exec:never"}
        reasons = tuple(dict.fromkeys((*reasons, *reading.never)))
    if self._leaves_sandbox(call) and RUNS_OUTSIDE not in tags:
        tags = tags | {RUNS_OUTSIDE}
    if NAMES_SIGN_INS not in tags and self._names_sign_ins(call, reading):
        tags = tags | {NAMES_SIGN_INS}
    if HIDES_TEXT not in tags and render.hidden_characters(line_of(call) or ""):
        tags = tags | {HIDES_TEXT}
    if NAMES_SIGN_INS in tags and kind == KIND_READ:
        # A read that shows nothing private runs unasked. This is not one.
        kind = KIND_EXEC
    if kind == call.kind and tags == call.tags:
        return call
    return replace(call, kind=kind, tags=tags, reasons=reasons)


def _weighed_input(self: PermissionGate, call: Pending) -> Pending:
    """A ``write_stdin`` call, with the floor its text has when read as a command line.

    The SDK labels the call a command and reads nothing of what is written.
    The text is read here both ways, as a line given to ``bash`` is: by the
    SDK's classifier and by :mod:`shellguard`. A never-run command found by
    either puts the call on the floor. Its kind stays a command's whatever
    the line holds: a line that only reads in a shell may do anything at
    another program's prompt. A text over the limit is not parsed, like a
    command line of that length.
    """
    text = line_of(call) or ""
    reading = _read(text, self.language)
    tags, reasons = call.tags, call.reasons
    never = () if reading.line.too_long else (*_sdk_floor(text), *reading.never)
    if never and "exec:never" not in tags:
        tags = tags | {"exec:never"}
        reasons = tuple(dict.fromkeys((*reasons, *never)))
    if RUNS_OUTSIDE not in tags and str(call.arguments.get("handle") or "") in self._outside:
        # The command it is typed into was let out of the sandbox, so the
        # line runs outside it as well.
        tags = tags | {RUNS_OUTSIDE}
    if NAMES_SIGN_INS not in tags and self._names_sign_ins(call, reading):
        tags = tags | {NAMES_SIGN_INS}
    if HIDES_TEXT not in tags and render.hidden_characters(text):
        tags = tags | {HIDES_TEXT}
    if tags == call.tags:
        return call
    return replace(call, tags=tags, reasons=reasons)


#: How long what a line was found to name is kept. One call is weighed several
#: times within a moment, and following a pattern lists a folder each time.
_NAMED_FOR_SECONDS = 2.0
_named: dict[tuple[str, str, str, tuple[str, str]], tuple[float, bool]] = {}


def _names_sign_ins(self: PermissionGate, call: Pending, reading: _Reading) -> bool:
    """Whether ``call`` is a command that names the stored sign-ins and could read them.

    Inside the sandbox it cannot: both places are closed to a command there,
    so nothing is asked. That holds for a line given to ``bash`` only. Text
    typed into a background command runs wherever that command was started,
    and nothing here says that was inside the sandbox.
    """
    command = reading.line.source
    box = self.box
    if (
        call.tool == "bash"
        and box is not None
        and box.confines(command)
        and not sandbox.asks_outside(call.arguments)
    ):
        return False
    key = (command, reading.language, str(self.cwd), signins.written())
    now = time.monotonic()
    kept = _named.get(key)
    if kept is not None and now - kept[0] < _NAMED_FOR_SECONDS:
        return kept[1]
    found = signins.reaches(reading.line, reading.language, self.cwd)
    if len(_named) > 256:
        _named.clear()
    _named[key] = (now, found)
    return found


def _leaves_sandbox(self: PermissionGate, call: Pending) -> bool:
    """Whether ``call`` is a command asking out of a sandbox that is on."""
    box = self.box
    return (
        box is not None and box.on and call.tool == "bash" and sandbox.asks_outside(call.arguments)
    )


def _bash_limit(self: PermissionGate, reading: _Reading) -> Any:
    """The deny or ask rule that covers any command found on the line."""
    views = self._views
    if not views.limits_bash:
        return None
    line = reading.line
    if line.too_long:
        # Not parsed: only a rule for every command can be told to apply.
        return views.limits.match("bash")
    texts = dict.fromkeys((line.source, *line.candidates))
    return _strictest(views.limits.match("bash", command=text) for text in texts)


def _bash_allow(self: PermissionGate, views: _Views, reading: _Reading) -> Any:
    """The allow rule in ``views`` that covers the whole line, or ``None``.

    A rule that spells out the line covers it whatever is on it. ``Bash``
    alone covers every line. A pattern covers a line only when the line
    is vouched for: every command on it is known.
    """
    line = reading.line
    if line.too_long:
        return None
    rule = views.exact.get(line.source.strip())
    if rule is not None:
        return PermissionMatch(outcome="allow", rule=rule)
    bare = views.grants.match("bash")
    if bare is not None:
        return bare
    if not reading.vouched:
        return None
    if reading.language != shells.POWERSHELL:
        return views.grants.match("bash", command=line.source)
    # The SDK matches a line by its own POSIX reading of it. Each command is
    # handed over on its own, quoted so that it reads the words found here.
    first: Any = None
    for program, arguments in powershell_guard.written(line):
        match = views.grants.match("bash", command=shlex.join([program, *arguments]))
        if match is None:
            return None
        first = first or match
    return first


#: What a line may hold that its scan reads through: the programs inside are
#: found and the rules weighed against them. A program named by an expansion,
#: ``eval`` and text the scan could not parse are not on it.
_SEEN_THROUGH = frozenset(
    {
        "a here-document",
        "a command substitution",
        "a process substitution",
        "a subshell or command group",
        "an arithmetic expansion",
    }
)


def _bash_rest(self: PermissionGate, call: Pending, reading: _Reading) -> Decision:
    """A command line no deny rule, ask rule, plan mode or hook has settled.

    The line is a call to ``bash``, or the text of a ``write_stdin`` call. The
    second differs in two ways. An allow rule for the tool itself lets it
    run, as it did before the text was read. And the sandbox answers for
    nothing: the line runs wherever the background command was started.
    """
    line = reading.line
    if line.too_long:
        # Nothing has read the line: not the never-run list, not a deny rule
        # for one command. No mode answers for the person, the one that
        # takes the questions away included.
        return Decision(
            "ask",
            f"the command is longer than {shellguard.MAX_LINE:,} characters, too long to check",
            by="guard",
        )
    whole = line.source.strip()
    sources = (
        (self._views, "a permission rule allows it", "rule"),
        (self._session, "allowed earlier in this session", "session"),
    )
    for views, reason, by in sources:
        rule = views.exact.get(whole)
        if rule is not None:
            return Decision("allow", reason, str(rule), by=by)
    if not line.accountable and self._views.limits_bash:
        if (
            self.mode == "auto"
            and self.reviewer is not None
            and not line.too_long
            and set(line.opaque) <= _SEEN_THROUGH
        ):
            # Every program on the line was found, inside the substitutions
            # and groups too, and no deny or ask rule named one of them
            # (``_bash_limit``). What is left unread is text the programs
            # are fed, which automatic mode's second look reads whole.
            return self._mode_default(call)
        return Decision(
            "ask",
            f"the command has {line.why}, so the permission rules cannot be checked "
            "against everything it runs",
            by="guard",
        )
    for views, reason, by in sources:
        match = self._bash_allow(views, reading)
        if match is None and call.tool != "bash":
            own = self._match(views, call)
            match = own if own is not None and own.outcome == "allow" else None
        if match is not None:
            return Decision("allow", reason, _rule_text(match), by=by)
    box = self.box
    if (
        call.tool == "bash"
        and call.kind != KIND_READ
        and box is not None
        and box.policy.auto_allow
        and box.confines(line.source)
    ):
        # It cannot write outside the project or read the credentials,
        # and reaches only the network the settings open: the sandbox is
        # the check. The never-run list, the deny and ask rules, plan mode
        # and the hooks have been heard above.
        return Decision("allow", "it runs inside the sandbox", by="sandbox")
    return self._mode_default(call)
