# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate every tool call passes: mode, rules, and the person.

One :class:`PermissionGate` per session. It wraps each tool once, when the
toolset is built, so there is no path from the model to a tool body that does
not go through :meth:`PermissionGate._call`.

A call is decided in this order, first match wins:

1. **The floor.** A command the SDK classifies as never-run (a recursive
   delete of the root, a download piped into a shell) is refused in every
   mode, whatever the rules say.
2. **A deny rule** refuses.
3. **The agent's own bookkeeping** runs: its task list, reading or stopping a
   command it started.
4. **A target the file tools cannot handle** is refused: a named pipe, a
   socket or a device, which could block for ever, and a change to a file
   that is not UTF-8 text, which the tool would damage.
5. **Plan mode** refuses anything that changes a file or runs a command.
6. **An ask rule** asks, in every mode.
7. **An allow rule**, from the settings files or added during the session
   with "don't ask again", runs the call.
8. **The mode's default** for the kind of action: reads run; file changes ask
   unless the mode accepts edits; commands and fetches ask unless the mode is
   ``auto``.

Asking means a :class:`~locus_code.engine.views.PermissionRequest` to the
host, with the diff or the command. Every decision, with who made it, is
recorded on the session's hash-chained audit trail through
:func:`locus.control.admit`.

Shell command lines
-------------------

A line runs without a question only when every command on it is accounted
for. :mod:`locus_code.engine.shellguard` reads the line a second time,
independently of the SDK's parser, and the gate holds to this:

- **Read-only.** A line counts as a read only if the second reading finds
  it *plain* (words, quotes, variables as arguments, ``;`` ``&&`` ``||``
  ``|``, harmless redirections: nothing else), both readings found the same
  words, the SDK tagged nothing on it (no network, nothing deleted, not in
  the background), and every command on it is one of two kinds. Either a
  program on the read-only list by its exact name, which the engine and the
  SDK both find used to read (not ``sort -o``, ``sed -i``, ``file -C``,
  ``git -c …``). Or a command :func:`shellguard.harmless` knows changes
  nothing and starts nothing: ``echo`` and ``printf`` (unless they print a
  variable that may hold a secret), ``cd``, ``test``, a filter such as
  ``tr``, a checksum, ``git tag --list``, a tool asked for its
  ``--version``. Anything else is a command: default mode asks, plan mode
  refuses.
- **Allow rules.** A pattern rule (``Bash(npm test:*)``, ``Bash(npm run *)``)
  approves plain lines only, on which every command matches. A line that is
  not plain (a here-document, a substitution, ANSI-C quoting, a keyword or a
  group, ``&``, a redirection that writes, ``NAME=value`` in front of a
  command, a program given by path) is approved only by ``Bash`` with no
  pattern, or by a rule that spells out the whole line, which is what "don't
  ask again" saves for such a line.
- **Deny and ask rules** are tested against the line as the SDK reads it and
  against every command the second reading finds, each reduced to its bare
  program name: after ``then`` and ``do``, inside substitutions, after a
  here-document, behind ``env`` and ``nice``, as ``/usr/bin/touch``. The
  strictest answer holds.
- **What cannot be read is not waved through.** If the line holds something
  outside the plain grammar, so that a command could be hidden on it, and
  any deny or ask rule for ``Bash`` exists, the line asks (plan mode
  refuses) unless a rule spells out that exact line. This holds in ``auto``
  mode too.
- **Length.** A line longer than :data:`shellguard.MAX_LINE` characters is
  not parsed at all. It asks in every mode, plan mode refuses it, only a
  hook's answer or the person's can run it, and "don't ask again" is not
  offered.

Paths
-----

A path rule is tested against the path as given, against the file it really
is once symbolic links are followed, and, on a volume that ignores case,
against both with case set aside. A deny wins over an ask, and an allow holds
only if it holds for every one of those names. A ``Read`` rule that denies or
asks about a file also covers changing it, because a change is shown as a
diff of its text, and ``grep`` leaves out the lines of files such a rule
covers.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import inspect
import json
import os
import re
import stat
import sys
import threading
import unicodedata
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from locus.control import (
    VERDICT_POLICY,
    AdmissionError,
    AuditTrail,
    PermissionMatch,
    PermissionRule,
    PermissionRules,
    admit,
    parse_command,
    resolve_action,
    verdict_action,
)
from locus.harness import KIND_EXEC, KIND_NETWORK, KIND_READ, KIND_WRITE, classify_command
from locus.harness import labels as sdk_labels
from locus.tools.context import current_tool_context

from locus_code.engine import autocheck, connections, filelock, render, sandbox, shellguard
from locus_code.engine import settings as settings_mod
from locus_code.engine.views import (
    BYPASS,
    Diff,
    Host,
    PermissionOption,
    PermissionReply,
    PermissionRequest,
    ToolView,
)

if TYPE_CHECKING:
    from locus.harness import Harness
    from locus.tools.decorator import Tool

Outcome = Literal["allow", "ask", "deny"]

#: The id of the tool call running in this task or thread. The harness reports
#: file changes from a worker thread; this is how a change finds its call.
CURRENT_CALL: ContextVar[str | None] = ContextVar("locus_code_current_call", default=None)

#: True in the code of a subagent working in the background. Stopping the turn
#: the person is watching (Esc, or declining a call without a reason) does not
#: stop it: it is stopped by name, or with the session.
IN_BACKGROUND: ContextVar[bool] = ContextVar("locus_code_in_background", default=False)

FILE_TOOLS = frozenset({"edit", "multi_edit", "write", "apply_patch", "notebook_edit"})
#: Tools whose path is matched by ``Read(...)`` rules.
READ_TOOLS = frozenset({"read", "ls", "glob", "grep"})
#: Tools that act only on what the agent itself keeps or started: its task
#: list, the output of its own commands, stopping one of them. They never ask.
OWN_TOOLS = frozenset({"todo_write", "todo_read", "bash_output", "kill_shell", "fetch_tool_result"})

#: Commands with subcommands: "don't ask again" covers the subcommand
#: (``git status``), not the whole program.
_SUBCOMMAND_PROGRAMS = frozenset(
    {
        "git", "npm", "pnpm", "yarn", "bun", "npx", "cargo", "go", "docker", "kubectl", "uv",
        "pip", "pip3", "poetry", "make", "gradle", "mvn", "dotnet", "gh", "brew", "apt",
        "terraform", "helm", "oci", "rustup", "conda", "deno", "nx", "turbo", "just",
    }
)  # fmt: skip

#: Programs that run whatever they are handed. "Don't ask again" for one of
#: these covers the exact command line only, never the program.
_NO_PREFIX_PROGRAMS = frozenset(
    {
        "rm", "sudo", "su", "sh", "bash", "zsh", "fish", "python", "python3", "node", "ruby",
        "perl", "php", "curl", "wget", "ssh", "scp", "rsync", "eval", "exec", "xargs", "env",
        "dd", "chmod", "chown", "mv", "cp", "kill", "pkill", "killall", "nc", "ncat", "osascript",
        "powershell", "pwsh", "find", "awk", "sed", "tee", "source", ".",
    }
)  # fmt: skip

#: The tag of a call that acts where the person is signed in (their browser).
ACTS_AS_THE_PERSON = "browser:as-the-person"
#: A call that throws away work kept nowhere else. No mode answers for the
#: person: they are asked, unless a rule of theirs already answers.
DISCARDS_WORK = "discards-work"
#: A program the model wrote, run outside any sandbox: it can do whatever a
#: command can, and no rule for commands has read it. The person is asked.
UNCONFINED_PROGRAM = "unconfined-program"
#: Tags whose question is put every time: no "don't ask again" is offered.
#: A command that asks to run outside the sandbox the session has on. The
#: sandbox is the person's own protection: only they let a command out of it.
RUNS_OUTSIDE = "exec:unsandboxed"
_EVERY_TIME = frozenset({DISCARDS_WORK, UNCONFINED_PROGRAM, RUNS_OUTSIDE})

#: The kind of a call that starts a language server in the project: a program
#: that may run the project's own build scripts. It asks in every mode but auto,
#: plan mode included, since what it gives back is reading.
KIND_SERVER = "server.start"
#: A picture, a clip of speech or a video made by a media model: it is billed
#: to the person's account, and what it is made from is sent to the provider.
KIND_MEDIA = "media.generate"

PLAN_REFUSAL = (
    "Refused: plan mode is on, so nothing is changed or run yet. Keep researching with the "
    "read-only tools. When the plan is ready, call exit_plan_mode with it and wait for the "
    "user's answer."
)
STOPPED_REFUSAL = "Not run: the user stopped the turn before this call started."
#: The label a refused call is shown with, by the step that refused it.
_REFUSED_AS = {"plan": "Plan mode", "guard": "Refused"}

#: Why a call runs when nothing but automatic mode lets it: the calls the
#: check on automatic mode looks at.
AUTO_MODE = "auto mode"
#: What that check does not look at: a file change is shown as a diff and can
#: be taken back, and a search sends nothing but its words.
UNLOOKED = FILE_TOOLS | {"web_search"}


@dataclass(frozen=True)
class Pending:
    """A call, as the gate weighs it."""

    tool: str
    arguments: dict[str, Any]
    kind: str
    tags: frozenset[str] = frozenset()
    asset: str = ""
    #: Why the SDK flagged the command, when it did.
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reason: str
    #: The rule that decided, as written in the settings.
    rule: str | None = None
    #: Which step decided: ``floor``, ``rule``, ``guard``, ``plan``, ``hook``,
    #: ``session``, ``mode``, ``check``.
    by: str = "mode"
    #: What the model is told when the call is refused, when the usual
    #: wording would not say enough.
    say: str = ""
    #: What the check on automatic mode said about the call, for the record.
    look: Mapping[str, Any] | None = None


@dataclass
class CallRecord:
    """What the gate knows about one call, for the session to show."""

    decision: str = ""
    refused: bool = False
    #: A short label when refused: ``Declined``, ``Denied by rule``.
    label: str = ""
    diffs: list[Diff] = field(default_factory=list)


def _rule_text(match: Any) -> str:
    rule = match.rule
    return f"{rule.tool}({rule.specifier})" if rule.specifier else str(rule.tool)


# ------------------------------------------------------------- settings --


def rules_from_settings(
    permissions: Mapping[str, Any] | None,
    root: Path,
    problems: list[str],
    source: str = "settings",
) -> PermissionRules:
    """The rules a ``permissions`` block holds, taken one entry at a time.

    An entry that is not a rule is added to ``problems``, with the list it is
    in, and left out. Every other entry stays in force: a typo, or a project
    file somebody else wrote, must not switch off the person's own rules.
    """
    kept: dict[str, list[PermissionRule]] = {"allow": [], "ask": [], "deny": []}
    for outcome, rules in kept.items():
        raw = (permissions or {}).get(outcome)
        if raw is None:
            continue
        if isinstance(raw, (str, bytes, Mapping)) or not isinstance(raw, Iterable):
            problems.append(
                f"permissions.{outcome} must be a list of rules, not {type(raw).__name__}, so it "
                "is ignored. The other rules stay in force."
            )
            continue
        for entry in raw:
            try:
                if not isinstance(entry, str):
                    raise ValueError("not text")
                rules.append(PermissionRule.parse(entry, source=source))
            except ValueError:
                shown = repr(entry)
                shown = shown if len(shown) <= 80 else shown[:79] + "…"
                problems.append(
                    f"permissions.{outcome}: {shown} is not a permission rule (expected Tool or "
                    "Tool(pattern)), so this entry is ignored. The other rules stay in force."
                )
    return PermissionRules(
        allow=tuple(kept["allow"]), ask=tuple(kept["ask"]), deny=tuple(kept["deny"]), root=root
    )


# ----------------------------------------------------------- rule views --

#: Rule names whose pattern is a path.
_PATH_RULES = frozenset(
    {"read", "edit", "write", "multi_edit", "multiedit", "notebook_edit", "append", "*"}
)
_GLOB = re.compile(r"[*?]")


def _fold(text: str) -> str:
    """``text`` the way a volume that ignores case compares it."""
    return unicodedata.normalize("NFC", text).casefold()


def _anchored(spec: str, root: Path) -> str | None:
    """The absolute pattern a path rule stands for; ``None`` for a bare name.

    Anchored as the SDK's matcher anchors it: ``//abs``, ``~/home``, and
    everything else under the project.
    """
    if "/" not in spec:
        return None
    if spec.startswith("//"):
        return spec[1:]
    if spec.startswith("~/"):
        return str(Path.home()) + spec[1:]
    if spec.startswith("/"):
        return str(root) + spec
    return str(root / spec.removeprefix("./"))


def _resolved(pattern: str) -> str:
    """An absolute pattern, with the symbolic links of its literal part followed."""
    parts = pattern.split("/")
    literal = next((at for at, part in enumerate(parts) if _GLOB.search(part)), len(parts))
    head = os.path.realpath("/".join(parts[:literal]) or "/")
    return "/".join([head.rstrip("/"), *parts[literal:]]) if literal < len(parts) else head


@dataclass(frozen=True)
class _Paths:
    """A rule set, ready to be asked about a path under each of the path's names."""

    #: The rules as written, and with their patterns' symbolic links followed.
    spelled: tuple[PermissionRules, ...]
    #: The same with case set aside, for a volume that ignores it.
    folded: tuple[PermissionRules, ...]
    #: Each rewritten rule, back to the rule as it was written.
    written: Mapping[PermissionRule, PermissionRule]

    @classmethod
    def of(cls, rules: PermissionRules, root: Path) -> _Paths:
        written: dict[PermissionRule, PermissionRule] = {}

        def rewritten(given: PermissionRules, rewrite: Callable[[str], str]) -> PermissionRules:
            def each(group: tuple[PermissionRule, ...]) -> tuple[PermissionRule, ...]:
                out: list[PermissionRule] = []
                for rule in group:
                    spec = rule.specifier
                    if (
                        spec is None
                        or rule.tool.lower() not in _PATH_RULES
                        or spec.startswith("domain:")
                    ):
                        out.append(rule)
                        continue
                    changed = replace(rule, specifier=rewrite(spec))
                    if changed != rule:
                        written[changed] = written.get(rule, rule)
                    out.append(changed)
                return tuple(out)

            return replace(
                given, allow=each(given.allow), ask=each(given.ask), deny=each(given.deny)
            )

        def followed(spec: str) -> str:
            anchored = _anchored(spec, root)
            return spec if anchored is None else "/" + _resolved(anchored)

        def folded(spec: str) -> str:
            anchored = _anchored(spec, root)
            return _fold(spec if anchored is None else "/" + anchored)

        resolved = rewritten(rules, followed)
        spelled = (rules,) if resolved == rules else (rules, resolved)
        return cls(
            spelled=spelled,
            folded=tuple(rewritten(each, folded) for each in spelled),
            written=written,
        )


def _covers(rule: PermissionRule, tool: str, aliases: Mapping[str, frozenset[str]]) -> bool:
    """Whether a rule's name covers ``tool``, as the SDK matches names."""
    named = PermissionRules(allow=(PermissionRule(rule.tool),), aliases=aliases)
    return named.match(tool) is not None


@dataclass(frozen=True)
class _Views:
    """One rule set, prepared for the questions the gate puts to it."""

    rules: PermissionRules
    #: The deny and ask rules alone, and the allow rules alone.
    limits: PermissionRules
    grants: PermissionRules
    #: For paths: every rule, then the deny and ask rules alone.
    paths: _Paths
    limit_paths: _Paths
    #: Allow rules that spell out one whole command line, by that line.
    exact: Mapping[str, PermissionRule]
    #: Whether any deny or ask rule is about the shell, and about reading.
    limits_bash: bool
    limits_read: bool

    @classmethod
    def of(cls, rules: PermissionRules, cwd: Path) -> _Views:
        root = rules.root or cwd
        limits = replace(rules, allow=())
        exact: dict[str, PermissionRule] = {}
        for rule in rules.allow:
            spec = rule.specifier
            if spec is not None and "*" not in spec and _covers(rule, "bash", rules.aliases):
                exact.setdefault(spec.strip(), rule)
        limiting = (*rules.deny, *rules.ask)
        return cls(
            rules=rules,
            limits=limits,
            grants=replace(rules, deny=(), ask=()),
            paths=_Paths.of(rules, root),
            limit_paths=_Paths.of(limits, root),
            exact=exact,
            limits_bash=any(_covers(rule, "bash", rules.aliases) for rule in limiting),
            limits_read=any(_covers(rule, "read", rules.aliases) for rule in limiting),
        )


def _strictest(matches: Iterable[Any]) -> Any:
    """The deny among ``matches``, else the ask, else nothing."""
    found = [m for m in matches if m is not None]
    for wanted in ("deny", "ask"):
        for match in found:
            if match.outcome == wanted:
                return match
    return None


@lru_cache(maxsize=512)
def _ignores_case(directory: str) -> bool:
    """Whether the volume ``directory`` is on treats ``A`` and ``a`` as one name."""
    swapped = directory.swapcase()
    if swapped == directory:
        return sys.platform in ("darwin", "win32")
    try:
        return os.path.samefile(directory, swapped)
    except OSError:
        return False


# ---------------------------------------------------------- shell lines --


@dataclass(frozen=True)
class _Reading:
    """What the gate knows about one command line before deciding on it."""

    line: shellguard.Line
    #: Plain, and the SDK's parser found the same words on it.
    vouched: bool = False
    #: Vouched for, and every program on it only reads.
    reads: bool = False
    #: Why a command found on a line that is not vouched for is never run.
    never: tuple[str, ...] = ()


def _read(command: str) -> _Reading:
    """Read ``command`` both ways. A line over the limit is not parsed at all."""
    if len(command) > shellguard.MAX_LINE:
        return _Reading(shellguard.inspect(command))
    return _read_cached(command)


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
    if not vouched:
        # The SDK judges the floor by the programs its parser found. Where the
        # two readings differ, judge the commands this one found as well.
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


def always_rule_for_command(command: str) -> tuple[str, str] | None:
    """The allow rule "don't ask again" adds for ``command``, and how to say it.

    A single plain command gets a prefix rule: its program, plus the
    subcommand for programs that have them. A compound line, a line that is
    not plain (a substitution, a redirection, a variable set in front of the
    command, a program given by path), or a program that runs arbitrary input
    gets a rule for the exact line only. ``None`` when no rule can stand for
    the line: it is too long to read, or holds a ``*``.
    """
    reading = _read(command)
    if reading.line.too_long:
        return None
    exact = _exact_rule(command)
    parsed = parse_command(command)
    if not reading.vouched or parsed.has_substitution or len(parsed.commands) != 1:
        return exact
    simple = parsed.commands[0]
    argv = list(simple.argv)
    if not argv or simple.redirects or simple.wrappers or list(simple.words) != argv:
        return exact
    program = argv[0]
    if "/" in program or program in _NO_PREFIX_PROGRAMS or "=" in program or "*" in program:
        return exact
    if program in _SUBCOMMAND_PROGRAMS:
        if len(argv) < 2 or argv[1].startswith("-"):
            return exact
        prefix = f"{program} {argv[1]}"
        # ``npm run build`` and ``uv run pytest`` name what runs one word later.
        if argv[1] in ("run", "exec", "x") and len(argv) > 2 and not argv[2].startswith("-"):
            prefix = f"{prefix} {argv[2]}"
        if "*" in prefix:
            return exact
        return f"Bash({prefix}:*)", f"{prefix} commands"
    return f"Bash({program}:*)", f"{program} commands"


# ---------------------------------------------------------- file targets --

_PATCH_FILE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+?)\s*$", re.MULTILINE)
_PATCH_MOVE = re.compile(r"^\*\*\* Move to: (.+?)\s*$", re.MULTILINE)
#: A line of ``grep`` output: ``name:number: text``.
_GREP_LINE = re.compile(r"^(.+?):(\d+): ")
#: Added to a search that found nothing, when a rule keeps some files from being read.
GREP_NOTE = " (files that a permission rule keeps from being read were not searched)"


def _odd_file(mode: int) -> str:
    """What a file that is neither a regular file nor a directory is, in words."""
    if stat.S_ISFIFO(mode):
        return "a named pipe (FIFO)"
    if stat.S_ISSOCK(mode):
        return "a socket"
    if stat.S_ISCHR(mode) or stat.S_ISBLK(mode):
        return "a device"
    return "not a regular file"


def _written(tool: str, arguments: Mapping[str, Any], cwd: Path) -> list[Path]:
    """The files a call to ``tool`` writes: what it must hold its turn for."""
    if tool not in FILE_TOOLS:
        return []
    if tool == "apply_patch":
        text = str(arguments.get("input", ""))
        named = [path for _, path in _PATCH_FILE.findall(text)] + _PATCH_MOVE.findall(text)
    else:
        named = [str(arguments.get("path") or "")]
    found = []
    for name in named:
        if name:
            target = Path(name).expanduser()
            found.append(target if target.is_absolute() else cwd / target)
    return found


def _is_utf8(path: str) -> bool:
    """Whether a regular file decodes as UTF-8 from its first byte to its last."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(path, "rb") as handle:
            while chunk := handle.read(1 << 20):
                decoder.decode(chunk)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    except OSError:
        return True  # unreadable: the tool reports that itself
    return True


#: What a model is told after a patch it wrote was rejected. Two things go
#: wrong without it: the same malformed patch is sent again, and the other
#: changes the patch carried (a file to delete, a file to add) are taken as done.
PATCH_HELP = (
    "\nNothing was changed: a patch applies completely or not at all, so no file named in it "
    "was updated, created or deleted. Inside a hunk every line begins with one of three "
    "characters: a space (unchanged), '-' (removed) or '+' (added). That includes blank lines "
    "and every line of a multi-line addition. Correct the patch, or make the same changes "
    "with edit, write or bash."
)


def _explained(tool: str, result: Any) -> Any:
    """``result``, with what to do next when it is a rejected patch."""
    if tool == "apply_patch" and isinstance(result, str) and result.startswith("patch not applied"):
        return result + PATCH_HELP
    return result


class PermissionGate:
    """Decides, asks, records, and only then runs."""

    def __init__(
        self,
        *,
        cwd: Path,
        mode: str,
        rules: PermissionRules,
        host: Host,
        trail: AuditTrail,
        environment: str = "local",
        on_mode: Callable[[str], Awaitable[None]] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self.cwd = cwd
        self.mode = mode
        self.rules = rules
        self.host = host
        self.trail = trail
        self.environment = environment
        self.harness: Harness | None = None
        #: The sandbox shell commands run in, when the session has one.
        self.box: sandbox.Sandbox | None = None
        self._on_mode = on_mode
        self._on_stop = on_stop
        self._session_allow: list[str] = []
        self._session = _Views.of(PermissionRules(root=cwd), cwd)
        self._prompt = asyncio.Lock()
        self._lock = threading.Lock()
        self._records: dict[str, CallRecord] = {}
        #: What a PreToolUse hook said about a call that is about to arrive.
        self._hooked: dict[tuple[str, str], tuple[str, str]] = {}
        #: Set when the person declines without a reason: the turn is over, and
        #: calls still queued in the same step are not offered.
        self.halted = False
        #: Whether an answer may allow a kind of call from then on, and whether
        #: one may allow every file change. Off where the administrator's
        #: settings say that each call is asked for.
        self.lasting = True
        self.lasting_edits = True
        #: The second look at what automatic mode runs unasked, when the
        #: session has one.
        self.reviewer: autocheck.Reviewer | None = None

    # ----------------------------------------------------------- records --

    def record(self, call_id: str) -> CallRecord:
        with self._lock:
            return self._records.setdefault(call_id, CallRecord())

    def _emptied_note(self, tool: str, call_id: str) -> str:
        """A reminder when an edit left a file with nothing in it.

        A model without a tool that deletes tends to "delete" by replacing a
        file's whole content with nothing, then report the file as removed.
        """
        if tool not in ("edit", "multi_edit", "write"):
            return ""
        with self._lock:
            record = self._records.get(call_id)
            emptied = [d.path for d in record.diffs if d.old and not d.new] if record else []
        if not emptied:
            return ""
        names = ", ".join(emptied)
        return (
            f"\nNote: {names} is now empty but still exists. If the file was meant to be "
            f"deleted, remove it with bash (`rm`) or with apply_patch when that tool is offered."
        )

    def refused(self, call_id: str) -> bool:
        """Whether the gate refused the call ``call_id``. Leaves its record where it is."""
        with self._lock:
            record = self._records.get(call_id)
            return bool(record and record.refused)

    def take(self, call_id: str) -> CallRecord:
        """The record of a finished call; it is forgotten once taken."""
        with self._lock:
            return self._records.pop(call_id, CallRecord())

    def on_change(self, change: Any) -> None:
        """The harness's ``on_change`` hook: a file was written. Thread-safe."""
        call_id = CURRENT_CALL.get()
        if call_id is None:
            context = current_tool_context()
            call_id = getattr(context, "tool_call_id", None) if context else None
        if call_id is None:
            return
        self.record(call_id).diffs.append(
            Diff(path=str(change.path), old=change.before, new=change.after or "")
        )

    def start_turn(self) -> None:
        self.halted = False
        self._hooked.clear()

    def follower(self, cwd: Path, rules: PermissionRules) -> PermissionGate:
        """The gate of another folder of the same session: a subagent's worktree.

        The same person is asked, one question at a time, in the mode this
        gate is in when each call arrives, and every decision goes to the same
        record. What is weighed from ``cwd`` is which paths are inside the
        folder, and how the rules read from there.
        """
        return _Follower(self, cwd, rules)

    def move(self, cwd: Path, rules: PermissionRules) -> None:
        """The session works in ``cwd`` from now on: every path is weighed from there.

        ``rules`` are the settings' rules as they read from the new folder.
        What the person allowed for the session is kept, and reads from there too.
        """
        self.cwd = cwd
        self.rules = rules
        self._session = _Views.of(
            PermissionRules.from_settings(
                {"allow": self._session_allow}, source="session", root=cwd
            ),
            cwd,
        )

    @staticmethod
    def _hook_key(tool: str, arguments: Mapping[str, Any]) -> tuple[str, str]:
        try:
            return tool, json.dumps(arguments, sort_keys=True, default=str)
        except (TypeError, ValueError):
            return tool, repr(arguments)

    def hook_decision(
        self, tool: str, arguments: dict[str, Any], decision: str, reason: str
    ) -> None:
        """A ``PreToolUse`` hook answered ``allow`` or ``ask`` for an upcoming call."""
        if decision in ("allow", "ask"):
            self._hooked[self._hook_key(tool, arguments)] = (decision, reason)

    # ------------------------------------------------------------- rules --

    @property
    def rules(self) -> PermissionRules:
        """The rules from the settings files."""
        return self._views.rules

    @rules.setter
    def rules(self, rules: PermissionRules) -> None:
        self._views = _Views.of(rules, self.cwd)

    @property
    def session_rules(self) -> list[str]:
        return list(self._session_allow)

    def allow_for_session(self, rule: str) -> None:
        if rule in self._session_allow:
            return
        try:
            PermissionRule.parse(rule)
        except ValueError:
            return
        self._session_allow.append(rule)
        self._session = _Views.of(
            PermissionRules.from_settings(
                {"allow": self._session_allow}, source="session", root=self.cwd
            ),
            self.cwd,
        )

    # ------------------------------------------------------------- paths --

    def _names(self, path: str) -> tuple[list[str], list[str]]:
        """The names one path goes by: as given and with links followed, then case-folded.

        The folded names are empty on a volume that tells ``A`` from ``a``.
        """
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = self.cwd / target
        names = [str(target)]
        # The file system follows a link before it applies the ``..`` after it.
        real = os.path.realpath(str(target))
        if real != os.path.normpath(str(target)):
            names.append(real)
        at = Path(real)
        while not at.is_dir() and at != at.parent:
            at = at.parent
        folded = list(dict.fromkeys(_fold(name) for name in names))
        return names, folded if _ignores_case(str(at)) else []

    def _path_match(self, paths: _Paths, tool: str, path: str) -> Any:
        """The rule that decides ``path``, weighed under every name the path has.

        A deny under any name refuses and an ask under any name asks. An
        allow holds only if the rules allow the path under each of its names.
        """
        if not len(paths.spelled[0]):
            return None
        names, folded_names = self._names(path)
        answers = [[rules.match(tool, path=name) for rules in paths.spelled] for name in names]
        answers += [
            [rules.match(tool, path=name) for rules in paths.folded] for name in folded_names
        ]
        found = _strictest(match for answer in answers for match in answer)
        if found is None:
            allowed = [next((m for m in answer if m is not None), None) for answer in answers]
            if not allowed or any(m is None for m in allowed):
                return None
            found = allowed[0]
        # Report the rule as it is written in the settings, not as it was matched.
        return PermissionMatch(
            outcome=found.outcome, rule=paths.written.get(found.rule, found.rule)
        )

    def _file_match(self, views: _Views, tool: str, path: str) -> Any:
        """The rule for changing ``path``: its own, or a ``Read`` rule that limits it.

        A change is shown as a diff of the file's text, so a file the rules
        keep from being read is kept from being changed through these tools.
        """
        own = self._path_match(views.paths, tool, path)
        limit = self._path_match(views.limit_paths, "read", path)
        return _strictest((own, limit)) or own

    def _match(self, views: _Views, call: Pending) -> Any:
        """The rule in ``views`` that decides ``call``, or ``None``. Not for ``bash``."""
        tool, args = call.tool, call.arguments
        if tool in READ_TOOLS:
            return self._path_match(views.paths, "read", str(args.get("path") or "."))
        if tool == "apply_patch":
            # A patch names several files; the strictest answer among them holds.
            paths = render.patch_paths(str(args.get("input", "")))
            matches = [self._file_match(views, "edit", p) for p in paths]
            strict = _strictest(matches)
            if strict is not None:
                return strict
            if matches and all(m is not None and m.outcome == "allow" for m in matches):
                return matches[0]
            return None
        if tool in FILE_TOOLS:
            return self._file_match(views, tool, str(args.get("path", "")))
        if tool == "web_fetch":
            return views.rules.match("web_fetch", url=str(args.get("url", "")))
        return views.rules.match(tool)

    def _unsafe_target(self, call: Pending) -> Decision | None:
        """Why a file tool must not run on what it was pointed at, if it must not.

        Opening a named pipe, a socket or a device can block for ever, and
        nothing downstream has a timeout for it. The tools that change a file
        read it as UTF-8 with replacement characters and write the result
        back, which damages every byte that was not UTF-8.
        """
        tool, args = call.tool, call.arguments
        targets: list[tuple[str, bool]]
        if tool == "apply_patch":
            found = _PATCH_FILE.findall(str(args.get("input", "")))
            targets = [(path, how != "Delete") for how, path in found]
        elif tool in FILE_TOOLS:
            targets = [(str(args.get("path") or ""), True)]
        elif tool in ("read", "grep"):
            targets = [(str(args.get("path") or ""), False)]
        else:
            return None
        for path, changes in targets:
            if not path:
                continue
            target = Path(path).expanduser()
            full = str(target if target.is_absolute() else self.cwd / target)
            if changes and _is_administrators(Path(full)):
                return Decision(
                    "deny",
                    "it is the administrator's settings for this machine",
                    by="guard",
                    say=(
                        f"Refused: {path} holds the settings the administrator of this machine "
                        "enforces, and is not for the agent to change. Nothing was changed. Do "
                        "not try another way: tell the person what you wanted to change and why."
                    ),
                )
            if connections.is_store(Path(full)):
                return Decision(
                    "deny",
                    "it is where the sign-ins are stored",
                    by="guard",
                    say=(
                        f"Refused: {path} holds the person's sign-ins to model providers and is "
                        "not for the agent to read or change. Nothing was read or changed. Do "
                        "not try another way: a sign-in is managed by the person, with /login "
                        "and /logout."
                    ),
                )
            try:
                mode = os.stat(full).st_mode
            except (OSError, ValueError):
                continue  # missing or out of reach: the tool says so itself
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                what = _odd_file(mode)
                return Decision(
                    "deny",
                    f"{path} is {what}, not a regular file",
                    by="guard",
                    say=(
                        f"Refused: {path} is {what}, not a regular file, and {tool} works on "
                        "regular files only: opening it could block for ever. Nothing was read "
                        "or changed. Do not retry it with this tool."
                    ),
                )
            if changes and not _is_utf8(full):
                return Decision(
                    "deny",
                    f"{path} is not UTF-8 text",
                    by="guard",
                    say=(
                        f"Refused: {path} is not valid UTF-8 text (it is in another encoding, or "
                        f"it is binary), and {tool} would rewrite every byte it cannot decode, "
                        "damaging the file. Nothing was changed. To change this file use bash "
                        "with a program that works on bytes or is told the encoding, for "
                        "example perl -pi -e, or python3 opening the file with its encoding. "
                        "Tell the user the file is not UTF-8."
                    ),
                )
        return None

    # ------------------------------------------------------- shell lines --

    def _weighed(self, call: Pending) -> Pending:
        """``call``, with a command line's kind and floor as this gate reads them.

        The SDK's label is kept unless the second reading disagrees: a line it
        calls a read is a command unless :mod:`shellguard` vouches for it, and
        a never-run command found only by the second reading is on the floor.
        """
        if call.tool != "bash":
            return call
        reading = _read(str(call.arguments.get("command", "")))
        kind, tags, reasons = call.kind, call.tags, call.reasons
        if kind == KIND_READ and not reading.reads:
            kind = KIND_EXEC
        elif (
            kind == KIND_EXEC and reading.reads and not any(tag.startswith("exec:") for tag in tags)
        ):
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
        if kind == call.kind and tags == call.tags:
            return call
        return replace(call, kind=kind, tags=tags, reasons=reasons)

    def _leaves_sandbox(self, call: Pending) -> bool:
        """Whether ``call`` is a command asking out of a sandbox that is on."""
        box = self.box
        return (
            box is not None
            and box.on
            and call.tool == "bash"
            and sandbox.asks_outside(call.arguments)
        )

    def _bash_limit(self, reading: _Reading) -> Any:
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

    def _bash_allow(self, views: _Views, reading: _Reading) -> Any:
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
        if reading.vouched:
            return views.grants.match("bash", command=line.source)
        return None

    def _bash_rest(self, call: Pending, reading: _Reading) -> Decision:
        """A command line no deny rule, ask rule, plan mode or hook has settled."""
        line = reading.line
        if line.too_long and self.mode != BYPASS:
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
            return Decision(
                "ask",
                f"the command has {line.why}, so the permission rules cannot be checked "
                "against everything it runs",
                by="guard",
            )
        for views, reason, by in sources:
            match = self._bash_allow(views, reading)
            if match is not None:
                return Decision("allow", reason, _rule_text(match), by=by)
        box = self.box
        if (
            call.kind != KIND_READ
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

    # ------------------------------------------------------------ decide --

    def decide(self, call: Pending) -> Decision:
        """What happens to ``call``. Asks nobody, records nothing."""
        call = self._weighed(call)
        if "exec:never" in call.tags:
            why = ", ".join(call.reasons) or "it is on the never-run list"
            return Decision("deny", f"this command is never run ({why})", by="floor")
        reading = _read(str(call.arguments.get("command", ""))) if call.tool == "bash" else None
        match = self._match(self._views, call) if reading is None else self._bash_limit(reading)
        if match is not None and match.outcome == "deny":
            return Decision("deny", "a permission rule denies it", _rule_text(match), by="rule")
        if call.tool in OWN_TOOLS:
            return Decision("allow", "the agent's own bookkeeping")
        unsafe = self._unsafe_target(call)
        if unsafe is not None:
            return unsafe
        if self.mode == "plan" and call.kind in (KIND_WRITE, KIND_EXEC, KIND_MEDIA):
            return Decision("deny", "plan mode is on", by="plan")
        if RUNS_OUTSIDE in call.tags:
            # No mode, rule or hook answers for the person here, the bypass
            # mode included: the sandbox is what makes not asking safe.
            box = self.box
            if box is None or not box.policy.allow_unsandboxed:
                return Decision(
                    "deny",
                    "running outside the sandbox is turned off in the settings",
                    by="sandbox",
                    say=(
                        "Refused: the settings do not let a command run outside the sandbox. "
                        "Run it without unsandboxed, do it another way, or tell the user "
                        "what the sandbox stopped."
                    ),
                )
            return Decision("ask", "it would run outside the sandbox", by="guard")
        if match is not None and match.outcome == "ask":
            return Decision("ask", "a permission rule asks for it", _rule_text(match), by="rule")
        hooked = self._hooked.get(self._hook_key(call.tool, call.arguments))
        if hooked is not None:
            # A hook is the person's own program speaking: its "ask" is a rule
            # to ask, and its "allow" is their answer given in advance.
            said, why = hooked
            return Decision(
                "ask" if said == "ask" else "allow",
                why or f"a hook said {said}",
                by="rule" if said == "ask" else "hook",
            )
        if reading is not None:
            return self._bash_rest(call, reading)
        if match is not None and match.outcome == "allow":
            return Decision("allow", "a permission rule allows it", _rule_text(match), by="rule")
        session = self._match(self._session, call)
        if session is not None and session.outcome == "allow":
            return Decision(
                "allow", "allowed earlier in this session", _rule_text(session), by="session"
            )
        if ACTS_AS_THE_PERSON in call.tags:
            # No mode answers for the person here: only they do, or a rule of theirs.
            return Decision("ask", "it acts in your own browser, signed in as you", by="guard")
        if self.mode == BYPASS:
            # The person took the questions away themselves. What refuses
            # (the never-run list, their deny rules, their hooks) has been
            # heard above; so have their own ask rules.
            return self._mode_default(call)
        if DISCARDS_WORK in call.tags:
            return Decision("ask", "it throws away work that is kept nowhere else", by="guard")
        if UNCONFINED_PROGRAM in call.tags:
            return Decision(
                "ask", "it is a program that runs outside a sandbox, like a command", by="guard"
            )
        return self._mode_default(call)

    def _mode_default(self, call: Pending) -> Decision:
        if call.kind == KIND_READ:
            return Decision("allow", "reads run")
        if self.mode == "auto":
            return Decision("allow", AUTO_MODE)
        if self.mode == BYPASS:
            return Decision("allow", "the bypass-permissions mode")
        if call.kind == KIND_WRITE:
            if self.mode == "accept-edits":
                return Decision("allow", "the mode accepts edits")
            return Decision("ask", "changes a file")
        if call.kind == KIND_EXEC:
            return Decision("ask", "runs a command")
        if call.kind == KIND_NETWORK:
            return Decision("ask", "fetches from the network")
        if call.kind == KIND_SERVER:
            return Decision("ask", "starts a language server in this project")
        if call.kind == KIND_MEDIA:
            return Decision("ask", "a media model makes it, billed to your account")
        return Decision("ask", "runs a tool that was not reviewed")

    # ---------------------------------------------------------- wrapping --

    def wrap(self, tool: Tool, spec: Any) -> Tool:
        """The ``wrap`` of :func:`locus.harness.build_harness`.

        ``spec`` is how the harness labels a call to this tool: an
        :class:`~locus.control.Action`, or a function of the call that
        returns one.
        """

        def describe(arguments: dict[str, Any]) -> Pending:
            reasons: tuple[str, ...] = ()
            if tool.name == "bash":
                command = str(arguments.get("command", ""))
                if len(command) > shellguard.MAX_LINE:
                    # Labelling a line means parsing it, several times over, and
                    # the cost grows faster than the line. This one is not read.
                    tags = {"bash", "exec:unparsed"}
                    if arguments.get("background"):
                        tags.add("exec:background")
                    return Pending(
                        tool="bash",
                        arguments=arguments,
                        kind=KIND_EXEC,
                        tags=frozenset(tags),
                        asset=command,
                        reasons=("too long to check",),
                    )
                reasons = tuple(classify_command(command).reasons)
            action = resolve_action(spec, tool.name, arguments)
            return self._weighed(
                Pending(
                    tool=tool.name,
                    arguments=arguments,
                    kind=str(action.kind),
                    tags=frozenset(action.tags),
                    asset=str(action.asset),
                    reasons=reasons,
                )
            )

        return self._gated(tool, describe)

    def guard(
        self,
        tool: Tool,
        *,
        kind: str | Callable[[dict[str, Any]], str],
        asset: Callable[[dict[str, Any]], str],
        tags: frozenset[str] | Callable[[dict[str, Any]], frozenset[str]] = frozenset(),
    ) -> Tool:
        """Gate a tool that is not the harness's: a fetch, an MCP tool.

        ``kind`` and ``tags`` may depend on the call: a tool that starts
        something the first time and only reads afterwards is two kinds of call.
        """

        def describe(arguments: dict[str, Any]) -> Pending:
            return Pending(
                tool=tool.name,
                arguments=arguments,
                kind=kind(arguments) if callable(kind) else kind,
                tags=tags(arguments) if callable(tags) else tags,
                asset=asset(arguments),
            )

        return self._gated(tool, describe)

    def _gated(self, tool: Tool, describe: Callable[[dict[str, Any]], Pending]) -> Tool:
        inner = tool.fn
        signature = inspect.signature(inner)
        context_names = [name for name in signature.parameters if name in ("ctx", "context")]

        async def gated(**kwargs: Any) -> Any:
            context = next((kwargs[n] for n in context_names if kwargs.get(n) is not None), None)
            if context is None:
                context = current_tool_context()
            call_id = getattr(context, "tool_call_id", None) or f"call-{id(kwargs):x}"
            filelock.keep_line_endings(tool.name, kwargs, self.cwd)
            arguments = {k: v for k, v in kwargs.items() if k not in context_names}

            async def perform() -> Any:
                token = CURRENT_CALL.set(call_id)
                try:
                    # One change to a file at a time, whoever else is working on it.
                    async with filelock.writing(_written(tool.name, arguments, self.cwd)):
                        if inspect.iscoroutinefunction(inner):
                            return await inner(**kwargs)
                        # A tool body that blocks (a command, a large read) must not
                        # block the loop that hears "stop".
                        result = await asyncio.to_thread(inner, **kwargs)
                        return await result if inspect.isawaitable(result) else result
                finally:
                    CURRENT_CALL.reset(token)

            result = _explained(tool.name, await self._call(describe(arguments), call_id, perform))
            # A provider key is not for the model or the transcript, however
            # it got into what a tool returned.
            result = connections.scrub(result)
            if isinstance(result, str):
                result += self._emptied_note(tool.name, call_id)
                if tool.name == "grep" and not self.record(call_id).refused:
                    result = self._screened(result, str(arguments.get("pattern", "")))
            return result

        # ``Tool.execute`` reads the signature to coerce argument types and to
        # hand over the tool context, so the wrapper presents the original's.
        gated.__signature__ = signature  # type: ignore[attr-defined]
        gated.__name__ = getattr(inner, "__name__", tool.name)
        gated.__doc__ = getattr(inner, "__doc__", None)
        return tool.model_copy(update={"fn": gated})

    # ------------------------------------------------------------ a call --

    async def _call(
        self, call: Pending, call_id: str, perform: Callable[[], Awaitable[Any]]
    ) -> Any:
        record = self.record(call_id)
        background = IN_BACKGROUND.get()
        if self.halted and not background:
            record.refused, record.label = True, "Not run"
            return STOPPED_REFUSAL
        decision = self.decide(call)
        held = False
        if decision.outcome == "allow":
            look = await self._looked(call, decision)
            if look is not None and self.halted and not background:
                record.refused, record.label = True, "Not run"
                return STOPPED_REFUSAL  # stopped while the call was looked at
            if look is not None:
                decision = replace(decision, look=look.record())
            if look is None or not look.held:
                record.decision = decision.reason
                return await self._admit(call, "allow", perform, decision)
            # The check takes the mode's yes back to a question for the person.
            held = True
            decision = Decision("ask", look.reason(), by="check", look=look.record())
        if decision.outcome == "deny":
            record.refused, record.label = True, _REFUSED_AS.get(decision.by, "Denied")
            return await self._refuse(call, decision)

        # It needs a person. One question at a time, and the answer to the
        # previous one may have settled this one. The question is what waits
        # its turn, not the work: a call that was approved runs after the
        # lock is released, so that a call it makes itself (a program's tool
        # call) or one beside it can be put to the person while it runs.
        approved_by: str | None = None
        async with self._prompt:
            if self.halted and not background:
                record.refused, record.label = True, "Not run"
                return STOPPED_REFUSAL
            again = self.decide(call)
            if not (held and again.outcome == "allow" and again.reason == AUTO_MODE):
                # Anything but the mode's same yes is newer than the look: a
                # rule the person added with their last answer, another mode.
                decision = again
            if decision.outcome == "allow":
                record.decision = decision.reason
                outcome = "allow"
            elif decision.outcome == "deny":
                record.refused, record.label = True, _REFUSED_AS.get(decision.by, "Denied")
                return await self._refuse(call, decision)
            elif not self.host.can_approve:
                record.refused, record.label = True, "Needs approval"
                await self._hold(call, decision, "nobody is attending this run")
                return (
                    f"Refused: this call needs the user's approval ({decision.reason}) and nobody "
                    "is attending this run. Do not retry it. Say what you could not do and why."
                )
            else:
                request, refusal = self._request(call, call_id, decision)
                if request is None:
                    # The tool itself would refuse (an edit to a file not read yet):
                    # say so without bothering the person.
                    record.refused, record.label = True, "Refused"
                    return refusal
                reply = await self.host.permission(request)
                declined = await self._answered(call, record, decision, request, reply)
                if declined is not None:
                    return declined
                outcome, approved_by = "ask", "user"
        if approved_by is None:
            return await self._admit(call, outcome, perform, decision)
        return await self._admit(call, outcome, perform, decision, approved_by=approved_by)

    async def _looked(self, call: Pending, decision: Decision) -> autocheck.Look | None:
        """The second look at a call that only automatic mode lets run, when one is taken."""
        reviewer = self.reviewer
        if reviewer is None or decision.reason != AUTO_MODE or call.tool in UNLOOKED:
            return None
        return await reviewer.look(call.tool, call.arguments, call.kind, self.cwd)

    async def _answered(
        self,
        call: Pending,
        record: CallRecord,
        decision: Decision,
        request: PermissionRequest,
        reply: PermissionReply,
    ) -> str | None:
        """Take the person's answer. ``None`` when they approved, else what the model is told."""
        chosen = next((o for o in request.options if o.id == reply.option), None)
        if chosen is not None and chosen.kind in ("allow_once", "allow_always"):
            if chosen.kind == "allow_always":
                await self._remember(call, request)
            record.decision = "approved by the user"
            return None
        record.refused, record.label = True, "Declined"
        feedback = (reply.feedback or "").strip()
        await self._hold(
            call, decision, "the user declined" + (": " + feedback if feedback else "")
        )
        if feedback:
            return (
                "The user declined this call and said:\n"
                f"{feedback}\n"
                "Follow that instead of retrying the same call."
            )
        if IN_BACKGROUND.get():
            # A background subagent's call: it ends, and the turn the person is
            # watching goes on.
            return (
                "The user declined this call. Stop here: do not retry it or try another way. "
                "Report what you did and what you could not do."
            )
        # No reason given: stop and let them say what they want.
        self.halted = True
        if self._on_stop is not None:
            self._on_stop()
        return (
            "The user declined this call. Stop here: do not retry it or try another way. "
            "Wait for the user to say what they want."
        )

    async def _remember(self, call: Pending, request: PermissionRequest) -> None:
        """Apply a "don't ask again" answer."""
        if call.tool in FILE_TOOLS:
            if self.mode == "default" and self._on_mode is not None:
                await self._on_mode("accept-edits")
            return
        if request.rule:
            self.allow_for_session(request.rule)

    # ----------------------------------------------------------- request --

    def _request(
        self, call: Pending, call_id: str, decision: Decision
    ) -> tuple[PermissionRequest | None, str]:
        """The question to put to the person, or the reason there is none to put."""
        view = render.view_for(call_id, call.tool, call.arguments, str(self.cwd))
        view.status = "pending"
        rule: str | None = None
        always: str | None = None

        if call.tool in FILE_TOOLS:
            diffs, refusal = self._planned(call)
            if refusal is not None:
                return None, refusal
            view.diffs = diffs
            always = "Yes, and accept edits for the rest of this session"
        elif call.tool == "bash":
            command = str(call.arguments.get("command", ""))
            view.text = command
            offered = always_rule_for_command(command)
            # Offered only when saving it would settle this very line next time.
            if offered is not None and self._would_allow(offered[0], command):
                rule, label = offered
                always = f"Yes, and don't ask again for {label} in this session"
        elif call.tool == "web_fetch":
            url = str(call.arguments.get("url", ""))
            view.text = url
            host = urlparse(url).hostname or ""
            if host:
                rule = f"WebFetch(domain:{host})"
                always = f"Yes, and don't ask again for {host} in this session"
        elif call.tool == "run_code":
            # The program is what the person decides on: shown as it will run.
            view.text = str(call.arguments.get("code", ""))
        else:
            view.text = json.dumps(call.arguments, indent=2, default=str)
            rule = call.tool
            always = (
                f"Yes, and don't ask again for {render.display_name(call.tool)} in this session"
            )
        if _EVERY_TIME & call.tags:
            rule = always = None
        if not self.lasting or (call.tool in FILE_TOOLS and not self.lasting_edits):
            always = None  # the administrator's settings: every call is asked for

        options = [PermissionOption("allow_once", "allow_once", "Yes")]
        # A rule that says "ask" means ask every time: no shortcut around it.
        if always is not None and decision.by != "rule":
            options.append(PermissionOption("allow_always", "allow_always", always))
        options.append(
            PermissionOption(
                "reject_once", "reject_once", "No, and tell the agent what to do instead"
            )
        )
        return PermissionRequest(view=view, options=options, reason=decision.reason, rule=rule), ""

    def _would_allow(self, rule: str, command: str) -> bool:
        """Whether ``rule``, saved for the session, would let ``command`` run unasked."""
        try:
            saved = PermissionRules.from_settings({"allow": [rule]}, root=self.cwd)
        except (ValueError, TypeError):
            return False
        return self._bash_allow(_Views.of(saved, self.cwd), _read(command)) is not None

    def _screened(self, result: str, pattern: str) -> str:
        """A ``grep`` result without the lines of files a rule keeps from being read.

        The tool searches a tree; a ``Read`` rule names files in it. What is
        returned depends only on the lines that may be shown: a search whose
        every hit was in a protected file reads exactly like a search with no
        hit at all, so searching cannot be used to learn what such a file
        holds one pattern at a time.
        """
        if not self._views.limits_read:
            return result
        hidden: dict[str, bool] = {}
        kept: list[str] = []
        shown = 0
        for line in result.split("\n"):
            found = _GREP_LINE.match(line)
            if found is None:
                kept.append(line)
                continue
            name = found.group(1)
            if name not in hidden:
                limit = self._path_match(self._views.limit_paths, "read", name)
                hidden[name] = limit is not None
            if not hidden[name]:
                kept.append(line)
                shown += 1
        if any(hidden.values()) and not shown:
            kept = [line for line in kept if line.startswith("... more matches")]
            kept = kept or [f"no matches for {pattern}"]
        return "\n".join(
            line + GREP_NOTE if line.startswith("no matches for ") else line for line in kept
        )

    def _planned(self, call: Pending) -> tuple[list[Diff], str | None]:
        """The change a file tool would make, or why it would be refused."""
        if self.harness is None:
            return [], None
        from locus.harness.tools import PLANNERS

        planner = PLANNERS.get(call.tool)
        if planner is None:
            return [], None
        try:
            plan = planner(self.harness.context, **call.arguments)
        except TypeError as exc:
            return [], f"Error: {call.tool} was called with the wrong arguments: {exc}"
        except Exception as exc:
            return [], f"Error: {exc}"
        if isinstance(plan, str):
            return [], plan
        return [Diff(path=str(c.path), old=c.before, new=c.after or "") for c in plan.changes], None

    # ------------------------------------------------------------- audit --

    def _action(self, call: Pending, outcome: str) -> Any:
        return verdict_action(
            call.tool,
            outcome,
            asset=call.asset[:500],
            kind=call.kind,
            environment=self.environment,
        )

    def _context(self, decision: Decision) -> Mapping[str, Any]:
        context: dict[str, Any] = {"mode": self.mode, "decided_by": decision.by}
        if decision.rule:
            context["rule"] = decision.rule
        if decision.look:
            context["check"] = dict(decision.look)
        return context

    async def _admit(
        self,
        call: Pending,
        outcome: str,
        perform: Callable[[], Awaitable[Any]],
        decision: Decision,
        approved_by: str | None = None,
    ) -> Any:
        return await admit(
            self._action(call, outcome),
            perform,
            policy=VERDICT_POLICY,
            trail=self.trail,
            approved_by=approved_by,
            context=self._context(decision),
        )

    async def _never(self) -> Any:  # pragma: no cover - admit refuses before calling it
        raise AssertionError("a refused call was performed")

    async def _refuse(self, call: Pending, decision: Decision) -> str:
        """Record a denial and word it for the model."""
        # ``admit`` writes the refusal on the trail and raises; the raise is expected.
        with contextlib.suppress(AdmissionError):
            await admit(
                self._action(call, "deny"),
                self._never,
                policy=VERDICT_POLICY,
                trail=self.trail,
                context=self._context(decision),
            )
        if decision.by == "plan":
            return PLAN_REFUSAL
        if decision.say:
            return decision.say
        rule = f" ({decision.rule})" if decision.rule else ""
        return (
            f"Refused: {decision.reason}{rule}. Do not retry it or look for another way to do "
            "the same thing. If the task cannot be done without it, tell the user."
        )

    async def _hold(self, call: Pending, decision: Decision, why: str) -> None:
        """Record a call that needed a person and did not get a yes."""
        with contextlib.suppress(AdmissionError):
            await admit(
                self._action(call, "ask"),
                self._never,
                policy=VERDICT_POLICY,
                trail=self.trail,
                context={**self._context(decision), "answer": why},
            )


def plan_view(call_id: str, plan: str) -> ToolView:
    """The view of an ``exit_plan_mode`` call: the plan, for the person to judge."""
    return ToolView(
        id=call_id,
        tool="exit_plan_mode",
        title="Ready to code?",
        kind="switch_mode",
        status="pending",
        raw_input={"plan": plan},
        text=plan,
    )


def _is_administrators(path: Path) -> bool:
    """Whether ``path`` is the administrator's settings file, or in the folder it is kept in."""
    folder = settings_mod.managed_file().parent
    with contextlib.suppress(OSError, ValueError):
        return path.resolve().is_relative_to(folder.resolve())
    return False


class _Follower(PermissionGate):
    """A gate for another folder that follows the session's own gate."""

    def __init__(self, leader: PermissionGate, cwd: Path, rules: PermissionRules) -> None:
        self._leader = leader
        super().__init__(
            cwd=cwd,
            mode=leader.mode,
            rules=rules,
            host=leader.host,
            trail=leader.trail,
            environment=leader.environment,
            on_mode=leader._on_mode,
            on_stop=leader._on_stop,
        )
        # One question at a time for the person, and one record of the calls:
        # the session reads a call's diffs from its own gate.
        self._prompt = leader._prompt
        self._lock = leader._lock
        self._records = leader._records
        self._hooked = leader._hooked
        self.box = leader.box
        self.lasting = leader.lasting
        self.lasting_edits = leader.lasting_edits

    @property
    def mode(self) -> str:
        return self._leader.mode

    @mode.setter
    def mode(self, value: str) -> None:
        """The mode is the session's: it is changed there."""

    @property
    def reviewer(self) -> autocheck.Reviewer | None:
        return self._leader.reviewer

    @reviewer.setter
    def reviewer(self, value: autocheck.Reviewer | None) -> None:
        """The check is the session's: it is set on its own gate."""

    @property
    def halted(self) -> bool:
        return self._leader.halted

    @halted.setter
    def halted(self, value: bool) -> None:
        if value:
            self._leader.halted = True
