# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session shows, and the host it shows it to.

A :class:`~locus_code.engine.session.Session` knows nothing about wires. It
reports what happens as the plain objects here and asks its questions through
a :class:`Host`. The Agent Client Protocol adapter is one host; the headless
runner is another; a test is a third.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Mode = Literal["default", "accept-edits", "plan", "auto"]

#: The modes, in the order a client cycles through them.
MODES: tuple[tuple[str, str, str], ...] = (
    ("default", "Ask before changes", "Reads run. Edits and commands ask first."),
    ("accept-edits", "Accept edits", "Reads and file edits run. Commands ask first."),
    ("plan", "Plan", "Research only. Nothing is changed until the plan is approved."),
    (
        "auto",
        "Auto",
        "Everything runs, unless a deny rule, the safety floor or the check on this mode holds it.",
    ),
)

MODE_IDS: frozenset[str] = frozenset(m[0] for m in MODES)

#: A fifth mode, offered only where the person turned it on themselves: with
#: the launch flag, or in their own settings file. It is not in ``MODES``, so
#: nothing offers it or accepts it by accident.
BYPASS = "bypass"
BYPASS_MODE: tuple[str, str, str] = (
    BYPASS,
    "Bypass permissions",
    "Nothing asks first. The never-run list, your deny and ask rules and your hooks still apply.",
)

ToolStatus = Literal["pending", "in_progress", "completed", "failed"]

#: The Agent Client Protocol's tool kinds.
ToolKind = Literal[
    "read", "edit", "delete", "move", "search", "execute", "think", "fetch", "switch_mode", "other"
]

Severity = Literal["info", "warning", "error"]


@dataclass
class Diff:
    """One file change. ``old`` is ``None`` for a file that did not exist."""

    path: str
    old: str | None
    new: str


@dataclass
class ToolView:
    """A tool call as a person sees it."""

    id: str
    tool: str
    title: str
    kind: ToolKind = "other"
    status: ToolStatus = "pending"
    raw_input: dict[str, Any] = field(default_factory=dict)
    #: Absolute paths the call touches, for "follow along" in an editor.
    locations: list[str] = field(default_factory=list)
    #: The output shown under the call, already capped.
    text: str | None = None
    diffs: list[Diff] = field(default_factory=list)
    #: One line for the result row: ``Read 120 lines``, ``exit 1 · 2.3s``.
    summary: str | None = None
    #: Set on a call made by a subagent: the ``task`` call it belongs to.
    parent_id: str | None = None
    agent: str | None = None
    duration_ms: float | None = None
    #: The tool ran and reported a failure the model can read.
    is_error: bool = False
    #: ``text`` is what a command has printed so far: it is still running.
    live: bool = False


@dataclass
class PermissionOption:
    """One answer a person can give to a permission request."""

    id: str
    kind: Literal["allow_once", "allow_always", "reject_once", "reject_always"]
    name: str


@dataclass
class PermissionRequest:
    """A call that needs a person's decision before it runs."""

    view: ToolView
    options: list[PermissionOption]
    #: Why it is being asked: ``runs a command``, ``changes a file``.
    reason: str = ""
    #: The rule that an "always" answer would add, when there is one.
    rule: str | None = None


@dataclass
class PermissionReply:
    """The person's answer. ``option`` is ``None`` when they dismissed it."""

    option: str | None
    feedback: str | None = None


@dataclass
class PlanItem:
    """One entry of the agent's task list."""

    content: str
    status: Literal["pending", "in_progress", "completed"] = "pending"
    priority: Literal["high", "medium", "low"] = "medium"


@dataclass
class Tokens:
    """Token counts, as a session total or for one turn."""

    input: int = 0
    output: int = 0
    cached: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output

    def add(self, other: Tokens) -> None:
        self.input += other.input
        self.output += other.output
        self.cached += other.cached

    def as_dict(self) -> dict[str, int]:
        return {
            "input": self.input,
            "output": self.output,
            "cached": self.cached,
            "total": self.total,
        }


@dataclass
class UsageView:
    """Where the session stands: context in use, window, cost, totals."""

    used: int
    size: int | None
    cost_usd: float | None
    tokens: Tokens


@dataclass
class CommandInfo:
    """A command the engine runs when a prompt starts with ``/<name>``."""

    name: str
    description: str
    hint: str | None = None


@dataclass
class Question:
    """A question the agent asks the person, with suggested answers."""

    question: str
    header: str = ""
    multi_select: bool = False
    options: list[dict[str, str]] = field(default_factory=list)
    #: What is typed in answer is a secret: a host does not echo it, and does
    #: not keep it in a log or a transcript. Asked only of a host that says
    #: it can (``can_secret``).
    secret: bool = False

    def as_dict(self) -> dict[str, Any]:
        asked: dict[str, Any] = {
            "question": self.question,
            "header": self.header,
            "multiSelect": self.multi_select,
            "options": self.options,
        }
        if self.secret:
            asked["secret"] = True
        return asked


@dataclass
class TurnResult:
    """How a turn ended."""

    stop_reason: Literal["end_turn", "cancelled", "max_tokens", "max_turn_requests", "refusal"]
    tokens: Tokens = field(default_factory=Tokens)
    error: str | None = None
    #: The last message the agent wrote, for a caller that wants only the answer.
    text: str = ""
    #: The answer as a value that matches the caller's JSON Schema, when the
    #: session was given one and the agent delivered it (``has_output``).
    output: Any = None
    has_output: bool = False
    #: Whether the session's goal was met when the turn ended, and why the
    #: check said so; ``None`` when no goal was checked.
    goal_met: bool | None = None
    goal_reason: str = ""


class Host(Protocol):
    """Where a session reports and whom it asks. Every method is awaited."""

    #: Whether :meth:`ask` reaches a person. When false the agent is not given
    #: the ``ask_user`` tool.
    can_ask: bool
    #: Whether :meth:`permission` reaches a person. When false a call that
    #: would ask is refused instead.
    can_approve: bool
    #: Whether :meth:`wake` gets a turn started. When false nothing is
    #: scheduled and a session works only when it is sent a message.
    can_wake: bool
    #: Whether a person watches the calls as they run. When true a command's
    #: output is reported while the command runs, not only when it ends.
    follows: bool

    async def agent_text(self, text: str, message_id: str) -> None: ...

    async def agent_thought(self, text: str, message_id: str) -> None: ...

    async def user_text(self, text: str, message_id: str) -> None: ...

    async def tool(self, view: ToolView, *, started: bool) -> None: ...

    async def plan(self, items: list[PlanItem]) -> None: ...

    async def usage(self, usage: UsageView) -> None: ...

    async def mode(self, mode: str) -> None: ...

    async def model(self, model: str) -> None: ...

    async def commands(self, commands: list[CommandInfo]) -> None: ...

    async def info(self, title: str, updated_at: str) -> None: ...

    async def notice(self, severity: Severity, title: str, description: str = "") -> None: ...

    async def permission(self, request: PermissionRequest) -> PermissionReply: ...

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        """The person's answers, one for each question in order, or ``None`` if dismissed."""
        ...

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        """Ask for a turn nobody typed: the host answers by prompting with ``wake_id``.

        ``withdrawn`` takes back a wake that was asked for and not started.
        """
        ...

    async def moved(self, cwd: str) -> None:
        """The session works in another folder from now on (a worktree, or back)."""
        ...

    async def suggest(self, text: str) -> None:
        """A guess at the person's next message, for the empty prompt until the next turn."""
        ...

    async def typed(self) -> list[str]:
        """What the person typed while the agent worked, oldest first.

        The messages are taken from them: the host shows each as sent, and
        does not send it again.
        """
        ...


class NullHost:
    """A host that shows nothing and approves nothing. A base for real ones."""

    can_ask = False
    can_approve = False
    can_wake = False
    follows = False

    async def agent_text(self, text: str, message_id: str) -> None:
        return None

    async def agent_thought(self, text: str, message_id: str) -> None:
        return None

    async def user_text(self, text: str, message_id: str) -> None:
        return None

    async def tool(self, view: ToolView, *, started: bool) -> None:
        return None

    async def plan(self, items: list[PlanItem]) -> None:
        return None

    async def usage(self, usage: UsageView) -> None:
        return None

    async def mode(self, mode: str) -> None:
        return None

    async def model(self, model: str) -> None:
        return None

    async def commands(self, commands: list[CommandInfo]) -> None:
        return None

    async def info(self, title: str, updated_at: str) -> None:
        return None

    async def notice(self, severity: Severity, title: str, description: str = "") -> None:
        return None

    async def permission(self, request: PermissionRequest) -> PermissionReply:
        return PermissionReply(option=None)

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        return None

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        return None

    async def moved(self, cwd: str) -> None:
        return None

    async def suggest(self, text: str) -> None:
        return None

    async def typed(self) -> list[str]:
        return []
