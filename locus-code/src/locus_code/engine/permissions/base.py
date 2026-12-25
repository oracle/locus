# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a decision is made of: the kinds of call, the tags that change how one is weighed, and
the records the gate keeps.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from locus_code.engine.shellguard.reading import FOREIGN_SHELLS
from locus_code.engine.views import (
    Diff,
    ToolView,
)
from locus_code.engine.winpaths import on_windows, program_name

if TYPE_CHECKING:
    pass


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


#: Tools outside the harness that read the file a path names, so a ``Read(...)``
#: rule holds for them. Unlike the harness's file tools they read a leading
#: ``~`` as the person's home folder, and the gate weighs the path that way.
PATH_READERS = frozenset({"zoom_image", "lsp"})


#: The tools that carry a command line, and the argument that holds it. What
#: ``write_stdin`` writes is typed into whatever reads the input of a background
#: command, and that may be a shell: the gate reads the text as it reads a line
#: given to ``bash``.
LINE_TOOLS: Mapping[str, str] = {"bash": "command", "write_stdin": "text"}


#: Tools that act only on what the agent itself keeps or started: its task
#: list, the output of its own commands, stopping one of them. They never ask.
OWN_TOOLS = frozenset(
    {"todo_write", "todo_read", "bash_output", "wait_shell", "kill_shell", "fetch_tool_result"}
)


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


#: Subcommands that run what follows them: ``uv run pytest``, ``npm exec tsc``,
#: ``bun x cowsay``. "Don't ask again" names the word after such a subcommand,
#: which says what runs. The subcommand alone would cover every program.
_RUNS_WHAT_FOLLOWS = frozenset({"run", "exec", "x", "dlx", "eval", "shell", "debug"})


#: Programs whose ``run`` or ``exec`` is followed by the place a command runs
#: in (a container, a pod, an environment, a toolchain) and then the command.
#: "Don't ask again" covers the exact line only.
_RUNS_ELSEWHERE = frozenset({"docker", "kubectl", "conda", "rustup"})


#: Programs whose first word is the tool to run: ``npx tsc``.
_RUNS_ITS_ARGUMENT = frozenset({"npx"})


#: Programs whose words are targets of the project's own build file: ``make
#: run`` names a target called ``run``, not a program to run.
_NAMES_TARGETS = frozenset({"make", "just", "gradle", "mvn"})


def runs_anything(program: str) -> bool:
    """Whether "don't ask again" for ``program`` may cover the exact line only.

    On Windows the program is known by its bare name however it is written
    (``CMD.EXE``), and the programs that start another command language are
    of this kind too: ``cmd``, ``wsl``, ``winpty``, ``start``.
    """
    if not on_windows():
        return program in _NO_PREFIX_PROGRAMS
    name = program_name(program)
    return name in _NO_PREFIX_PROGRAMS or name in FOREIGN_SHELLS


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


#: A command that names where the sign-ins are stored, with no sandbox to keep
#: it from reading them. The file tools refuse those places in every mode; a
#: command is the person's to allow, each time.
NAMES_SIGN_INS = "names-sign-ins"


#: A command line, or text typed into a background command, that holds a
#: character a terminal does not draw as written (a carriage return, an escape
#: character): what a person is shown of it could be less than what runs. A
#: command is refused, since a shell can produce the character from an escape.
#: Typed text has no such way, so it is the person's to allow, each time.
HIDES_TEXT = "hides-text"


#: A file tool's change to a file that decides what is run later: a git hook
#: or git's configuration, a project's settings. It takes effect when nobody is
#: looking, so no mode answers for the person: they are asked, unless a rule
#: of theirs already answers.
RUNS_LATER = "decides-what-runs"


_EVERY_TIME = frozenset(
    {DISCARDS_WORK, UNCONFINED_PROGRAM, RUNS_OUTSIDE, NAMES_SIGN_INS, HIDES_TEXT, RUNS_LATER}
)


#: The kind of a call that starts a language server in the project: a program
#: that may run the project's own build scripts. It asks in every mode but auto,
#: plan mode included, since what it gives back is reading.
KIND_SERVER = "server.start"


#: A picture, a clip of speech or a video made by a media model: it is billed
#: to the person's account, and what it is made from is sent to the provider.
KIND_MEDIA = "media.generate"


#: A note kept for the person and not for one project: it is listed at the
#: start of every later session, wherever that session is. The person is asked
#: in every mode but the one that takes the questions away.
KIND_NOTE = "memory.user"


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
    #: What a ``PreToolUse`` hook said about this call, and why: ``allow`` or
    #: ``ask``. Found under the arguments the hook saw, before the engine
    #: settled them, so the answer follows the call.
    hooked: tuple[str, str] | None = None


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
    #: How long the call waited before it ran, for the person's answer or for the look
    #: automatic mode takes. It is not part of how long the call took.
    waited_ms: float = 0.0
    #: What the person was shown the call would run, when that is not in its
    #: arguments: the file of a saved workflow. The tool runs that and nothing else.
    shown: str | None = None


def _rule_text(match: Any) -> str:
    rule = match.rule
    return f"{rule.tool}({rule.specifier})" if rule.specifier else str(rule.tool)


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
