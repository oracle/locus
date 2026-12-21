# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session: one conversation with the agent, in one project directory.

The session owns the SDK :class:`~locus.agent.Agent`, the coding harness, the
permission gate and the files on disk. It turns the agent's event stream into
what a person sees, reported to a :class:`~locus_code.engine.views.Host`, and
it knows nothing about the wire the host speaks.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
import os
import shutil
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from locus.agent import Agent
from locus.agent.tasks import TaskRegistry
from locus.control import AuditTrail
from locus.harness import (
    DEFAULT_TOOLS,
    KIND_EXEC,
    KIND_READ,
    PATCH_TOOLS,
    HarnessConfig,
    build_harness,
)
from locus.memory.backends import FileCheckpointer
from locus.tools.decorator import Tool
from locus.tools.structured_output import StructuredOutputTool

from locus_code import __version__
from locus_code.engine import advisor as advisor_mod
from locus_code.engine import (
    answercheck,
    autocheck,
    background,
    codemode,
    confine,
    connections,
    dropped,
    extras,
    knowledge,
    live,
    mcpres,
    media,
    mediasign,
    models,
    pictures,
    render,
    typed,
    websearch,
    zoom,
)
from locus_code.engine import browser as browser_mod
from locus_code.engine import commands as commands_mod
from locus_code.engine import effort as effort_mod
from locus_code.engine import goal as goal_mod
from locus_code.engine import keeper as keeper_mod
from locus_code.engine import ledger as ledger_mod
from locus_code.engine import login as login_mod
from locus_code.engine import lsp as lsp_mod
from locus_code.engine import memory as memory_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import rewind as rewind_mod
from locus_code.engine import sandbox as sandbox_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine import teams as teams_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import wake as wake_mod
from locus_code.engine import workflows as workflows_mod
from locus_code.engine import worktree as worktree_mod
from locus_code.engine.instructions import Instruction, git_branch, git_root, load_instructions
from locus_code.engine.permissions import (
    DISCARDS_WORK,
    IN_BACKGROUND,
    KIND_MEDIA,
    KIND_SERVER,
    UNCONFINED_PROGRAM,
    PermissionGate,
    rules_from_settings,
)
from locus_code.engine.settings import Settings, accept_bypass, bypass_accepted, load_settings
from locus_code.engine.store import SessionMeta, SessionStore, new_session_id, now_iso
from locus_code.engine.views import (
    BYPASS,
    MODE_IDS,
    CommandInfo,
    Diff,
    Host,
    PermissionReply,
    PermissionRequest,
    PlanItem,
    Question,
    Tokens,
    ToolView,
    TurnResult,
    UsageView,
)
from locus_code.engine.workspace import (
    CALL,
    Call,
    FileIndex,
    Workspace,
    command_environment,
    describe,
)

log = logging.getLogger("locus_code.session")

#: Model calls a single turn may make. High on purpose: a real task is long,
#: and the person can stop it at any time.
MAX_ITERATIONS = 250

#: How long a turn gets to end by itself after "stop" before it is cut off.
STOP_GRACE_SECONDS = 2.0

ATTACH_MAX_CHARS = 60_000
TITLE_MAX_CHARS = 120
#: Calls in a row that repeat an earlier call of the turn and return the same
#: thing, after which the turn is stopped. The SDK stops a step repeated back
#: to back and a cycle of up to three; a model going round a longer cycle of
#: reads learns nothing either, and would spend the whole step budget on it.
REPEATS_BEFORE_STOP = 16
#: How many questions may wait for the person at once without the agent waiting.
QUESTIONS_WAITING = 3
#: Tools whose repeats are waiting, not looping.
WAITING_TOOLS = frozenset({"bash_output", "write_stdin", "todo_read", "todo_write", "task"})
#: How many times a Stop hook may send the model back to work in one turn.
STOP_HOOK_ROUNDS = 3
_TOO_MANY_PICTURES = f"a message carries at most {pictures.MAX_PER_MESSAGE} pictures"
SHELL_TIMEOUT_SECONDS = 120.0
#: How often an idle session looks whether a background command has exited.
WATCH_SECONDS = 1.0
#: Tools that answer for the session's own folder: a subagent in a worktree of
#: its own is not given them.
FOLDER_BOUND = ("lsp", zoom.NAME)
#: The most of one background subagent's report the next turn is told.
REPORT_NOTE_CHARS = 20_000
SHELL_NOTE_CHARS = 8_000
#: A rough size of a token, and the share of the context window one message
#: may take. A message beyond it is refused, not sent.
CHARS_PER_TOKEN = 4
MAX_PROMPT_SHARE = 0.75

#: Commands only a person runs: a scheduled prompt that names one is not sent.
_PERSON_ONLY = frozenset(
    {
        "artifacts",
        "effort",
        "export",
        "fork",
        "goal",
        "login",
        "logout",
        "loop",
        "memory",
        "rename",
        "rewind",
        "sandbox",
        "tasks",
        "trust",
    }
)

_STOP_REASONS = {
    "complete": "end_turn",
    "cancelled": "cancelled",
    "max_iterations": "max_turn_requests",
    "context_exhausted": "max_tokens",
    "time_budget": "max_turn_requests",
    "cost_budget": "max_turn_requests",
    "error": "end_turn",
}

_STOP_NOTICES = {
    "max_iterations": (
        "Stopped at the step limit",
        "The turn reached its limit of model calls. Say “continue” to keep going.",
    ),
    "context_exhausted": (
        "Out of context",
        "The conversation no longer fits the model's context window. Run /compact, or start "
        "a new session.",
    ),
    "time_budget": ("Stopped at the time limit", ""),
    "cost_budget": ("Stopped at the cost limit", ""),
}


BYPASS_WARNING = (
    "Every command, edit and tool call now runs without asking you first. Only the never-run "
    "list, your deny and ask rules and your hooks still stop a call. Shift+Tab leaves the mode."
)

BYPASS_QUESTION = (
    "Turn on the bypass-permissions mode? Every command, edit and tool call then runs without "
    "asking you first. Only the never-run list, your deny and ask rules and your hooks still "
    "stop a call. A mistake, or a file written to mislead the agent, can delete or send away "
    "things before you see it. Use it where that is cheap: a throwaway folder, a container, a "
    "machine without secrets."
)


def _is_administrator() -> bool:
    geteuid = getattr(os, "geteuid", None)
    return bool(geteuid is not None and geteuid() == 0)


def _harness_wrap(
    gate: PermissionGate, box: sandbox_mod.Sandbox | None = None
) -> Callable[[Any, Any], Any]:
    """The ``wrap`` of a harness: each tool behind ``gate``.

    A command also takes a description in plain words, which titles its row:
    the person watching should not have to read the command to follow along.
    With the sandbox ``box`` on, it can also ask to run outside it, and a
    command the sandbox stopped is told so in its result.
    """

    def wrap(tool: Any, spec: Any) -> Any:
        if tool.name == "bash":
            added: tuple[tools_mod.Extra, ...] = (tools_mod.EXPLAINED,)
            if box is None:
                tool = tools_mod.extend(tool, added)
            else:
                if box.on and box.policy.allow_unsandboxed:
                    added = (*added, tools_mod.UNSANDBOXED)
                tool = tools_mod.extend(
                    tool, added, around=_shell_call(box), after=_stopped_by(box)
                )
        return gate.wrap(tool, spec)

    return wrap


#: Between a subagent's model name and the effort level its agent file names.
#: No model name holds it, and it never leaves the engine.
_EFFORT_MARK = "\x00effort="


def _effort_named(given: str | None) -> str:
    """The effort level a run was started with: the flag, then the environment; ``""`` for none."""
    for named in (given, os.environ.get("LOCUS_CODE_EFFORT")):
        level = effort_mod.word(named)
        if level in effort_mod.LEVELS:
            return str(level)
    return ""


def _managed_or_nothing(settings: Settings) -> None:
    """Refuse to start under an administrator's file that cannot be read."""
    why = settings_mod.unmanaged(settings)
    if why is not None:
        raise ValueError(why)


def _shell_call(
    box: sandbox_mod.Sandbox,
) -> Callable[[dict[str, Any]], contextlib.AbstractContextManager[Any]]:
    """The context one ``bash`` call runs in: whether it leaves the sandbox.

    The gate has put a call that asks to run outside to the person before it
    gets here.
    """

    @contextlib.contextmanager
    def around(values: dict[str, Any]) -> Any:
        outside = box.policy.allow_unsandboxed and sandbox_mod.asks_outside(values)
        token = CALL.set(Call(outside=outside))
        try:
            yield
        finally:
            CALL.reset(token)

    return around


def _stopped_by(box: sandbox_mod.Sandbox) -> Callable[[dict[str, Any], Any], Any]:
    """Adds, to the result of a command that failed, what the sandbox stopped."""

    def after(values: dict[str, Any], result: Any) -> Any:
        call = CALL.get()
        wrapped = call.wrapped if call is not None else None
        if wrapped is None or not isinstance(result, str):
            return result
        status, _, output = result.partition("\n")
        code: int | None
        if status.startswith("exit "):
            try:
                code = int(status[5:].strip())
            except ValueError:
                return result
        elif status.startswith("timed out"):
            code = None
        else:
            return result
        note = box.explain(output, wrapped, exit_code=code)
        return f"{result}\n{note}" if note else result

    return after


def _edit_tools(edit_format: str) -> tuple[str, ...]:
    """The harness tools for a model, by how it edits files.

    Every model gets the replace family (``edit``, ``multi_edit``, ``write``).
    A model whose profile says it writes patches gets ``apply_patch`` as well,
    not instead: a patch is the compact way to make many changes and the only
    tool that deletes a file, but a model that gets one line prefix wrong has
    no other way to finish the edit when the patch tool is all it has.

    ``LOCUS_CODE_EDIT_TOOLS`` overrides the choice, for comparing them:
    ``patch`` (``apply_patch`` alone), ``replace`` or ``both``.
    """
    both = (*DEFAULT_TOOLS, *(name for name in PATCH_TOOLS if name not in DEFAULT_TOOLS))
    choice = os.environ.get("LOCUS_CODE_EDIT_TOOLS", "").strip().lower()
    if choice == "replace":
        return tuple(DEFAULT_TOOLS)
    if choice == "patch":
        return tuple(PATCH_TOOLS)
    if choice == "both":
        return both
    return both if edit_format == "apply_patch" else tuple(DEFAULT_TOOLS)


@dataclass
class _Turn:
    """What a running turn has shown so far."""

    number: int
    message_no: int = 0
    #: Text streamed during the current model call.
    streamed: str = ""
    thought: str = ""
    views: dict[str, ToolView] = field(default_factory=dict)
    running: set[str] = field(default_factory=set)
    #: Calls whose command was stopped because the person interrupted the turn.
    interrupted: set[str] = field(default_factory=set)
    tokens: Tokens = field(default_factory=Tokens)
    last_text: str = ""
    stop: str = "end_turn"
    error: str | None = None
    #: Calls the agent itself made this turn, each with what it returned.
    learned: set[str] = field(default_factory=set)
    #: How many calls in a row repeated one of those and got the same result.
    idle: int = 0
    #: The turn was stopped because of them.
    looped: bool = False
    #: The answer in the shape the caller asked for, once the agent delivered it.
    output: Any = None
    has_output: bool = False
    #: The last check of the session's goal in this turn, and how many sent the agent on.
    goal: goal_mod.Verdict | None = None
    goal_checks: int = 0
    #: The agent's own calls of this turn, each with what it returned, as the
    #: check of the answer reads them; and the answer that check has already seen.
    evidence: list[str] = field(default_factory=list)
    checked: str = ""

    @property
    def message_id(self) -> str:
        return f"t{self.number}-m{self.message_no}"


def _as_arguments(schema: dict[str, Any]) -> dict[str, Any]:
    """``schema`` as it can be the parameters of a tool.

    The SDK passes a call's arguments as keywords next to a ``ctx`` of its own,
    so an answer with a property of that name cannot be called. Such a schema
    goes inside a ``value`` property, and the value is taken out again.
    """
    if schema.get("type") != "object" or "ctx" not in (schema.get("properties") or {}):
        return schema
    inner = {k: v for k, v in schema.items() if k not in ("$defs", "definitions")}
    boxed: dict[str, Any] = {
        "type": "object",
        "properties": {"value": inner},
        "required": ["value"],
        "additionalProperties": False,
    }
    for key in ("$defs", "definitions"):
        if key in schema:
            boxed[key] = schema[key]
    return boxed


class _Attended:
    """The host, with every question answered "no" once the turn is stopped."""

    def __init__(self, host: Host, stopped: asyncio.Event) -> None:
        self._host = host
        self._stopped = stopped

    def __getattr__(self, name: str) -> Any:
        return getattr(self._host, name)

    async def _race(self, question: Any, dismissed: Any) -> Any:
        if self._stopped.is_set():
            question.close()
            return dismissed
        asking = asyncio.ensure_future(question)
        stopping = asyncio.ensure_future(self._stopped.wait())
        try:
            await asyncio.wait({asking, stopping}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopping.cancel()
        if asking.done():
            return asking.result()
        asking.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asking
        return dismissed

    async def permission(self, request: PermissionRequest) -> PermissionReply:
        if IN_BACKGROUND.get():
            # A background subagent is not part of the turn that was stopped.
            return await self._host.permission(request)
        reply: PermissionReply = await self._race(
            self._host.permission(request), PermissionReply(option=None)
        )
        return reply

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        answers: list[str] | None = await self._race(self._host.ask(tool_call_id, questions), None)
        return answers


class _HostPrompter:
    """The sign-in's questions, asked of the person through the session's host."""

    def __init__(self, host: Host) -> None:
        self._host = host

    async def _ask(self, question: Question, options: list[login_mod.Option]) -> str | None:
        answers = await self._host.ask("", [question])
        if not answers or not answers[0].strip():
            return None
        answer = answers[0]
        for option in options:
            if option.label == answer.strip():
                return option.value or option.label
        return answer

    @staticmethod
    def _shown(options: list[login_mod.Option]) -> list[dict[str, str]]:
        return [{"label": o.label, "description": o.description} for o in options]

    async def choose(
        self, question: str, options: list[login_mod.Option], *, header: str = ""
    ) -> str | None:
        return await self._ask(Question(question, header, False, self._shown(options)), options)

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[login_mod.Option] | None = None,
    ) -> str | None:
        offered = options or []
        return await self._ask(
            Question(question, header, False, self._shown(offered), secret=secret), offered
        )

    async def say(self, text: str, *, problem: bool = False) -> None:
        await self._host.notice("warning" if problem else "info", text)


class Session:
    """One conversation. Build with :meth:`create` or :meth:`open`."""

    def __init__(
        self,
        *,
        cwd: Path,
        host: Host,
        store: SessionStore,
        meta: SessionMeta,
        settings: Settings,
    ) -> None:
        self.cwd = cwd
        self.id = store.session_id
        self.store = store
        self.meta = meta
        self.settings = settings
        self._stopped = asyncio.Event()
        #: A stop cut the turn's task and nothing has answered for it yet.
        self._cut = False
        self._raw_host = host
        self.host: Host = cast("Host", _Attended(host, self._stopped))
        self.tokens = Tokens(
            input=int(meta.tokens.get("input", 0)),
            output=int(meta.tokens.get("output", 0)),
            cached=int(meta.tokens.get("cached", 0)),
        )
        self.cost_usd: float | None = meta.cost_usd
        self.context_used = meta.context_used
        self.instructions: list[Instruction] = []
        self.problems: list[str] = list(settings.problems)
        self.commands: dict[str, commands_mod.Command] = {}
        self._files = FileIndex(cwd)
        self._turn: _Turn | None = None
        self._turn_task: asyncio.Task[Any] | None = None
        self._busy = False
        self._shells_running = 0
        #: What the next turn is told besides the person's words: the commands
        #: they ran themselves, and that they cut the last turn short.
        self._next_notes: list[str] = []
        self._model_info: models.ModelInfo | None = None
        self._mcp_tools: list[Any] = []
        self._mcp_clients: list[Any] = []
        #: The connected MCP servers that publish something to read.
        self._mcp_resources: list[str] = []
        #: The browser the agent drives, made with the first agent and kept.
        self.browser: browser_mod.Browser | None = None
        self._browser_made = False
        #: The notes kept between sessions, and their list as this session
        #: started with it (``None`` while memory is off).
        self.memory: memory_mod.Memory | None = None
        self._memory_index: str | None = None
        #: The pass that keeps notes without being asked: the model that looks,
        #: and how far into the conversation and its turns it has looked.
        self._keeper: keeper_mod.Keeper | None = None
        self._kept_at = 0
        self._kept_turn = meta.turns
        self._keeping: asyncio.Task[Any] | None = None
        self._background: set[asyncio.Task[Any]] = set()
        #: The subagents working in the background, and the conversation of
        #: every subagent this session started, kept when the agent is rebuilt.
        self.jobs = background.Jobs(on_usage=self._background_usage, on_done=self._background_done)
        self._task_registry = TaskRegistry()
        #: What the file tools changed in each turn, so a turn can be undone,
        #: and the conversation as it was before each turn.
        self.journal = rewind_mod.Journal(store.dir / "rewind")
        self._snapshots = FileCheckpointer(self.journal.states_dir)
        #: The language servers of the session, found once and started on first use.
        self.servers: lsp_mod.Servers | None = None
        self._servers_found = False
        self._shell_watch: background.ShellWatch | None = None
        self._watcher: asyncio.Task[Any] | None = None
        #: Loops, scheduled prompts, and the turns the client is asked to start.
        self.waker = wake_mod.Waker(send=self._send_wake, say=self._tell, keep=self._keep_schedules)
        #: The schedules taken up again when the session was reopened.
        self._schedules_back: list[wake_mod.Entry] = []
        #: The JSON Schema the answer of every turn has to match, when the
        #: caller asked for one, and the tool the answer is delivered through.
        self._output_schema: dict[str, Any] | None = None
        self.output: StructuredOutputTool | None = None
        #: The goal the session works toward (``/goal``), and the model that checks it.
        self.goal: goal_mod.Goal | None = goal_mod.Goal(meta.goal) if meta.goal else None
        self._judge: goal_mod.Judge | None = None
        #: The second look at what automatic mode runs without asking.
        self.reviewer: autocheck.Reviewer | None = None
        #: The check of a turn's answer against what its tools returned, the
        #: checks still at work, and the one of the latest turn.
        self.checker: answercheck.Checker | None = None
        self._checks: set[asyncio.Task[answercheck.Finding | None]] = set()
        self._last_check: asyncio.Task[answercheck.Finding | None] | None = None
        self.skills: list[Any] = []
        #: The skill files as they were when the skills were last read.
        self._skills_seen: tuple[tuple[str, int], ...] = ()
        #: The settings-file hooks, for the events only a session can fire.
        self._hooks: Any = None
        self._stop_check: Any = None
        #: Whether the person named the model: a conversation that has not
        #: started follows the folder's settings once they are trusted.
        self._model_named = False
        #: What the person has to hear about the state the session opened in.
        self._opening: list[tuple[str, str]] = []
        #: The run was started asking for the bypass-permissions mode.
        self._bypass_asked = False
        self._unsaved_told = False
        #: Set when the session moved to another folder in the middle of a turn:
        #: the agent is built again for that folder when the turn ends.
        self._moved = False
        #: The worktree the session works in, when it is not the main checkout.
        self.worktree: worktree_mod.Worktree | None = None
        #: The worktrees made for subagents, with the tools that work in each.
        self._isolated: list[background.Isolated] = []
        self._harness_names: tuple[str, ...] = ()
        self._subagent_pool: list[Any] = []
        #: What the session produced for the person to take away: files, the
        #: findings of a review, the sources of a piece of research.
        self.ledger = ledger_mod.Ledger(store.dir / "produced.json")
        #: The questions put to the person without waiting (``ask_user`` with
        #: ``wait`` false), and the answers the agent has not read yet.
        self._asked: dict[str, asyncio.Task[None]] = {}
        self._questions = 0
        #: The commands of the running turn whose output is shown as it comes.
        self._live = live.Following(self._workspaces, self._show_live)
        #: What the person types while the agent works, read with its next tool result.
        self._typed = typed.Typed(self._take_typed)
        #: The effort levels a model takes, where its provider said so by
        #: refusing one: ``provider:model`` to the levels.
        self._effort_learned: dict[str, tuple[str, ...]] = {}
        self._answers = background.Inbox(prompt_mod.ANSWER_NOTE)
        #: What stands in for the network of the media tools, in a test.
        self._media_transport: Any = None
        #: The tool results the agent took out of the conversation.
        self._dropped = dropped.Dropped(store.dir / "dropped.json", store.keep_result)
        #: The sandbox programs run in (``run_code``), when the machine has one,
        #: and the session's hooks as a program's calls meet them.
        self.sandbox: confine.Confined | None = None
        self._program_hooks: list[Any] = []
        # Built by _build().
        self.checkpointer: FileCheckpointer
        self.backend: Workspace
        self.gate: PermissionGate
        self.agent: Agent
        self._tool_names: list[str] = []

    # ------------------------------------------------------------ making --

    @classmethod
    async def create(
        cls,
        *,
        cwd: Path,
        host: Host,
        model: str | None = None,
        mode: str | None = None,
        settings: Settings | None = None,
        output_schema: dict[str, Any] | None = None,
        effort: str | None = None,
    ) -> Session:
        """Start a new session in ``cwd``.

        With ``output_schema`` the answer of a turn is a value that matches
        that JSON Schema: see :attr:`TurnResult.output`. ``effort`` is how
        hard the model thinks in this session, where the caller says so.
        """
        cwd = cwd.resolve()
        settings = settings or load_settings(cwd)
        _managed_or_nothing(settings)
        chosen = models.choose_model(settings, model)
        store = SessionStore(cwd, new_session_id())
        start_mode = mode if mode in MODE_IDS or mode == BYPASS else settings.default_mode
        if start_mode in settings.disabled_modes:
            start_mode = "default"
        meta = SessionMeta(
            session_id=store.session_id,
            cwd=str(cwd),
            model=chosen,
            mode="default" if start_mode == BYPASS else start_mode,
            effort=_effort_named(effort),
        )
        session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
        session._bypass_asked = mode == BYPASS
        if start_mode == BYPASS:
            session._start_in_bypass()
        session._model_named = bool(model or os.environ.get("LOCUS_CODE_MODEL"))
        session._output_schema = output_schema
        session._build()
        await session._connect()
        store.save_meta(meta)
        store.claim()
        await session._started("startup")
        return session

    @classmethod
    async def open(
        cls,
        *,
        store: SessionStore,
        host: Host,
        model: str | None = None,
        mode: str | None = None,
        settings: Settings | None = None,
        output_schema: dict[str, Any] | None = None,
        effort: str | None = None,
    ) -> Session:
        """Reopen a saved session, to continue it."""
        meta = store.load_meta()
        if meta is None:
            raise LookupError(f"no saved session {store.session_id}")
        # The level it was left at, unless this run names another.
        meta.effort = _effort_named(effort) or meta.effort
        cwd = Path(meta.cwd)
        gone = ""
        if meta.origin and not cwd.is_dir() and Path(meta.origin).is_dir():
            # It had moved into a worktree that has been removed since.
            gone, cwd = meta.cwd, Path(meta.origin)
            meta.cwd, meta.origin = meta.origin, ""
        settings = settings or load_settings(cwd)
        _managed_or_nothing(settings)
        if model:
            meta.model = models.validate(model)
        elif not meta.model:
            meta.model = models.choose_model(settings)
        if mode in MODE_IDS:
            meta.mode = str(mode)
        if meta.mode in settings.disabled_modes:
            meta.mode = "default"  # saved in a mode that has been turned off since
        # A session saved in the bypass mode goes back into it only where the
        # mode is still offered, the same as one started in it.
        bypassing = mode == BYPASS or meta.mode == BYPASS
        if meta.mode == BYPASS:
            meta.mode = "default"
        session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
        session._bypass_asked = mode == BYPASS
        if bypassing:
            session._start_in_bypass()
        session._model_named = True  # the conversation has its model
        if gone:
            session._opening.append(
                (
                    "The worktree this session worked in is gone",
                    f"{gone} no longer exists, so the session is back in {cwd}.",
                )
            )
        if session.cost_usd is None and session.tokens.total:
            # Saved before cost was kept: an estimate from its token totals.
            price = models.prices(meta.model, settings)
            if price is not None:
                session.cost_usd = models.estimate(price, session.tokens.as_dict())
        session._output_schema = output_schema
        session._build()
        await session._connect()
        if session.can_wake:
            session._schedules_back = session.waker.restore(session._saved_schedules())
        other = store.claim()
        if other is not None:
            where = f" (process {other})" if other else ""
            session._opening.append(
                (
                    "This session is open in another Locus Code",
                    f"It is running there{where}. Both write the same history and neither "
                    "sees what the other does. Close one of them, or start a new session "
                    "here with /clear.",
                )
            )
        if meta.turns and not await session._remembers():
            session._opening.append(
                (
                    "The model no longer has this conversation",
                    "Its saved state is missing or cannot be read, so what is shown is a "
                    "record only. The next message starts from here: say again what matters.",
                )
            )
        await session._started("resume")
        return session

    async def _remembers(self) -> bool:
        """Whether the model's own copy of the conversation is still there."""
        try:
            state = await self.agent.get_state(self.id)
        except Exception:
            return False
        return state is not None and bool(state.messages)

    async def _started(self, source: str) -> None:
        """Fire the ``SessionStart`` hooks; what they print is context for the first turn."""
        context = await self._lifecycle("SessionStart", {"source": source})
        if context:
            self._next_notes.append(f"A SessionStart hook added this context:\n{context}")

    async def _lifecycle(self, event: str, payload: dict[str, Any]) -> str:
        """Run the hooks of a session-level event. Returns the context they add."""
        hooks = self._hooks
        if hooks is None:
            return ""
        try:
            outcome = await hooks.arun(event, payload, session_id=self.id)
        except Exception as exc:
            log.info("%s hook failed: %s", event, exc)
            return ""
        return str(getattr(outcome, "additional_context", "") or "").strip()

    def _open_trail(self) -> AuditTrail:
        """The session's audit log, continued; a log that cannot be read is kept aside."""
        path = self.store.audit_path
        try:
            return AuditTrail(path=path)
        except Exception as exc:
            kept = self.store.set_aside(path)
            why = _error_text(exc)
            if kept is None:
                self.problems.append(
                    f"The audit log cannot be read ({why}) and could not be moved aside: "
                    "this session's permission decisions are not being recorded."
                )
                return AuditTrail()
            self.problems.append(
                f"The audit log could not be read ({why}). It is kept as {kept.name} and a "
                "new log was started: the earlier decisions no longer verify."
            )
            return AuditTrail(path=path)

    async def _connect(self) -> None:
        """Connect the configured MCP servers and give the agent their tools."""
        await extras.close_mcp(self._mcp_clients)
        self._mcp_tools, self._mcp_clients = await extras.connect_mcp(
            self.settings, self.gate, self.problems
        )
        self._mcp_resources = await mcpres.offering(self._mcp_clients)
        if self._mcp_tools or self._mcp_resources:
            self._build()

    def _on_hook_run(self, run: Any) -> None:
        """A hook ran. Say so when it refused something or failed."""
        error = getattr(run, "error", None)
        decision = getattr(run, "decision", None)
        if not error and decision not in ("block", "deny"):
            return
        title = f"Hook failed ({run.event})" if error else f"A hook blocked this ({run.event})"
        detail = str(error or getattr(run, "reason", "") or "")[:400]
        with contextlib.suppress(RuntimeError):
            task = asyncio.get_running_loop().create_task(
                self.host.notice("warning", title, detail)
            )
            self._background.add(task)
            task.add_done_callback(self._background.discard)

    def _box(self) -> None:
        """The sandbox for shell commands, as the settings have it now."""
        policy = sandbox_mod.Policy.from_settings(self.settings.sandbox or None)
        if not hasattr(self, "shellbox"):
            self.shellbox = sandbox_mod.Sandbox(policy)
        elif policy != self.shellbox.policy:
            # Also puts it back on or off as the settings say: a choice made
            # with /sandbox holds until the settings change.
            self.shellbox.replace(policy)
        said = [f"sandbox settings: {problem}" for problem in policy.problems]
        if self.shellbox.wanted and not self.shellbox.on:
            said.append(self.shellbox.describe(self.cwd))
        self.problems.extend(p for p in said if p not in self.problems)
        self.backend.box = self.shellbox
        self.gate.box = self.shellbox

    def _review(self) -> None:
        """The second look at what automatic mode runs, and the check of an answer against
        the tool results, as the settings and the model are now."""
        if self.reviewer is None:
            self.reviewer = autocheck.Reviewer(
                self.settings, self.meta.model, tell=self._tell, spent=self.count_usage
            )
        else:
            self.reviewer.configure(self.settings, self.meta.model)
        self.gate.reviewer = self.reviewer
        if self.meta.mode == "auto":
            self.reviewer.warm()
        if self.checker is None:
            self.checker = answercheck.Checker(
                self.settings, self.meta.model, spent=self.count_usage
            )
        else:
            self.checker.configure(self.settings, self.meta.model)

    def _build(self) -> None:
        """Build the workspace, the gate, the tools and the agent."""
        settings = self.settings
        details = models.info(self.meta.model)
        model = models.build_model(
            self.meta.model,
            settings,
            effort=self.effort_wanted()[0],
            taken=self._effort_learned.get(self.meta.model),
        )
        if details.vision and not models.carries_pictures(model):
            details = replace(details, vision=False)
        self._model_info = details

        if not hasattr(self, "backend"):
            self.backend = Workspace(self.cwd, env=settings.env)
        # One entry at a time: a rule that cannot be read is reported and left
        # out, and every other rule stays in force.
        unread: list[str] = []
        rules = rules_from_settings(settings.permissions, self.cwd, unread)
        self.problems.extend(p for p in unread if p not in self.problems)
        if not hasattr(self, "gate"):
            self.store.dir.mkdir(parents=True, exist_ok=True)
            self.gate = PermissionGate(
                cwd=self.cwd,
                mode=self.meta.mode,
                rules=rules,
                host=self.host,
                trail=self._open_trail(),
                on_mode=self.set_mode,
                on_stop=self.stop_turn,
            )
        self.gate.rules = rules
        # With only the administrator's allow rules in force, an answer allows
        # one call: "don't ask again" would be a rule of the person's own.
        self.gate.lasting = not settings.managed_rules_only
        self.gate.lasting_edits = "accept-edits" not in settings.disabled_modes
        self._box()
        self._review()

        names = (*_edit_tools(details.edit_format), "fetch_tool_result")
        self._harness_names = names
        harness = build_harness(
            self.backend,
            tools=names,
            wrap=_harness_wrap(self.gate, self.shellbox),
            config=HarnessConfig(
                on_change=self._on_change,
                environment="local",
                # `read` hands a picture file to a model that can see it.
                vision=details.vision,
                # A command's output too long to show is kept whole, and
                # fetch_tool_result pages it back.
                result_store=self.store.results(),
            ),
        )
        self.gate.harness = harness
        self.harness = harness

        toolset = list(harness.tools)
        toolset.append(tools_mod.make_web_fetch(self.gate))
        toolset.append(tools_mod.make_enter_plan_mode(self))
        toolset.append(tools_mod.make_exit_plan_mode(self))
        if self._raw_host.can_ask:
            toolset.append(tools_mod.make_ask_user(self))
        problems: list[str] = []
        specs = tools_mod.subagent_specs(
            self.cwd, problems, trusted=settings.trusted, withheld=settings.withheld
        )
        self.problems.extend(problems)
        # What the task tools are given: an agent file's own effort level rides on the model name.
        wired = [self._wired(spec) for spec in specs]
        # Filled once every tool is made: a subagent chooses from the same
        # tools as the agent the person talks to, knowledge and servers included.
        subagent_pool: list[Any] = []
        child_options = {"context_window": models.working_window(details)}
        waiting_task = tools_mod.make_task(
            specs=wired,
            pool=lambda: subagent_pool,
            model=model,
            resolve_model=self._child_model,
            agent_kwargs=child_options,
            registry=self._task_registry,
        )
        # A background subagent outlives the turn that starts it. A run nobody
        # attends ends with its answer, so there every subagent is waited for.
        stays = bool(getattr(self._raw_host, "interactive", False))
        toolset.append(
            background.make_task(
                waiting_task,
                self.jobs if stays else None,
                specs=wired,
                pool=lambda: subagent_pool,
                model=model,
                resolve_model=self._child_model,
                registry=self._task_registry,
                max_iterations=tools_mod.SUBAGENT_STEPS,
                default_type="general",
                agent_kwargs=child_options,
                worktrees=(
                    background.Isolation(
                        make=self._isolated_make, end=self._isolated_end, again=self._isolated_again
                    )
                    if git_root(self.cwd) is not None
                    else None
                ),
            )
        )
        toolset.append(tools_mod.make_list_agents(specs))
        if git_root(self.cwd) is not None:
            enter, leave = worktree_mod.make_tools(self)
            toolset.append(
                self.gate.guard(
                    enter,
                    kind=KIND_EXEC,
                    asset=lambda arguments: f"git worktree add {arguments.get('name') or ''}",
                )
            )
            toolset.append(
                self.gate.guard(
                    leave,
                    # Going back changes nothing; removing a worktree does.
                    kind=lambda arguments: (
                        KIND_EXEC if arguments.get("action") == "remove" else KIND_READ
                    ),
                    asset=lambda arguments: f"git worktree {arguments.get('action') or 'keep'}",
                    tags=lambda arguments: (
                        frozenset({DISCARDS_WORK})
                        if arguments.get("action") == "remove" and arguments.get("discard_changes")
                        else frozenset()
                    ),
                )
            )
        if stays:
            toolset.extend(background.make_tools(self.jobs))
        if self.can_wake:
            toolset.extend(wake_mod.make_tools(self.waker, self._tell))
        toolset.append(background.make_wait_shell(self.backend))
        if self._shell_watch is None or self._shell_watch.backend is not self.backend:
            self._shell_watch = background.ShellWatch(self.backend)
        toolset.extend(extras.on_demand(settings, self._mcp_tools))
        if self._mcp_resources:
            # What the servers publish to read, next to what they offer to call.
            lister, reader = mcpres.make_tools(
                lambda: self._mcp_clients,
                lambda: self.store.dir / "resources",
                lambda: self.sees_pictures,
            )
            toolset.append(
                self.gate.guard(
                    lister,
                    kind=KIND_READ,
                    asset=lambda a: str(a.get("server") or "every MCP server"),
                )
            )
            toolset.append(
                self.gate.guard(
                    reader,
                    kind=extras.KIND_MCP,
                    asset=lambda a: f"{a.get('server', '')}: {a.get('uri', '')}",
                )
            )
        problems = []
        self.skills = extras.load_skills(self.cwd, problems)
        self._skills_seen = extras.skills_mark(self.cwd)
        self._uses_locus = knowledge.project_uses_locus(self.cwd)
        guide = next((s.path for s in self.skills if s.name == "locus" and s.path), None)
        if any(getattr(skill, "path", None) is not None for skill in self.skills):
            source = knowledge.source_root()
            mounts = {"locus": {"source": source}} if guide is not None and source else {}
            toolset.append(tools_mod.make_skill_file(self.skills, mounts))
        self.docs = knowledge.LocusDocs(
            base_url=str(settings.docs.get("url") or knowledge.DOCS_URL),
            online=settings.docs.get("online") is not False and not knowledge.offline(),
            guide=guide,
        )
        toolset.append(tools_mod.make_locus_docs(self.docs, self.gate))
        searcher = websearch.search_model(settings, self.meta.model)
        if searcher is not None:
            toolset.append(
                tools_mod.make_web_search(
                    websearch.WebSearch(searcher, settings),
                    self.docs,
                    self.gate,
                    on_usage=lambda usage: self.count_usage(usage, searcher),
                )
            )
        if not self._browser_made:
            self.browser = browser_mod.for_session(settings, self.problems)
            self._browser_made = True
        if self.browser is not None:
            toolset.extend(
                browser_mod.make_tools(self.browser, self.gate, lambda: self.sees_pictures)
            )
        if not self._servers_found:
            found = lsp_mod.find_servers(settings)
            if found:
                environment = {**command_environment(), **settings.env}
                self.servers = lsp_mod.Servers(self.cwd, found, environment)
            self._servers_found = True
        servers = self.servers
        if servers is not None:
            toolset.append(
                self.gate.guard(
                    lsp_mod.make_tool(servers, self.cwd),
                    # Starting a server asks; a server that is running only reads.
                    kind=lambda arguments: (
                        KIND_READ
                        if servers.running(servers.language_for(str(arguments.get("path", ""))))
                        else KIND_SERVER
                    ),
                    asset=lambda arguments: str(arguments.get("path") or "the project"),
                )
            )
        consulted = advisor_mod.advisor_model(settings)
        if consulted is not None:
            toolset.append(
                advisor_mod.make_tool(
                    advisor_mod.Advisor(consulted, settings),
                    lambda usage: self.count_usage(usage, consulted),
                )
            )
        if settings.memory.get("enabled") is False:
            self.memory = self._memory_index = None
        elif self.memory is None:
            # A worktree is the same project: its notes are the repository's.
            project = worktree_mod.main_checkout(self.cwd) or git_root(self.cwd) or self.cwd
            self.memory = memory_mod.Memory(project)
            self._memory_index = self.memory.index()
        if self.memory is not None:
            toolset.extend(memory_mod.make_tools(self.memory))
        toolset.extend(ledger_mod.make_tools(self.ledger, lambda: self.cwd))
        toolset.extend(self._media_tools())
        toolset.append(
            self.gate.guard(
                dropped.make_tool(self._dropped),
                kind=KIND_READ,
                asset=lambda arguments: str(arguments.get("call_id") or "the conversation"),
            )
        )
        cuts = zoom.cutter() if details.vision else None
        if cuts is not None:
            toolset.append(
                self.gate.guard(
                    zoom.make_tool(lambda: self.cwd, lambda: self.sees_pictures, cuts),
                    kind=KIND_READ,
                    asset=lambda arguments: str(arguments.get("path") or "a picture"),
                )
            )
        self.output = (
            StructuredOutputTool(_as_arguments(self._output_schema), max_reminders=STOP_HOOK_ROUNDS)
            if self._output_schema is not None
            else None
        )
        if self.output is not None:
            toolset.append(self._output_tool(self.output))
        tools_mod.make_portable(toolset)
        held_back = (
            "advisor",
            *((self.output.name,) if self.output is not None else ()),
            *tools_mod.MAIN_ONLY,
            *browser_mod.NAMES,
            *memory_mod.NAMES,
            *ledger_mod.NAMES,
            *background.NAMES,
            *wake_mod.NAMES,
            *worktree_mod.NAMES,
        )
        subagent_pool.extend(t for t in toolset if t.name not in held_back)
        self._subagent_pool = subagent_pool
        # Made last: a program can call what a subagent could, and not itself.
        program = self._program_tool(subagent_pool)
        if program is not None:
            # A saved workflow is such a program, and may also start subagents.
            reach = [*subagent_pool, *(t for t in toolset if t.name in workflows_mod.REACHES)]
            toolset.append(program)
            toolset.append(self._workflow_tool(reach))
        self._agent_names = [spec.name for spec in specs if spec.is_subagent]
        toolset.append(
            self.gate.guard(
                teams_mod.make_tool(
                    find=lambda: teams_mod.load(self.cwd), agents=lambda: self._agent_names
                ),
                kind=KIND_READ,
                asset=lambda arguments: f"the saved team {arguments.get('name') or ''}".strip(),
            )
        )
        self._tool_names = [t.name for t in toolset]

        self.instructions = load_instructions(self.cwd)
        self.commands = commands_mod.load_commands(self.cwd)
        top = git_root(self.cwd)
        self.worktree = worktree_mod.describe(self.cwd) if top is not None else None
        system = prompt_mod.system_prompt(
            cwd=self.cwd,
            model=self.meta.model,
            branch=git_branch(self.cwd),
            is_git=top is not None,
            workspace_label=describe(self.backend),
            harness_fragment=harness.prompt_fragment,
            instructions=self.instructions,
            extra="\n\n".join(
                note
                for note in (
                    prompt_mod.skills_note(self.skills),
                    prompt_mod.browser_note(self.browser),
                    prompt_mod.LSP_NOTE.format(languages=", ".join(servers.languages))
                    if servers is not None
                    else "",
                    prompt_mod.ADVISOR_NOTE.format(model=consulted) if consulted else "",
                    prompt_mod.SCHEDULE_NOTE if self.can_wake else "",
                    prompt_mod.WORKTREE_NOTE.format(
                        path=self.worktree.path,
                        branch=self.worktree.branch or "no branch (detached)",
                        repo=self.worktree.repo,
                    )
                    if self.worktree is not None
                    else "",
                    self.output.instructions if self.output is not None else "",
                    prompt_mod.memory_note(self._memory_index),
                )
                if note
            ),
        )
        #: The instructions the agent was last built with.
        self.system_prompt = system
        if not hasattr(self, "checkpointer"):
            self.checkpointer = FileCheckpointer(self.store.checkpoints_dir)
        config: dict[str, Any] = {
            "model": model,
            "tools": toolset,
            "system_prompt": system,
            "checkpointer": self.checkpointer,
            "max_iterations": MAX_ITERATIONS,
            "context_window": models.working_window(details),
            "name": "locus-code",
        }
        cap = models.reply_cap(details)
        if cap is not None:
            config["max_tokens"] = cap
        if self.skills:
            config["plugins"] = [extras.skills_plugin(self.skills, uses_locus=self._uses_locus)]
        hooks = extras.build_hooks(
            settings,
            cwd=self.cwd,
            session_id=self.id,
            gate=self.gate,
            problems=problems,
            mode=lambda: self.meta.mode,
            on_run=self._on_hook_run,
        )
        self._hooks = hooks[0] if hooks else None
        self._program_hooks[:] = hooks
        self._stop_check = None
        # A result the agent dropped is left out of what the model is sent. What
        # the person types meanwhile comes in with the result of the next call.
        config["hooks"] = [*hooks, self._dropped, self._typed]
        if self._raw_host.can_ask:
            # An answer to a question the agent did not wait for comes in with
            # the result of its next tool call.
            config["hooks"].append(self._answers)
        if hooks and hooks[0].config.has("Stop"):
            # A Stop hook that blocks sends the model back to work.
            self._stop_check = hooks[0].verifier("Stop")
        config["final_answer_verifier"] = self._check_answer
        config["final_answer_verifier_max_replans"] = STOP_HOOK_ROUNDS
        for problem in problems:
            if problem not in self.problems:
                self.problems.append(problem)
        self.agent = Agent(**config)

    # ------------------------------------------------------------ status --

    @property
    def mode(self) -> str:
        return self.meta.mode

    @property
    def model(self) -> str:
        return self.meta.model

    @property
    def context_size(self) -> int | None:
        return self._model_info.context_window if self._model_info else None

    def usage(self) -> UsageView:
        return UsageView(
            used=self.context_used,
            size=self.context_size,
            cost_usd=self.spent,
            tokens=self.tokens,
        )

    @property
    def spent(self) -> float | None:
        """What the session has cost so far in USD; ``None`` when no price is known.

        A model with a price that has not been called yet has cost nothing,
        which is a figure; a model without one has no figure at all.
        """
        if self.cost_usd is not None:
            # Sums of small prices carry binary noise: a millionth of a dollar is enough.
            return round(self.cost_usd, 6)
        return 0.0 if models.prices(self.meta.model, self.settings) is not None else None

    @property
    def can_wake(self) -> bool:
        """Whether a turn can start without a message: the client can, and the settings allow."""
        able = bool(getattr(self._raw_host, "can_wake", False))
        return able and self.settings.wake.get("enabled") is not False

    @property
    def sees_pictures(self) -> bool:
        """Whether the session's model can be shown a picture."""
        return bool(self._model_info and self._model_info.vision)

    def status(self) -> dict[str, Any]:
        """The status object of the wire contract."""
        return {
            "model": self.meta.model,
            "mode": self.meta.mode,
            "cwd": str(self.cwd),
            "branch": git_branch(self.cwd),
            "worktree": (
                f"{self.worktree.name}, a worktree of {self.worktree.repo}"
                if self.worktree is not None
                else None
            ),
            "goal": f"{self.goal.text} ({self.goal.status()})" if self.goal is not None else None,
            "workspace": describe(self.backend),
            "sandbox": self._sandbox_line(),
            "administrator": settings_mod.managed_summary(self.settings),
            "effort": self.effort_shown(),
            "autoCheck": self.reviewer.status() if self.reviewer is not None else None,
            "answerCheck": self.checker.status() if self.checker is not None else None,
            "contextUsed": self.context_used,
            "contextSize": self.context_size,
            "vision": self.sees_pictures,
            "costUsd": self.spent,
            "tokens": self.tokens.as_dict(),
            "tools": list(self._tool_names),
            "instructions": [item.shown for item in self.instructions],
            "skills": [str(skill.name) for skill in self.skills],
            "title": self.meta.title,
            "sessionId": self.id,
            "engine": __version__,
            "problems": list(self.problems),
            "signedIn": [
                {"name": row.name, "label": row.label, "source": row.source, "detail": row.detail}
                for row in connections.status(self.settings)
            ],
        }

    def _sandbox_line(self) -> str | None:
        """The sandbox for shell commands, as one line for a person. ``None`` when off."""
        box = self.shellbox
        if not box.wanted:
            return None
        found = box.status()
        if not found["on"]:
            return f"cannot be used: {found['reason']}"
        return f"on ({found['how']}), {box.policy.network.describe()}"

    def command_infos(self) -> list[CommandInfo]:
        infos = [c.info() for c in self.commands.values()]
        infos.extend(
            (
                commands_mod.ARTIFACTS,
                commands_mod.COMPACT,
                commands_mod.EFFORT,
                commands_mod.EXPORT,
                commands_mod.FORK,
                commands_mod.LOGIN,
                commands_mod.LOGOUT,
                commands_mod.MEMORY,
                commands_mod.RENAME,
                commands_mod.REWIND,
                commands_mod.SANDBOX,
                commands_mod.TASKS,
                commands_mod.TEAM,
                commands_mod.WORKFLOW,
            )
        )
        if git_root(self.cwd) is not None:
            infos.append(commands_mod.WORKTREE)
        if self.can_wake:
            infos.append(commands_mod.LOOP)
        if goal_mod.enabled(self.settings):
            infos.append(commands_mod.GOAL)
        if self.settings.withheld:
            infos.append(commands_mod.TRUST)
        return sorted(infos, key=lambda c: c.name)

    async def announce(self) -> None:
        """Tell a newly attached host what it needs to draw its first screen."""
        await self.host.commands(self.command_infos())
        for problem in self.problems:
            await self.host.notice("warning", "Settings", problem)
        await self.tell_opening()
        if self.settings.withheld:
            await self.host.notice(
                "warning",
                "This folder's settings are partly held back",
                "The folder is not trusted yet, so these are not in force: "
                + "; ".join(self.settings.withheld)
                + ". Its deny and ask rules apply. Review the files, then run /trust.",
            )

    async def tell_opening(self) -> None:
        """Say, once, what is wrong with the state this session opened in."""
        opening, self._opening = self._opening, []
        # Not written to the record: each is true of this opening, not of the
        # conversation, and is found again the next time if it still holds.
        for title, detail in opening:
            await self.host.notice("warning", title, detail)
        back, self._schedules_back = self._schedules_back, []
        if back:
            now = self.waker.now()
            count = f"{len(back)} schedule{'s' if len(back) != 1 else ''}"
            await self.host.notice(
                "info",
                f"{count} of this session {'are' if len(back) != 1 else 'is'} back",
                "; ".join(entry.line(now) for entry in back) + ". /loop stop ends them.",
            )

    # ------------------------------------------------------------- knobs --

    async def set_mode(self, mode: str) -> None:
        if mode not in MODE_IDS and mode != BYPASS:
            raise ValueError(f"unknown mode {mode!r}")
        if mode == self.meta.mode:
            return
        if mode in self.settings.disabled_modes:
            raise ValueError(
                f"the {mode} mode is turned off by your administrator ({self.settings.managed})"
            )
        if mode == BYPASS:
            await self._confirm_bypass()
        self.meta.mode = mode
        self.gate.mode = mode
        self.store.save_meta(self.meta)
        await self.host.mode(mode)
        if mode == "auto" and self.reviewer is not None:
            self.reviewer.warm()  # its model is chosen before the first call needs it
        if mode == BYPASS:
            await self.host.notice("warning", "Bypass permissions is on", BYPASS_WARNING)

    # ---------------------------------------------------------------- media --

    def _media_tools(self) -> list[Tool]:
        """``generate_image`` and its kin, for the kinds somebody signed in can make."""
        if self.settings.media.get("enabled") is False:
            return []
        try:
            made = media.make_tools(
                lambda: self.cwd,
                mediasign.key_for(lambda: self.settings),
                lambda: self.settings.media,
                progress=self._media_progress,
                transport=self._media_transport,
            )
        except Exception as exc:
            self.problems.append(f"media: the tools could not be made: {_error_text(exc)}")
            return []
        return [
            self.gate.guard(
                self._recorded(tool),
                kind=KIND_MEDIA,
                asset=lambda arguments: str(arguments.get("path") or "generated/"),
            )
            for tool in made
        ]

    def _recorded(self, tool: Tool) -> Tool:
        """``tool``, with the file it saves recorded as something the session produced."""
        inner = tool.fn

        async def generate(**arguments: Any) -> Any:
            result = await inner(**arguments)
            saved = media.saved_path(str(result))
            if saved is not None:
                about = str(arguments.get("prompt") or arguments.get("text") or "")
                self.ledger.artifact(
                    ledger_mod.Artifact(
                        path=saved,
                        title=render.display_name(tool.name) + ": " + " ".join(about.split())[:80],
                    )
                )
            return result

        vars(generate)["__signature__"] = inspect.signature(inner)
        generate.__name__ = getattr(inner, "__name__", tool.name)
        generate.__doc__ = getattr(inner, "__doc__", None)
        return tool.model_copy(update={"fn": generate})

    async def _media_progress(self, call_id: str, text: str) -> None:
        """Show what a long media job is doing on the row of its call."""
        turn = self._turn
        view = turn.views.get(call_id) if turn is not None else None
        if view is None or view.status not in ("pending", "in_progress"):
            return
        view.summary = " ".join(str(text).split())[:80]
        await self.host.tool(view, started=False)

    # ------------------------------------------------- bypass permissions --

    @property
    def bypass_offered(self) -> bool:
        """Whether this session may be put in the bypass-permissions mode."""
        return self._bypass_refusal() is None

    def _bypass_refusal(self) -> str | None:
        """Why the bypass-permissions mode is not available here; ``None`` when it is."""
        if self.settings.disable_bypass:
            return 'a settings file turns it off ("permissions": {"disableBypass": true})'
        if _is_administrator() and os.environ.get("LOCUS_CODE_IN_SANDBOX") != "1":
            return (
                "this is the administrator account (root), where a wrong command can damage "
                "the whole machine. Inside a container made for it, set LOCUS_CODE_IN_SANDBOX=1"
            )
        if not (self.settings.allow_bypass or self._bypass_asked):
            return (
                "it is off. Turn it on for one run by starting with "
                "--dangerously-skip-permissions, or for good with "
                '"permissions": {"allowBypass": true} in ~/.locus/settings.json'
            )
        return None

    def _start_in_bypass(self) -> None:
        """Begin in the bypass-permissions mode, where that is allowed; say so either way."""
        why = self._bypass_refusal()
        if why is not None:
            self._opening.append(
                (
                    "Bypass permissions is not available",
                    f"The session is in the {self.meta.mode} mode instead: {why}.",
                )
            )
            return
        if getattr(self._raw_host, "can_ask", False) and not bypass_accepted():
            # Somebody is there to ask, and has not been asked yet.
            self._opening.append(
                (
                    "Bypass permissions is offered, and not on yet",
                    "It has to be accepted once. Press Shift+Tab until the mode reads bypass "
                    "permissions, and confirm. Until then the session asks as usual.",
                )
            )
            return
        self.meta.mode = BYPASS
        if hasattr(self, "gate"):
            self.gate.mode = BYPASS
        self._opening.append(("Bypass permissions is on", BYPASS_WARNING))

    async def _confirm_bypass(self) -> None:
        """Let the person accept the bypass-permissions mode, once. Raises when it is not theirs."""
        why = self._bypass_refusal()
        if why is not None:
            raise ValueError(f"the bypass-permissions mode is not available: {why}")
        host = self._raw_host
        if bypass_accepted() or not getattr(host, "can_ask", False):
            # Accepted before; or nobody is there to ask, and starting the run
            # with the flag was the answer.
            return
        yes = "Yes, I accept"
        picked = await _HostPrompter(host).choose(
            BYPASS_QUESTION,
            [
                login_mod.Option("No, keep asking me", "Stay in the mode the session is in."),
                login_mod.Option(yes, "Asked once on this machine, not again."),
            ],
            header="Bypass permissions",
        )
        if picked != yes:
            raise ValueError("the bypass-permissions mode was not accepted")
        accept_bypass()

    async def set_model(self, model: str) -> None:
        """Continue this conversation on another model."""
        name = models.validate(model)
        if name == self.meta.model:
            return
        previous = self.meta.model
        self.meta.model = name
        try:
            self._build()
        except Exception:
            self.meta.model = previous
            self._build()
            raise
        self.store.save_meta(self.meta)
        await self.host.model(name)
        await self.host.usage(self.usage())
        if not self.sees_pictures and await self._drop_pictures():
            await self.host.notice(
                "warning",
                f"{name} cannot see pictures",
                "The pictures sent earlier in this conversation were taken out of it: "
                "a request that carries one would be refused. Send them again after "
                "switching back to a model marked vision.",
            )

    async def _drop_pictures(self) -> int:
        """Take the person's pictures out of the saved conversation.

        A model that cannot see pictures refuses a request that carries one,
        and every request carries the whole conversation. Returns how many
        messages changed. Pictures in tool results stay: an adapter leaves
        those out by itself for a model that cannot see them.
        """
        try:
            state = await self.agent.get_state(self.id)
        except Exception:
            return 0
        if state is None:
            return 0
        changed = 0
        messages = []
        for message in state.messages:
            content = getattr(message, "content", None)
            role = str(getattr(getattr(message, "role", ""), "value", ""))
            if role == "user" and isinstance(content, str) and pictures.count(content):
                message = message.model_copy(update={"content": pictures.removed(content)})
                changed += 1
            messages.append(message)
        if changed:
            await self.checkpointer.save(
                state.model_copy(update={"messages": tuple(messages)}),
                self.id,
                metadata={"source": "pictures_removed"},
            )
        return changed

    # ------------------------------------------------------------ a turn --

    def stop_turn(self) -> None:
        """End the running turn after the current step (the person said no)."""
        if self._turn is not None:
            self.agent.cancel(thread_id=self.id)

    def cancel(self) -> None:
        """Stop the running turn now (the person pressed Esc)."""
        if self._turn is None:
            if self._shells_running:
                self.backend.interrupt()  # their own `!` command
            return
        self._stopped.set()
        self.gate.halted = True
        self.agent.cancel(thread_id=self.id)
        for place in self._isolated:
            # A subagent the agent waits for stops with the turn; one that
            # works behind it goes on.
            if not place.background:
                place.backend.interrupt()
        if self.backend.interrupt():
            # A command was killed under these calls: they did not fail, they
            # were stopped, and the row should say so.
            self._turn.interrupted |= self._turn.running
        task = self._turn_task
        if task is None or task.done():
            return
        turn = self._turn

        def cut() -> None:
            # Only while this turn is still at work. Once it has ended, the
            # same task goes on to close the turn (and the next turn has a
            # task of its own): neither is this stop's to cut.
            if self._turn is turn and not task.done():
                self._cut = True
                task.cancel()

        # Nothing running a tool means the wait is on the model: cut it now.
        # Otherwise give the killed command a moment to return its output.
        grace = STOP_GRACE_SECONDS if turn.running else 0.05
        asyncio.get_running_loop().call_later(grace, cut)

    def typed_waiting(self, count: int) -> None:
        """The host holds ``count`` messages the person typed while the agent works."""
        self._typed.waiting = max(0, count) if self._turn is not None else 0

    async def _take_typed(self) -> list[str]:
        """Take what the person typed from the host: the agent reads it now."""
        if self._turn is None or self._stopped.is_set():
            return []  # the turn is ending: the host sends them as the next one
        try:
            messages = await self._raw_host.typed()
        except Exception:
            log.debug("typed messages not taken", exc_info=True)
            return []
        kept = [m.strip()[: typed.MAX_CHARS] for m in messages if isinstance(m, str) and m.strip()]
        for message in kept:
            # In the transcript where the agent read it, not at the end of the turn.
            self.store.append("user", text=message, typed=True)
            self._heard(message)
        return kept

    def ask_later(self, call_id: str, questions: list[Question]) -> str:
        """Put ``questions`` to the person and let the agent go on. What it is told."""
        if len(self._asked) >= QUESTIONS_WAITING:
            return prompt_mod.TOO_MANY_ASKED.format(
                open=len(self._asked), names=", ".join(self._asked)
            )
        self._questions += 1
        name = f"q{self._questions}"
        self._asked[name] = asyncio.get_running_loop().create_task(
            self._await_answer(name, call_id, questions)
        )
        return prompt_mod.ASKED_LATER.format(name=name)

    async def _await_answer(self, name: str, call_id: str, questions: list[Question]) -> None:
        """Wait for the person to deal with question ``name``, and pass on what they said."""
        try:
            # Asked of the host itself: the question outlives the step, and the
            # turn, it was asked in.
            answers = await self._raw_host.ask(call_id, questions)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.debug("a question was not answered", exc_info=True)
            answers = None
        finally:
            self._asked.pop(name, None)
        lines = tools_mod.answer_lines(questions, answers) if answers is not None else None
        note = prompt_mod.answered_note(name, lines)
        self.store.append(
            "notice",
            severity="info",
            title=f"Question {name} {'answered' if lines is not None else 'dismissed'}",
            text=lines or "",
        )
        if self._turn is not None:
            # The agent is working: its next tool result carries the answer.
            self._answers.put(note)
            return
        self._next_notes.append(note)
        if lines is None or self._busy or not self.can_wake:
            return  # the next message carries it
        if self.settings.wake.get("background") is False:
            return
        await self.waker.background(
            "Going on: you answered a question", prompt_mod.ANSWER_WAKE, name
        )

    async def prompt(self, blocks: list[dict[str, Any]]) -> TurnResult:
        """Run one turn: the person's message in, the agent's work out."""
        # Decided before anything is awaited: reading an attached file gives a
        # second prompt the chance to slip in.
        if self._busy or self._turn is not None:
            raise RuntimeError("a turn is already running in this session")
        self._busy = True
        try:
            held = await self._unmanaged()
            return held or await self._prompt(blocks)
        except asyncio.CancelledError:
            if not self._stopped_outside():
                raise
            return TurnResult(stop_reason="cancelled")
        finally:
            self._no_turn()

    def _no_turn(self) -> None:
        """A prompt has ended, however it ended: nothing is running in this session.

        A turn that was left marked as running would refuse every message
        after it, and nothing the person can do would clear it.
        """
        self._busy = False
        self._turn = None
        self._turn_task = None
        self._cut = False

    def _stopped_outside(self) -> bool:
        """Whether the cancellation being handled is the person's stop.

        It cut the prompt outside the turn's own work, so the prompt ends
        as stopped and the task goes on. Any other cancellation is left
        to its owner: the engine is shutting down, or the caller gave up.
        """
        if not self._cut:
            return False
        self._cut = False
        task = asyncio.current_task()
        if task is not None:
            while task.uncancel():
                pass
        return True

    async def _unmanaged(self) -> TurnResult | None:
        """The turn that is not run: the administrator's file broke since the session began."""
        why = settings_mod.unmanaged(self.settings)
        if why is None:
            return None
        await self.host.notice("error", "The administrator's settings cannot be used", why)
        return TurnResult(stop_reason="end_turn", error=why)

    async def wake(self, wake_id: str) -> TurnResult:
        """Run the turn the client was asked to start: a schedule's round, or background news."""
        if self._busy or self._turn is not None:
            # Another turn got in first: this one is offered again when it ends.
            self.waker.defer(wake_id)
            return TurnResult(stop_reason="end_turn")
        woke = self.waker.take(wake_id)
        if woke is None:
            return TurnResult(stop_reason="end_turn")  # ended or taken back meanwhile
        self._busy = True
        try:
            held = await self._unmanaged()
            if held is not None:
                return held
            return await self._prompt([{"type": "text", "text": woke.prompt}], woke=woke)
        except asyncio.CancelledError:
            if not self._stopped_outside():
                raise
            return TurnResult(stop_reason="cancelled")
        finally:
            self._no_turn()
            if self.waker.running is woke:  # the turn ended before it began
                await self.waker.finished(woke, stopped=False, failed=False)

    async def _prompt(
        self,
        blocks: list[dict[str, Any]],
        *,
        woke: wake_mod.Wake | None = None,
        typed: str | None = None,
        announce: tuple[str, str] | None = None,
    ) -> TurnResult:
        """One turn. ``woke`` is the wake it answers, when nobody typed it; ``typed`` is
        what the person did type to set it off, when that is not the prompt itself;
        ``announce`` is a notice (title, detail) for the start of the turn."""
        text, attachments, about_pictures = await self._ingest(blocks)
        if not attachments and not pictures.without_labels(text).strip():
            # Nothing was said, or nothing but pictures that could not be sent.
            return TurnResult(stop_reason="end_turn")

        invoked = commands_mod.split_command(text)
        sent = text
        if invoked is not None and woke is not None and invoked[0] in _PERSON_ONLY:
            return await self._not_scheduled(woke, invoked[0])
        if invoked is not None:
            name, arguments = invoked
            if name == "loop":
                return await self._loop_turn(arguments, text)
            if name == "goal" and goal_mod.enabled(self.settings):
                return await self._goal_turn(arguments, text)
            if name == "compact":
                self.store.append("user", text=text)
                return await self._compact_turn(arguments)
            if name == "trust":
                return await self._trust_turn()
            if name == "rename":
                return await self._rename_turn(arguments)
            if name == "fork":
                return await self._fork_turn(arguments)
            # /memory tidy is work for the agent; the rest of /memory is not.
            tidy = (
                name == "memory" and self.memory is not None and arguments.split()[:1] == ["tidy"]
            )
            if name == "memory" and not tidy:
                return await self._memory_turn(arguments.partition(" ")[0])
            if name == "artifacts":
                return await self._artifacts_turn()
            if name == "effort":
                return await self._effort_turn(arguments)
            if name == "sandbox":
                return await self._sandbox_turn(arguments)
            if name == "export":
                return await self._export_turn(arguments)
            if name == "tasks":
                return await self._tasks_turn(arguments)
            if name == "worktree":
                return await self._worktree_turn(arguments)
            if name == "rewind":
                return await self._rewind_turn(arguments)
            if name == "login":
                return await self._login_turn(arguments)
            if name == "logout":
                return await self._logout_turn(arguments)
            staged: str | None = None
            if name in ("team", "workflow"):
                # Answered here (a list, a mistake) or made into work for the agent.
                staged = await (
                    self._team_prompt(arguments)
                    if name == "team"
                    else self._workflow_prompt(arguments)
                )
                if staged is None:
                    return TurnResult(stop_reason="end_turn")
            command = keeper_mod.TIDY_COMMAND if tidy else self.commands.get(name)
            if staged is not None:
                sent = staged
            elif command is None:
                await self.host.notice(
                    "warning",
                    f"Unknown command /{name}",
                    "Type / to see the commands.",
                )
                return TurnResult(stop_reason="end_turn")
            else:
                sent = command.expand(arguments.partition("tidy")[2] if tidy else arguments)

        notes = list(self._next_notes)
        self._next_notes.clear()
        notes.extend(self._background_notes())
        kept = len(notes)
        notes.extend(about_pictures)
        if woke is not None and woke.entry is not None:
            notes.append(prompt_mod.woke_note(woke.entry))
        if self.meta.mode == "plan":
            notes.append(prompt_mod.PLAN_MODE_NOTE)
        if self.goal is not None and announce is None:
            # A turn that does not set the goal still ends with its check.
            notes.append(goal_mod.NOTE.format(goal=self.goal.text))
        full = prompt_mod.turn_prompt(sent, attachments=attachments, notes=notes)
        too_long = self._too_long(full)
        if too_long:
            # Once in the conversation it could never be sent, and nothing
            # after it could either: compaction keeps the newest message whole.
            self._next_notes[:0] = notes[:kept]
            await self.host.notice("error", "The message is too long", too_long)
            return TurnResult(stop_reason="max_tokens", error=too_long)

        self.backend.resume()
        for place in self._isolated:
            place.backend.resume()
        turn = _Turn(number=self.meta.turns + 1)
        self._turn = turn
        self._turn_task = asyncio.current_task()
        self._stopped.clear()
        self._last_check = None
        self.gate.start_turn()
        try:
            # Inside the guarded part: writing the start of a long session takes
            # a moment, and a stop that lands in it must end the turn in order.
            await self._record_start(turn, text, woke, typed)
            if announce is not None:
                await self._tell("info", *announce)
            sending: str | None = full
            while sending is not None:
                async for event in self.agent.run(sending, thread_id=self.id, stream_tokens=True):
                    await self._on_event(event, turn)
                if self._moved:
                    await self._resettle()
                late = self._answers.take()
                if late and turn.stop == "end_turn" and not self._stopped.is_set():
                    # An answer came after the agent's last tool call: it goes
                    # on with it in the same turn.
                    await self._flush_text(turn)
                    sending = prompt_mod.LATE_ANSWER.format(messages=background.listed(late))
                    continue
                self._next_notes.extend(late)
                # With a goal set, the end of the agent's work is checked against it.
                sending = await self._goal_next(turn)
        except asyncio.CancelledError:
            if not self._stopped.is_set():
                raise
            # The turn was cut off by cancel(): that is an ending, not a failure.
            self._cut = False
            task = asyncio.current_task()
            if task is not None:
                while task.uncancel():
                    pass
            turn.stop = "cancelled"
        except Exception as exc:
            # The host is told through a notice and the turn's result; the
            # log keeps the traceback for whoever asks for it.
            log.info("turn failed: %s", exc)
            log.debug("turn failure", exc_info=True)
            turn.error = _error_text(exc)
            hint = (
                self._unsaved_hint(exc)
                or await self._effort_refused(turn.error)
                or models.sign_in_hint(self.meta.model, turn.error, self.settings)
            )
            if hint:
                turn.error = f"{hint} ({turn.error})"
        finally:
            self._turn = None
            self._turn_task = None
            self._live.stop_all()
            # What nobody read stays with the host, which sends it as the next turn.
            self._typed.waiting = 0

        cut_short = turn.streamed
        await self._flush_text(turn)
        if self._stopped.is_set() or (self.gate.halted and turn.stop == "cancelled"):
            turn.stop = "cancelled"
        if self._stopped.is_set():
            # The model's record of the turn ends where it was cut: say so, with
            # the reply it never finished, or the next turn starts from a gap.
            self._next_notes.append(prompt_mod.interrupted_note(cut_short))
        await self._settle(turn)
        if self._moved:
            # The turn ended in another folder than it began in, and not at the
            # end of the agent's work (it was stopped, or it failed).
            await self._resettle()
        if turn.looped:
            detail = (
                f"Its last {REPEATS_BEFORE_STOP} tool calls repeated earlier ones and returned "
                "the same results, so the turn was stopped. Say what to do next."
            )
            await self.host.notice("warning", "The model was going in circles", detail)
            self.store.append(
                "notice", severity="warning", title="The model was going in circles", text=detail
            )
            self._next_notes.append(prompt_mod.LOOPED_NOTE)
        if turn.error is not None:
            await self.host.notice("error", "The turn failed", turn.error)
            self.store.append("notice", severity="error", title="The turn failed", text=turn.error)
        stopped = turn.stop == "cancelled"
        self._check_later(turn)
        if woke is not None:
            await self.waker.finished(woke, stopped=stopped, failed=turn.error is not None)
        self._watch_background()
        await self.waker.release()
        with contextlib.suppress(Exception):
            await self._skills_again()
        if not stopped:
            await self._wake_for_background()
            if turn.error is None:
                self._keep_later()
        return TurnResult(
            stop_reason=turn.stop,  # type: ignore[arg-type]
            tokens=turn.tokens,
            error=turn.error,
            text=turn.last_text,
            output=turn.output,
            has_output=turn.has_output,
            goal_met=turn.goal.met if turn.goal is not None else None,
            goal_reason=turn.goal.reason if turn.goal is not None else "",
        )

    def _too_long(self, full: str) -> str | None:
        """Why ``full`` cannot be sent to the model, when it is too long for it."""
        if self._model_info is None:
            return None
        window = models.working_window(self._model_info)
        estimate = pictures.tokens(full, CHARS_PER_TOKEN)
        if estimate <= window * MAX_PROMPT_SHARE:
            return None
        return (
            f"It is about {estimate:,} tokens and {self.meta.model} holds {window:,}. "
            "Send a smaller part, or put the content in a file and ask about that file."
        )

    async def _record_start(
        self, turn: _Turn, text: str, woke: wake_mod.Wake | None, typed: str | None
    ) -> None:
        """Write the start of a turn to the record, and show what the person did not type."""
        if woke is None or woke.first:
            # The person typed it: their client has shown it already.
            said = typed if typed is not None else text
            self.store.append("user", text=said, turn=turn.number)
            self._heard(said)
            label = said
            if woke is not None:
                await self._tell("info", f"{woke.title} started", woke.detail)
        else:
            shown = "" if woke.background else text
            await self.host.notice("info", woke.title, woke.detail)
            if shown:
                await self.host.user_text(shown, f"w{turn.number}")
            self.store.append("user", text=shown, turn=turn.number, woke=woke.title)
            label = shown or woke.title
        if not self.meta.title:
            self.meta.title = _title(label)
        await self._mark_turn(turn.number, label)

    @property
    def _schedules_path(self) -> Path:
        return self.store.dir / "schedules.json"

    def _keep_schedules(self, items: list[dict[str, Any]]) -> None:
        """Keep what is scheduled with the session, so a resumed session takes it up."""
        path = self._schedules_path
        try:
            if not items:
                path.unlink(missing_ok=True)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
            tmp.replace(path)
        except OSError:
            log.debug("the schedules were not saved", exc_info=True)

    def _saved_schedules(self) -> list[Any]:
        try:
            items = json.loads(self._schedules_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return []
        return items if isinstance(items, list) else []

    def _heard(self, said: str) -> None:
        """The person typed ``said``: the check on automatic mode reads it with each call."""
        if self.reviewer is not None:
            self.reviewer.hear(said)

    async def _tell(self, severity: str, title: str, detail: str = "") -> None:
        """Say something to the person, and keep it in the record."""
        await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
        self.store.append("notice", severity=severity, title=title, text=detail)

    async def _settle(self, turn: _Turn) -> None:
        """Close what the turn left open and save where the session stands."""
        for view in turn.views.values():
            if view.status in ("pending", "in_progress"):
                view.status = "failed"
                view.live = False
                view.summary = "Interrupted" if turn.stop == "cancelled" else "Did not finish"
                await self.host.tool(view, started=False)
                self.store.append("tool", view=_view_dict(view))
        self.meta.turns += 1
        self.meta.updated_at = now_iso()
        self.meta.tokens = self.tokens.as_dict()
        self.meta.cost_usd = self.cost_usd
        self.meta.context_used = self.context_used
        self.store.save_meta(self.meta)
        await self._tell_unsaved()
        await self.host.usage(self.usage())
        await self.host.info(self.meta.title, self.meta.updated_at)

    def _unsaved_hint(self, exc: BaseException) -> str:
        """What a failure to write the session's own folder means for the person."""
        name = getattr(exc, "filename", None)
        if not isinstance(exc, OSError) or not isinstance(name, (str, os.PathLike)):
            return ""
        try:
            Path(name).resolve().relative_to(self.store.dir.resolve())
        except (ValueError, OSError):
            return ""
        return (
            "The conversation could not be saved, so the model will not remember this turn. "
            f"Check the session's folder: {self.store.dir}"
        )

    async def _tell_unsaved(self) -> None:
        """Say, once, that the session's record could not be written."""
        if self.store.problem and not self._unsaved_told:
            self._unsaved_told = True
            await self.host.notice(
                "warning",
                "This session is not being saved",
                f"{self.store.problem}. The conversation goes on, but it may not be there to "
                "resume.",
            )

    async def _ingest(self, blocks: list[dict[str, Any]]) -> tuple[str, list[str], list[str]]:
        """What a message holds: the person's text, what is attached, and notes on pictures.

        A mentioned file is read through the gate. A picture, pasted or
        mentioned, is attached for a model that can see it; for one that
        cannot, the person is told and so is the model. A picture that cannot
        be sent keeps its number, so the labels in the text still name the
        right ones.
        """
        texts: list[str] = []
        attachments: list[str] = []
        notes: list[str] = []
        refused: list[str] = []
        pasted = 0  # image blocks so far: the number in each one's label
        carried = 0  # pictures the message will take to the model
        unseen = 0  # pictures the model cannot be shown
        for block in blocks:
            kind = block.get("type")
            if kind == "text":
                texts.append(str(block.get("text", "")))
            elif kind == "file":
                path = str(block.get("path", ""))
                if not path:
                    continue
                shown = _relative(path, self.cwd)
                texts.append(f"@{shown}")
                body = await self._read_attachment(shown)
                held = pictures.count(body)
                if held and carried + held > pictures.MAX_PER_MESSAGE:
                    refused.append(f"{shown}: {_TOO_MANY_PICTURES}")
                    body = pictures.shown(body)
                    held = 0
                carried += held
                if pictures.is_picture_file(shown) and not self.sees_pictures:
                    unseen += 1
                attachments.append(prompt_mod.attached_file(shown, body))
            elif kind == "embedded":
                name = str(block.get("name") or "attachment")
                body = str(block.get("text", ""))[:ATTACH_MAX_CHARS]
                attachments.append(prompt_mod.attached_file(name, body))
            elif kind == "image":
                pasted += 1
                name = pictures.label(pasted)
                if not self.sees_pictures:
                    unseen += 1
                    continue
                try:
                    if carried >= pictures.MAX_PER_MESSAGE:
                        raise pictures.NotAPicture(_TOO_MANY_PICTURES)
                    picture = pictures.decoded(str(block.get("data", "")))
                except pictures.NotAPicture as exc:
                    refused.append(f"{name}: {exc}")
                    notes.append(f"{name} could not be attached: {exc}.")
                    continue
                carried += 1
                attachments.append(pictures.embedded(pasted, picture))
        text = " ".join(part for part in texts if part).strip()
        # A label the person did not place still belongs in what the log keeps.
        missing = [n for n in range(1, pasted + 1) if pictures.label(n) not in text]
        text = " ".join([text, *(pictures.label(n) for n in missing)]).strip()
        if unseen:
            what = "a picture" if unseen == 1 else f"{unseen} pictures"
            await self.host.notice(
                "warning",
                f"{self.meta.model} cannot see pictures",
                f"The message had {what}, not sent. /model lists the models; "
                "the ones marked vision can see pictures.",
            )
            notes.append(
                f"The user attached {what} to this message. This model cannot see pictures, "
                "so none was sent. Say so if the request depends on what a picture shows."
            )
        if refused:
            title = "A picture was not sent" if len(refused) == 1 else "Pictures were not sent"
            await self.host.notice("warning", title, "; ".join(refused) + ".")
        return text, attachments, notes

    async def _read_attachment(self, path: str) -> str:
        """A mentioned file, read with the agent's own ``read`` so the rules apply."""
        target = (self.cwd / path) if not os.path.isabs(path) else Path(path)
        if target.is_dir():
            try:
                reader = self.harness.tool("ls")
                return str(await reader.execute(path=path))[:ATTACH_MAX_CHARS]
            except Exception as exc:
                return f"(could not list {path}: {exc})"
        try:
            reader = self.harness.tool("read")
            body = str(await reader.execute(path=path))
        except Exception as exc:
            return f"(could not read {path}: {exc})"
        if pictures.count(body):
            return body  # a picture is whole or it is nothing; `read` bounds its size
        if len(body) > ATTACH_MAX_CHARS:
            body = body[:ATTACH_MAX_CHARS] + "\n[cut here: read the file for the rest]"
        return body

    # ------------------------------------------------------------ events --

    async def _on_event(self, event: Any, turn: _Turn) -> None:
        kind = getattr(event, "event_type", "")
        if kind == "model_chunk":
            await self._on_chunk(event, turn)
        elif kind == "think":
            await self._on_think(event, turn)
        elif kind == "tool_start":
            await self._on_tool_start(event, turn, parent=None, agent=None)
        elif kind == "tool_complete":
            await self._on_tool_complete(event, turn)
        elif kind == "subagent":
            await self._on_subagent(event, turn)
        elif kind == "compaction":
            self.context_used = int(getattr(event, "tokens_after", 0) or self.context_used)
            before = int(getattr(event, "tokens_before", 0) or 0)
            detail = (
                f"{before:,} tokens → {self.context_used:,}"
                if before
                else "Older turns were summarized."
            )
            await self.host.notice("info", "Conversation compacted", detail)
            self.store.append(
                "notice", severity="info", title="Conversation compacted", text=detail
            )
            await self.host.usage(self.usage())
        elif kind == "model_retry":
            delay = float(getattr(event, "delay_seconds", 0) or 0)
            reason = str(getattr(event, "reason", "") or getattr(event, "error", ""))
            await self.host.notice(
                "warning",
                f"The model call failed; retrying in {delay:.0f}s (attempt {event.attempt})",
                reason[:300],
            )
        elif kind == "interrupt":
            await self.host.notice("info", "Waiting for a decision", str(event.question)[:300])
        elif kind == "terminate":
            await self._on_terminate(event, turn)

    async def _on_chunk(self, event: Any, turn: _Turn) -> None:
        reasoning = getattr(event, "reasoning", None)
        if reasoning:
            turn.thought += reasoning
            await self.host.agent_thought(reasoning, turn.message_id + "-thought")
        content = getattr(event, "content", None)
        if content:
            turn.streamed += content
            await self.host.agent_text(content, turn.message_id)
        if getattr(event, "done", False):
            usage = getattr(event, "usage", None)
            self._count(usage, turn, main=True)
            self._spend(usage, reported=getattr(event, "cost_usd", None))
            await self.host.usage(self.usage())

    def _count(self, usage: dict[str, int] | None, turn: _Turn, *, main: bool) -> None:
        if not usage:
            return
        step = _tokens(usage)
        sent, said = step.input, step.output
        turn.tokens.add(step)
        self.tokens.add(step)
        if main and sent + said:
            # What the next call will carry: everything sent, plus the reply.
            self.context_used = sent + said

    def count_usage(self, usage: dict[str, int] | None, model: str | None = None) -> None:
        """Add tokens spent outside a turn (a summary, a search) to the session's totals.

        ``model`` is the model that spent them, when it is not the session's.
        """
        if not usage:
            return
        self.tokens.add(_tokens(usage))
        self.meta.tokens = self.tokens.as_dict()
        self._spend(usage, model=model)

    def _spend(
        self,
        usage: dict[str, int] | None,
        *,
        model: str | None = None,
        reported: float | None = None,
    ) -> None:
        """Add what one model call cost: the provider's own figure, else its list price.

        The event stream carries a cost only where the provider reports one,
        so for everyone else it is worked out here from the token counts.
        """
        if reported is not None:
            cost = float(reported)
        else:
            price = models.prices(model or self.meta.model, self.settings)
            if price is None or not usage:
                return
            cost = models.cost_of(price, usage)
        self.cost_usd = (self.cost_usd or 0.0) + cost

    async def _flush_text(self, turn: _Turn) -> None:
        """Close the message the model was writing."""
        if turn.thought.strip():
            # Kept with the conversation, so a resumed session shows it again.
            self.store.append(
                "thought", text=turn.thought.strip(), message_id=turn.message_id + "-thought"
            )
        if turn.streamed.strip():
            turn.last_text = turn.streamed
            self.store.append("assistant", text=turn.streamed, message_id=turn.message_id)
        turn.streamed = ""
        turn.thought = ""
        turn.message_no += 1

    async def _on_think(self, event: Any, turn: _Turn) -> None:
        calls = list(getattr(event, "tool_calls", None) or [])
        reasoning = getattr(event, "reasoning", None)
        if reasoning and not turn.streamed.strip() and not turn.thought.strip() and calls:
            # A provider that did not stream: show what it said with its calls.
            turn.streamed = reasoning
            await self.host.agent_text(reasoning, turn.message_id)
        await self._flush_text(turn)
        for call in calls:
            if call.id in turn.views:
                continue
            view = render.view_for(call.id, call.name, dict(call.arguments or {}), str(self.cwd))
            turn.views[call.id] = view
            await self.host.tool(view, started=True)

    async def _on_tool_start(
        self, event: Any, turn: _Turn, *, parent: str | None, agent: str | None
    ) -> None:
        call_id = str(event.tool_call_id)
        view = turn.views.get(call_id)
        fresh = view is None
        if view is None:
            view = render.view_for(
                call_id,
                str(event.tool_name),
                dict(event.arguments or {}),
                str(self.cwd),
                parent_id=parent,
                agent=agent,
            )
            turn.views[call_id] = view
        view.status = "in_progress"
        turn.running.add(call_id)
        await self.host.tool(view, started=fresh)
        if view.tool == "bash" and getattr(self._raw_host, "follows", False):
            self._live.start(view)

    def _workspaces(self) -> list[Any]:
        """Where a command of this session may run: its folder, and each subagent's worktree."""
        return [self.backend, *(place.backend for place in self._isolated if place.backend)]

    async def _show_live(self, view: ToolView) -> None:
        """Report what the command of ``view`` has printed so far."""
        turn = self._turn
        if turn is not None and view.id in turn.running:
            await self.host.tool(view, started=False)

    async def _check_answer(self, draft: str, ctx: Any) -> str | None:
        """Look at an answer before the turn ends on it; text sends the model back.

        In plan mode a plan has to reach the person through ``exit_plan_mode``:
        that call is what they approve. Some models write the plan as their
        reply instead and wait, and then nothing can happen. Such a reply is
        sent back once, with that said. So is a reply that only announces the
        work ("I'll create the file now"): the turn would end with nothing
        done. After them come the ``Stop`` hooks.
        """
        if (
            self.meta.mode == "plan"
            and self._raw_host.can_approve
            and getattr(ctx, "attempt", 0) == 0
            and prompt_mod.reads_like_a_plan(draft)
            and not any(
                getattr(done, "tool_name", "") == "exit_plan_mode"
                for done in getattr(ctx, "tool_executions", ())
            )
        ):
            return prompt_mod.PLAN_AS_TEXT
        done = list(getattr(ctx, "tool_executions", ()))
        if (
            getattr(ctx, "attempt", 0) == 0
            and done
            and getattr(done[-1], "tool_name", "") == "exit_plan_mode"
            and str(getattr(done[-1], "result", "") or "").startswith(prompt_mod.PLAN_APPROVED)
            and not draft.rstrip().endswith("?")
        ):
            # The plan was approved and the very next thing is the end of the turn.
            return prompt_mod.PLAN_APPROVED_NOT_STARTED
        if (
            self.meta.mode != "plan"
            and getattr(ctx, "attempt", 0) == 0
            and prompt_mod.promises_work(draft)
            # With a subagent still working in the background, "I will look when
            # it is done" is true: the session brings the agent back to it. So
            # is "I will check again in ten minutes" once that is scheduled.
            and not self.jobs.running()
            and not self._comes_back(done)
        ):
            # "I'll write the file now", and the turn would end there.
            return prompt_mod.PROMISE_NOT_KEPT
        if self.output is not None and self._turn is not None and not self._turn.has_output:
            # The caller reads the answer from the tool call, and there is none yet.
            return prompt_mod.OUTPUT_NOT_DELIVERED.format(tool=self.output.name)
        unbacked = await self._revise(draft, ctx)
        if unbacked is not None:
            return unbacked
        if self._stop_check is not None:
            return cast("str | None", await self._stop_check(draft, ctx))
        return None

    async def _revise(self, draft: str, ctx: Any) -> str | None:
        """With ``answerCheck.mode`` set to ``revise``: what sends the agent back, once, over
        an answer that the turn's tool results do not back."""
        checker, turn = self.checker, self._turn
        if (
            checker is None
            or turn is None
            or not checker.revises
            or getattr(ctx, "attempt", 0) != 0
            or not checker.worth(draft, turn.evidence)
        ):
            return None
        finding = await checker.check(draft, list(turn.evidence))
        turn.checked = draft.strip()
        if finding is None:
            return None
        await self._flush_text(turn)
        await self._tell("info", "The answer was sent back to the agent", finding.found())
        return finding.send_back()

    def _check_later(self, turn: _Turn) -> None:
        """Put the turn's answer next to what its tools returned, now that the turn is over.

        Nothing waits for it: what it finds is said under the answer when it is found.
        """
        checker = self.checker
        answer = turn.last_text.strip()
        if (
            checker is None
            or turn.stop != "end_turn"
            or turn.error is not None
            or turn.looped
            or answer == turn.checked
            or not checker.worth(answer, turn.evidence)
        ):
            return
        task = asyncio.get_running_loop().create_task(
            self._check_now(checker, answer, list(turn.evidence))
        )
        self._checks.add(task)
        self._last_check = task
        task.add_done_callback(self._checks.discard)

    async def _check_now(
        self, checker: answercheck.Checker, answer: str, evidence: list[str]
    ) -> answercheck.Finding | None:
        try:
            finding = await checker.check(answer, evidence)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.debug("the answer was not checked", exc_info=True)
            return None
        if finding is not None:
            await self._tell("warning", finding.title(), finding.detail())
        return finding

    async def answer_checked(self) -> answercheck.Finding | None:
        """Wait for the check of the latest turn's answer; what it found, or ``None``.

        For a run nobody watches, where a notice a moment later would reach no one.
        The check has its own time limit, so the wait has one too.
        """
        task = self._last_check
        if task is None:
            return None
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.cancelled():
                return None  # the session closed under it
            raise
        except Exception:
            return None

    def _program_tool(self, reach: list[Any]) -> Tool | None:
        """``run_code``, when programs are on and this machine can run one safely."""
        programs = self.settings.programs
        if programs.get("enabled") is False:
            self.sandbox = None
            return None
        self.sandbox = confine.confined()
        if self.sandbox is None and programs.get("unconfined") is not True:
            return None
        confined = self.sandbox is not None
        made = codemode.make_tool(
            tools=lambda: reach,
            hooks=self._program_hooks,
            shows=self,
            python=str(self.sandbox.python) if self.sandbox is not None else None,
            timeout=codemode.timeout_of(programs),
        )
        made = tools_mod.extend(made, (tools_mod.EXPLAINED,))
        return self.gate.guard(
            made,
            # Confined, a program can only compute and ask for tools, and each
            # of those calls is weighed by itself. Not confined, it is a command.
            kind=KIND_READ if confined else KIND_EXEC,
            asset=lambda arguments: "a program that calls tools",
            tags=frozenset() if confined else frozenset({UNCONFINED_PROGRAM}),
        )

    def _workflows(self) -> tuple[dict[str, workflows_mod.Workflow], int]:
        """The saved workflows, and how many of this folder's are held back."""
        return workflows_mod.saved(self.cwd, trusted=self.settings.trusted)

    def _workflow_tool(self, reach: list[Any]) -> Tool:
        """``run_workflow``: a saved program, run the way ``run_code`` runs one."""
        confined = self.sandbox is not None
        runner = codemode.make_tool(
            tools=lambda: reach,
            hooks=self._program_hooks,
            shows=self,
            python=str(self.sandbox.python) if self.sandbox is not None else None,
            timeout=workflows_mod.timeout_of(self.settings.programs),
        )
        made = tools_mod.extend(
            workflows_mod.make_tool(find=self._workflows, runner=runner),
            (tools_mod.EXPLAINED,),
        )
        return self.gate.guard(
            made,
            kind=KIND_READ if confined else KIND_EXEC,
            asset=lambda arguments: f"the saved workflow {arguments.get('name') or ''}".strip(),
            tags=frozenset() if confined else frozenset({UNCONFINED_PROGRAM}),
        )

    async def _team_prompt(self, arguments: str) -> str | None:
        """``/team``: what to send the agent, or ``None`` when it was answered here."""
        problems: list[str] = []
        found = teams_mod.load(self.cwd, problems)
        first, _, rest = arguments.strip().partition(" ")
        rest = rest.strip()
        wrong = ("\n" + "\n".join(problems)) if problems else ""
        if not first:
            count = f"{len(found)} saved team{'' if len(found) == 1 else 's'}"
            await self.host.notice(
                "info",
                count,
                teams_mod.listing(found)
                + wrong
                + "\n/team <name> <goal> puts one to work; /swarm <goal> makes one up for a goal.",
            )
            return None
        if first == "save":
            name, _, what = rest.partition(" ")
            if not teams_mod.valid(name):
                await self.host.notice(
                    "warning",
                    "Give the team a name",
                    "/team save <name> <what it is for>: the name is lower-case words joined "
                    "by hyphens, like review-squad.",
                )
                return None
            return teams_mod.SAVE.format(
                name=name,
                what=what.strip() or "what the subagents of this conversation were used for",
                format=teams_mod.FORMAT,
                agents=", ".join(self._agent_names),
            )
        team = found.get(first)
        if team is None:
            await self.host.notice(
                "warning", f"No saved team {first}", teams_mod.listing(found) + wrong
            )
            return None
        if not rest:
            await self.host.notice(
                "warning",
                "Say what the team is to work on",
                f"/team {first} <goal>. Its members: "
                + ", ".join(member.name for member in team.members)
                + ".",
            )
            return None
        return teams_mod.lead_prompt(team, rest, self._agent_names)

    async def _workflow_prompt(self, arguments: str) -> str | None:
        """``/workflow``: what to send the agent, or ``None`` when it was answered here."""
        problems: list[str] = []
        found, held = workflows_mod.saved(
            self.cwd, trusted=self.settings.trusted, problems=problems
        )
        first, _, rest = arguments.strip().partition(" ")
        rest = rest.strip()
        wrong = ("\n" + "\n".join(problems)) if problems else ""
        if not first:
            count = f"{len(found)} saved workflow{'' if len(found) == 1 else 's'}"
            await self.host.notice(
                "info",
                count,
                workflows_mod.listing(found, held) + wrong + "\n/workflow <name> runs one.",
            )
            return None
        if first == "save":
            name, _, what = rest.partition(" ")
            if not workflows_mod.valid(name):
                await self.host.notice(
                    "warning",
                    "Give the workflow a name",
                    "/workflow save <name> <what it does>: the name is lower-case words "
                    "joined by hyphens, like review-changes.",
                )
                return None
            return workflows_mod.SAVE.format(
                name=name,
                what=what.strip() or "the work done in this conversation",
                format=workflows_mod.FORMAT,
            )
        if first not in found:
            await self.host.notice(
                "warning",
                f"No saved workflow {first}",
                workflows_mod.listing(found, held) + wrong,
            )
            return None
        if workflows_mod.NAME not in self._tool_names:
            await self.host.notice(
                "warning",
                "Workflows cannot be run here",
                "A workflow runs as a program that calls tools, and those are off: "
                + (
                    'the settings say "programs": false.'
                    if self.settings.programs.get("enabled") is False
                    else "this machine has no sandbox to run one in. "
                    '"programs": {"unconfined": true} runs them without, asking you each time.'
                ),
            )
            return None
        return workflows_mod.RUN.format(name=first, args=json.dumps(rest))

    async def inner_started(
        self, call_id: str, name: str, arguments: dict[str, Any], parent: str
    ) -> None:
        """A program is making a tool call: show it under the program."""
        turn = self._turn
        if turn is None:
            return
        event = SimpleNamespace(tool_call_id=call_id, tool_name=name, arguments=arguments)
        await self._on_tool_start(event, turn, parent=parent, agent=None)

    async def inner_ended(
        self, call_id: str, name: str, result: Any, error: str | None, duration_ms: float
    ) -> bool:
        """A program's tool call ended: show how it went. Returns whether it was refused."""
        refused = self.gate.refused(call_id)
        turn = self._turn
        if turn is None:
            self.gate.take(call_id)
            return refused
        event = SimpleNamespace(
            tool_call_id=call_id,
            tool_name=name,
            result=result,
            error=error,
            duration_ms=duration_ms,
        )
        await self._on_tool_complete(event, turn)
        return refused

    def _output_tool(self, out: StructuredOutputTool) -> Tool:
        """The tool the answer is delivered through. A valid answer is noted on the turn."""

        boxed = _as_arguments(self._output_schema or {}) is not self._output_schema

        def deliver(**arguments: Any) -> Any:
            said = out.tool.fn(**arguments)
            if self._turn is not None and not out.errors(arguments):
                value = out.value_of(arguments)
                self._turn.output = value["value"] if boxed else value
                self._turn.has_output = True
            return said

        return Tool(
            name=out.name,
            description=out.tool.description,
            parameters=out.tool.parameters,
            fn=deliver,
        )

    def _comes_back(self, done: list[Any]) -> bool:
        """Whether the agent is started again without the person: the turn scheduled
        that, or it is a round of a schedule that repeats."""
        if any(
            getattr(call, "tool_name", "") in ("continue_later", "schedule_create") for call in done
        ):
            return True
        woke = self.waker.running
        entry = woke.entry if woke is not None else None
        return entry is not None and entry.repeats and self.waker.holds(entry)

    def _watch_for_repeats(self, turn: _Turn, view: ToolView, produced: str) -> None:
        """Stop a turn whose calls have stopped telling the model anything new."""
        if view.parent_id is not None or view.tool in WAITING_TOOLS or turn.looped:
            return
        try:
            asked = json.dumps(view.raw_input, sort_keys=True, default=str)
        except (TypeError, ValueError):
            asked = repr(view.raw_input)
        seen = hashlib.sha256(f"{view.tool}\0{asked}\0{produced}".encode()).hexdigest()
        if seen not in turn.learned:
            turn.learned.add(seen)
            turn.idle = 0
            return
        turn.idle += 1
        if turn.idle >= REPEATS_BEFORE_STOP:
            turn.looped = True
            self.stop_turn()

    async def _on_tool_complete(self, event: Any, turn: _Turn) -> None:
        call_id = str(event.tool_call_id)
        turn.running.discard(call_id)
        # Nothing of the output so far may arrive after the result.
        await self._live.stop(call_id)
        view = turn.views.get(call_id)
        if view is None:
            view = render.view_for(call_id, str(event.tool_name), {}, str(self.cwd))
            turn.views[call_id] = view
        view.live = False
        record = self.gate.take(call_id)
        error = getattr(event, "error", None)
        produced = str(getattr(event, "result", None) or error or "")
        # A picture goes to the model; a person is shown that there was one.
        picture = pictures.summary(produced)
        result = pictures.shown(produced)
        view.diffs = list(record.diffs)
        view.duration_ms = getattr(event, "duration_ms", None)
        self._watch_for_repeats(turn, view, produced)
        if record.refused:
            view.status = "failed"
            view.is_error = True
            view.summary = record.label
            view.text = None
        elif error:
            view.status = "failed"
            view.is_error = True
            view.summary = "Error"
            view.text = render.cap(result)
        elif call_id in turn.interrupted:
            view.status = "failed"
            view.is_error = True
            view.summary = render.interrupted_summary(view.duration_ms)
            view.text = render.partial_output(view.tool, result)
        else:
            view.status = "completed"
            view.is_error = render.looks_like_failure(view.tool, result)
            view.summary = picture or render.summarize(
                view.tool, view.raw_input, result, view.diffs, view.duration_ms
            )
            view.text = None if picture else render.shown_text(view.tool, result, view.diffs)
            if view.text is not None and view.text.strip() == view.summary:
                # A one-line result is its own summary: it is shown once.
                view.text = None
        await self.host.tool(view, started=False)
        self.store.append("tool", view=_view_dict(view))
        if view.parent_id is None:
            # The agent's own call: what the check of its answer is read against.
            outcome = (
                "refused"
                if record.refused
                else "interrupted"
                if call_id in turn.interrupted
                else "failed"
                if error or view.is_error
                else ""
            )
            turn.evidence.append(answercheck.piece(view.tool, view.raw_input, result, outcome))
        if view.tool == "todo_write" and view.parent_id is None and not record.refused:
            await self._publish_plan()

    async def _publish_plan(self) -> None:
        items = [
            PlanItem(content=str(todo.content), status=_plan_status(str(todo.status)))
            for todo in self.harness.context.todos.snapshot()
        ]
        await self.host.plan(items)
        self.store.append("plan", items=[asdict(item) for item in items])

    async def _on_subagent(self, event: Any, turn: _Turn) -> None:
        inner = event.event
        kind = getattr(inner, "event_type", "")
        parent = str(event.tool_call_id)
        agent = getattr(inner, "agent_name", None)
        if kind == "tool_start":
            await self._on_tool_start(inner, turn, parent=parent, agent=agent)
        elif kind == "tool_complete":
            await self._on_tool_complete(inner, turn)
        elif kind == "model_chunk" and getattr(inner, "done", False):
            usage = getattr(inner, "usage", None)
            self._count(usage, turn, main=False)
            self._spend(usage, reported=getattr(inner, "cost_usd", None))

    async def _on_terminate(self, event: Any, turn: _Turn) -> None:
        reason = str(getattr(event, "reason", "complete"))
        turn.stop = _STOP_REASONS.get(reason, "end_turn")
        final = getattr(event, "final_message", None)
        if reason == "complete" and final and not turn.streamed.strip() and final != turn.last_text:
            # The answer did not arrive as chunks: show it whole.
            turn.streamed = final
            await self.host.agent_text(final, turn.message_id)
        if reason == "error":
            turn.error = str(
                getattr(event, "error", None) or final or "the agent stopped on an error"
            )
        notice = _STOP_NOTICES.get(reason)
        if notice is not None:
            await self.host.notice("warning", notice[0], notice[1])
            self.store.append("notice", severity="warning", title=notice[0], text=notice[1])

    # ------------------------------------------------------------ replay --

    async def replay(self) -> None:
        """Show a saved conversation again, as it was seen."""
        for index, entry in enumerate(self.store.shown()):
            kind = entry.get("kind")
            if kind == "user":
                if entry.get("woke"):
                    # A turn nobody typed: what started it, then its prompt if it had one.
                    await self.host.notice("info", str(entry["woke"]), "")
                if entry.get("text") or not entry.get("woke"):
                    await self.host.user_text(str(entry.get("text", "")), f"r{index}")
            elif kind == "assistant":
                await self.host.agent_text(str(entry.get("text", "")), f"r{index}")
            elif kind == "thought":
                await self.host.agent_thought(str(entry.get("text", "")), f"r{index}")
            elif kind == "tool":
                saved = entry.get("view")
                view = _view_from(saved) if isinstance(saved, dict) else None
                if view is not None:
                    await self.host.tool(view, started=True)
            elif kind == "plan":
                items = [
                    PlanItem(
                        content=str(i.get("content", "")), status=_plan_status(str(i.get("status")))
                    )
                    for i in _dicts(entry.get("items"))
                ]
                await self.host.plan(items)
            elif kind == "notice":
                await self.host.notice(
                    entry.get("severity", "info"),
                    str(entry.get("title", "")),
                    str(entry.get("text", "")),
                )
        await self.host.usage(self.usage())

    # ------------------------------------------------------- side doors --

    def files(self, query: str, limit: int = 20) -> list[str]:
        return self._files.search(query, max(1, min(limit, 200)))

    async def shell(self, command: str) -> dict[str, Any]:
        """Run the person's own ``!`` command, and tell the agent next turn."""
        if self._turn is None:
            self.backend.resume()
        self._shells_running += 1
        try:
            # Their own command, on their own machine: not put in the sandbox.
            result = await asyncio.to_thread(
                self.backend.run, command, timeout=SHELL_TIMEOUT_SECONDS, outside=True
            )
        finally:
            self._shells_running -= 1
        # The person's own command, but what it wrote goes to the agent and
        # into the transcript: a provider key is taken out of it first.
        output = str(connections.scrub(result.output.decode("utf-8", errors="replace")))
        code = result.exit_code
        status = "timed out" if result.timed_out else f"exit {code}"
        noted = render.cap(output.rstrip("\n"), SHELL_NOTE_CHARS, SHELL_NOTE_CHARS // 2)
        # What is shown is cut like any command's output: megabytes of it
        # would cross the wire and fill the terminal.
        shown = render.cap(output.rstrip("\n"))
        self._next_notes.append(
            "The user ran this command themselves, in the workspace:\n"
            f"$ {command}\n{status}\n{noted or '(no output)'}"
        )
        view = ToolView(
            id=f"shell-{now_iso()}-{len(self._next_notes)}",
            tool="bash",
            title=f"!{command}",
            kind="execute",
            status="completed",
            raw_input={"command": command},
            text=shown or None,
            summary=status,
            is_error=code not in (0, None) or result.timed_out,
        )
        self.store.append("tool", view=_view_dict(view))
        if not self.meta.title:
            self.meta.title = _title("!" + command)
        return {"exitCode": code, "output": render.cap(output), "timedOut": result.timed_out}

    def audit(self) -> dict[str, Any]:
        """The session's permission decisions and whether the chain is intact."""
        trail = self.gate.trail
        try:
            records = [_plain(record) for record in trail.records()]
            verified = bool(trail.verify())
        except Exception:
            records, verified = [], False
        # A log that had to be set aside is part of this session's history:
        # the chain that is left does not vouch for it.
        aside = self.store.damaged(self.store.audit_path)
        report = {
            "records": records,
            "verified": verified and not aside,
            "path": str(self.store.audit_path),
        }
        if aside:
            report["damaged"] = aside
        return report

    async def compact(self, instructions: str = "") -> dict[str, Any]:
        """Replace the conversation so far with a summary of it.

        A conversation too short to gain from a summary is left as it is:
        that is an answer (``compacted`` false, with the ``reason``), not a
        failure.
        """
        from locus_code.engine.compact import NothingToCompact, compact_thread

        await self._lifecycle(
            "PreCompact", {"trigger": "manual", "custom_instructions": instructions.strip()}
        )
        try:
            before, after = await compact_thread(self, instructions)
        except NothingToCompact as exc:
            used = self.context_used
            return {"before": used, "after": used, "compacted": False, "reason": str(exc)}
        self.context_used = after
        self.meta.context_used = after
        self.store.save_meta(self.meta)
        detail = f"{before:,} tokens → {after:,}"
        self.store.append("notice", severity="info", title="Conversation compacted", text=detail)
        await self.host.usage(self.usage())
        return {"before": before, "after": after, "compacted": True}

    async def _compact_turn(self, instructions: str) -> TurnResult:
        if self._keep_wanted() and self.meta.turns > self._kept_turn:
            # What the summary leaves out cannot be looked through afterwards.
            await self._keep_pass(asked=False)
        try:
            counts = await self.compact(instructions)
        except Exception as exc:
            await self.host.notice("error", "Could not compact", _error_text(exc))
            return TurnResult(stop_reason="end_turn", error=_error_text(exc))
        if not counts["compacted"]:
            await self.host.notice("info", "Nothing to compact", str(counts["reason"]))
            return TurnResult(stop_reason="end_turn")
        await self.host.notice(
            "info", "Conversation compacted", f"{counts['before']:,} tokens → {counts['after']:,}"
        )
        state = await self.agent.get_state(self.id)
        self._kept_at = len(getattr(state, "messages", None) or [])
        return TurnResult(stop_reason="end_turn")

    async def _rename_turn(self, title: str) -> TurnResult:
        """``/rename``: the title the session is listed under."""
        title = " ".join(title.split())[:TITLE_MAX_CHARS]
        if not title:
            now = f'It is "{self.meta.title}". ' if self.meta.title else ""
            await self.host.notice("info", "Name the session", f"{now}/rename <title> sets it.")
            return TurnResult(stop_reason="end_turn")
        self.meta.title = title
        self.meta.updated_at = now_iso()
        self.store.save_meta(self.meta)
        await self.host.info(self.meta.title, self.meta.updated_at)
        await self.host.notice("info", "Session renamed", title)
        return TurnResult(stop_reason="end_turn")

    async def _skills_again(self) -> None:
        """A turn wrote or changed a skill (``/learn``): it is offered from the next one."""
        mark = extras.skills_mark(self.cwd)
        if mark == self._skills_seen:
            return
        seen = set(self._skills_seen)
        changed = [Path(path) for path, stamp in mark if (path, stamp) not in seen]
        before = {str(skill.name) for skill in self.skills}
        self._build()
        added: list[str] = []
        updated: list[str] = []
        for path in changed:
            name, problem = extras.read_skill(path)
            if name is None:
                await self._tell(
                    "warning",
                    "A skill did not load",
                    f"{_short(path)}: {problem}. It needs name and description in the block "
                    "at its top.",
                )
            else:
                (updated if name in before else added).append(name)
        if added or updated:
            parts = [
                f"added {', '.join(sorted(added))}" if added else "",
                f"updated {', '.join(sorted(updated))}" if updated else "",
            ]
            await self._tell(
                "info",
                "Skills " + " and ".join(part for part in parts if part),
                "Offered from the next message on.",
            )

    def _keep_wanted(self) -> bool:
        return self.memory is not None and keeper_mod.enabled(self.settings)

    def _keep_later(self) -> None:
        """A turn ended: when enough of them have, look for notes behind the person."""
        if not self._keep_wanted():
            return
        if self.meta.turns - self._kept_turn < keeper_mod.every(self.settings):
            return
        if self._keeping is not None and not self._keeping.done():
            return
        task = asyncio.get_running_loop().create_task(self._keep_pass(asked=False))
        self._keeping = task
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _keep_pass(self, *, asked: bool) -> list[memory_mod.Note] | None:
        """Look through what was said since the last look, and save what is worth keeping.

        Returns the notes saved, or ``None`` when the look did not happen.
        ``asked`` is whether the person asked for it: a look nobody asked for
        that fails is not their problem.
        """
        memory = self.memory
        if memory is None:
            return None
        self._kept_turn = self.meta.turns
        try:
            state = await self.agent.get_state(self.id)
            messages = list(getattr(state, "messages", None) or [])
            # A conversation that was summarized is shorter than where the last look ended.
            fresh = messages[self._kept_at if self._kept_at <= len(messages) else 0 :]
            if not fresh:
                return []
            wanted = keeper_mod.model_name(self.settings, self.meta.model)
            if self._keeper is None or self._keeper.name != wanted:
                self._keeper = keeper_mod.Keeper(wanted, self.settings)
            proposed, usage = await self._keeper.look(
                fresh, memory.index(), date.today().isoformat()
            )
        except keeper_mod.KeeperError as exc:
            log.info("the notes pass failed: %s", exc)
            if asked:
                reason = str(exc)
                await self.host.notice("warning", "The conversation was not looked through", reason)
            return None
        except Exception:
            log.debug("the notes pass failed", exc_info=True)
            return None
        self.count_usage(usage, self._keeper.name)
        self._kept_at = len(messages)
        saved: list[memory_mod.Note] = []
        for note in proposed:
            kept = memory_mod.keep(memory, note.title, note.about, note.note, note.scope)
            if isinstance(kept, str):
                log.info("a note was not kept: %s", kept)
                continue
            saved.append(kept)
        if saved:
            titles = "; ".join(f"{note.title} ({note.scope})" for note in saved)
            await self._tell(
                "info",
                f"Kept {_many(len(saved), 'note')} for later sessions",
                f"{titles}. /memory lists the notes.",
            )
            self._next_notes.append(prompt_mod.kept_note(titles))
        with contextlib.suppress(Exception):
            await self.host.usage(self.usage())
        return saved

    async def _memory_turn(self, wanted: str = "") -> TurnResult:
        """``/memory``: the notes kept between sessions, and where they are."""
        if self.memory is None:
            await self.host.notice(
                "info", "Memory is off", 'The settings turn it off ("memory": false).'
            )
            return TurnResult(stop_reason="end_turn")
        if wanted == "save":
            saved = await self._keep_pass(asked=True)
            if saved is not None and not saved:
                await self.host.notice(
                    "info",
                    "Nothing new worth keeping",
                    "The conversation since the last look holds nothing a later session needs. "
                    "/remember <what to keep> saves a note you name.",
                )
            return TurnResult(stop_reason="end_turn")
        if wanted:
            await self.host.notice(
                "warning",
                f"/memory {wanted} is not a thing",
                "/memory lists the notes, /memory save looks through this conversation, "
                "/memory tidy puts the notes in order.",
            )
            return TurnResult(stop_reason="end_turn")
        notes = self.memory.notes()
        # A notice is one line in the interface: titles, then where the files are.
        listed = "; ".join(f"{note.title} ({note.scope})" for note in notes)
        folders = " and ".join(_short(folder) for folder in self.memory.dirs.values())
        count = f"{len(notes)} note{'' if len(notes) == 1 else 's'}"
        await self.host.notice(
            "info",
            f"Memory: {count}",
            f"{listed or 'No notes yet: /remember <what to keep> saves one'}. Kept in {folders}.",
        )
        return TurnResult(stop_reason="end_turn")

    # ------------------------------------------------------------ effort --

    def effort_levels(self) -> tuple[str, ...]:
        """The effort levels this session's model takes; empty when it has no such setting."""
        learned = self._effort_learned.get(self.meta.model)
        return models.effort_levels(self.meta.model) if learned is None else learned

    def effort_wanted(self, model: str | None = None) -> tuple[str, str]:
        """The level asked for (a level, or ``default``), and who asked.

        The administrator's setting first, then what was chosen in this
        session, what was last chosen for the model, and the settings.
        ``model`` is this session's own unless a subagent's is named.
        """
        settings = self.settings
        named = effort_mod.word(settings.reasoning.get("effort"))
        if named and "reasoning" in settings.locked:
            return named, "administrator"
        own = effort_mod.word(self.meta.effort)
        if own:
            return own, "session"
        kept = effort_mod.saved(model or self.meta.model)
        if kept:
            return kept, "saved"
        if named:
            return named, "settings"
        return effort_mod.DEFAULT, "default"

    def _wired(self, spec: Any) -> Any:
        """``spec`` as the task tools take it.

        They hand a subagent's model name to :meth:`_child_model` and nothing
        else, so the level an agent file names travels on that name.
        """
        level = tools_mod.agent_effort(spec)
        if level is None:
            return spec
        return spec.model_copy(
            update={"model": f"{spec.model or self.meta.model}{_EFFORT_MARK}{level}"}
        )

    def _child_model(self, named: str) -> Any:
        """The model of a subagent that names its own model or its own effort level.

        Its agent file's level first, then what holds for the session; where
        the administrator set the level, that one.
        """
        name, _, own = named.partition(_EFFORT_MARK)
        wanted, who = self.effort_wanted(name)
        if own and who != "administrator":
            wanted = own
        return models.build_model(
            name, self.settings, effort=wanted, taken=self._effort_learned.get(name)
        )

    def effort_held(self) -> str | None:
        """The level this session's model is sent; ``None`` when none is."""
        return models.effort_held(
            self.meta.model, self.effort_wanted()[0], self._effort_learned.get(self.meta.model)
        )

    def effort_shown(self) -> str | None:
        """The level as a person is shown it; ``None`` for a model without the setting."""
        if not self.effort_levels():
            return None
        return self.effort_held() or effort_mod.DEFAULT

    def _effort_line(self) -> str:
        """What holds now, and why, as one sentence."""
        model = self.meta.model
        takes = self.effort_levels()
        if not takes:
            return f"{model} has no effort setting."
        wanted, who = self.effort_wanted()
        held = self.effort_held()
        said = f"Effort is {held}" if held else "No effort level is sent"
        why = {
            "administrator": f"set by your administrator ({self.settings.managed})",
            "session": "chosen for this session",
            "saved": f"your last choice for {model}",
            "settings": "from the settings",
            "default": (
                f"what {model} usually runs at"
                if held
                else f"{model} runs at its provider's default"
            ),
        }[who]
        if held and wanted in effort_mod.LEVELS and wanted != held:
            why += f"; {wanted} was asked for, and {held} is the nearest {model} takes"
        return f"{said}: {why}."

    async def set_effort(self, wanted: str) -> tuple[str, str]:
        """Change how hard the model thinks. Returns what a person is told: a title and a line.

        The choice holds for this session and is kept for later ones on the
        same model, except the costliest level. ``default`` forgets it.
        Raises :class:`ValueError` for a word that is not a level, and where
        the administrator set the level.
        """
        level = effort_mod.word(wanted)
        if level is None:
            raise ValueError(
                f"{wanted.strip() or 'That'} is not an effort level. Choose one of "
                f"{', '.join(effort_mod.LEVELS)}, or default."
            )
        if self.effort_wanted()[1] == "administrator":
            raise ValueError(
                f"The effort level is set by your administrator ({self.settings.managed}) "
                "and cannot be changed here."
            )
        model = self.meta.model
        takes = self.effort_levels()
        forgets = level == effort_mod.DEFAULT
        before, saved_before = self.meta.effort, effort_mod.saved(model)
        self.meta.effort = "" if forgets else level
        kept = False
        if takes:
            if forgets:
                effort_mod.save(model, None)
            elif level not in effort_mod.SESSION_ONLY:
                effort_mod.save(model, level)
                kept = True
        try:
            self._build()
        except Exception:
            self.meta.effort = before
            if takes:
                effort_mod.save(model, saved_before)
            self._build()
            raise
        self.store.save_meta(self.meta)
        await self.host.model(model)
        if not takes:
            return (
                f"{model} has no effort setting",
                "Nothing changes on this model. "
                + (
                    "The choice is forgotten."
                    if forgets
                    else f"{level} holds for this session, on a model that has the setting."
                ),
            )
        held = self.effort_held()
        if forgets:
            return (f"Effort is {held or 'the provider default'}", self._effort_line())
        notes = []
        if held != level:
            notes.append(f"{level} is more than {model} takes, so it runs at {held}.")
        notes.append(
            f"It is kept for later sessions on {model}."
            if kept
            else f"{level} holds for this session only: it is not kept for later ones."
        )
        return (f"Effort is now {held}", " ".join(notes))

    async def _effort_refused(self, error: str) -> str:
        """After a failed turn: was it the provider refusing the effort level?

        The refusal names the levels the model takes. They are remembered,
        the level is brought down to one of them, and the person is told what
        happened; ``""`` for any other error.
        """
        named = effort_mod.refused(error)
        sent = self.effort_held()
        if named is None or sent is None or sent in named:
            return ""
        model = self.meta.model
        self._effort_learned[model] = named
        try:
            self._build()
        except Exception:  # the turn already failed; this must not hide why
            log.debug("could not rebuild after an effort refusal", exc_info=True)
            return ""
        with contextlib.suppress(Exception):
            await self.host.model(model)
        now = self.effort_held()
        takes = ", ".join(named) if named else "none of the five levels"
        return (
            f"{model} does not take effort {sent}: it takes {takes}. "
            + (f"Effort is now {now}" if now else "No effort level is sent from now on")
            + ". Send your message again."
        )

    async def _effort_turn(self, wanted: str) -> TurnResult:
        """``/effort [level]``: how hard the model thinks, shown or changed."""
        done = TurnResult(stop_reason="end_turn")
        word = wanted.strip().lower()
        if word in ("", "status"):
            takes = self.effort_levels()
            said = self._effort_line()
            if takes:
                said += f" {self.meta.model} takes {', '.join(takes)}."
                if self.effort_wanted()[1] != "administrator":
                    said += " Change it with /effort <level>, or /effort default."
            await self.host.notice("info", "Effort", said)
            return done
        try:
            await self.choose_effort(word)
        except ValueError as exc:
            await self.host.notice("warning", "Effort was not changed", str(exc))
        return done

    async def choose_effort(self, wanted: str) -> None:
        """Change the effort level and say what now holds. Raises as :meth:`set_effort` does."""
        title, line = await self.set_effort(wanted)
        await self._tell("info", title, line)

    async def _sandbox_turn(self, wanted: str) -> TurnResult:
        """``/sandbox [on | off]``: what the sandbox allows, shown or switched."""
        done = TurnResult(stop_reason="end_turn")
        box = self.shellbox
        word = wanted.strip().lower()
        if word and word not in ("on", "off"):
            await self.host.notice(
                "warning",
                f"{word} is not on or off",
                "/sandbox shows what the sandbox allows; /sandbox on and /sandbox off "
                "switch it for this session.",
            )
            return done
        if not word:
            keep = (
                ""
                if box.wanted
                else '\n/sandbox on turns it on for this session; "sandbox": true in '
                "~/.locus/settings.json keeps it on."
            )
            await self.host.notice("info", "Sandbox", box.describe(self.cwd) + keep)
            return done
        if (
            word == "off"
            and "sandbox" in self.settings.locked
            and self.settings.sandbox.get("enabled") is True
        ):
            await self.host.notice(
                "warning",
                "The sandbox stays on",
                f"Your administrator turned it on for this machine ({self.settings.managed}): "
                "it cannot be switched off in a session.",
            )
            return done
        why = box.switch(word == "on")
        if why is not None:
            await self.host.notice("warning", "The sandbox cannot be turned on here", f"{why}.")
            return done
        # The command tool says whether a call can ask to run outside.
        self._build()
        if word == "on":
            await self._tell(
                "info",
                "The sandbox is on for this session",
                box.policy.describe(self.cwd, box.how)
                + '\nTo keep it on, set "sandbox": true in ~/.locus/settings.json.',
            )
        else:
            await self._tell(
                "info",
                "The sandbox is off for this session",
                "Commands run on your machine as they are, and are put to you as your mode says.",
            )
        return done

    async def _artifacts_turn(self) -> TurnResult:
        """``/artifacts``: what the session produced for the person to take away."""
        produced = self.ledger.produced
        if not produced:
            await self.host.notice(
                "info",
                "Nothing recorded yet",
                "The agent records a file it made for you, the findings of a review "
                "(/review) and the sources of its research here.",
            )
            return TurnResult(stop_reason="end_turn")
        counts = [
            _many(len(produced.artifacts), "artifact") if produced.artifacts else "",
            ledger_mod.counted(produced.findings).lower()
            if produced.findings or produced.reviewed
            else "",
            _many(len(produced.sources), "source") if produced.sources else "",
        ]
        await self.host.notice(
            "info",
            "Produced: " + ", ".join(count for count in counts if count),
            ledger_mod.shown(produced, lambda path: _relative(path, self.cwd)),
        )
        return TurnResult(stop_reason="end_turn")

    # ----------------------------------------------------------- rewind --

    def _on_change(self, change: Any) -> None:
        """The harness is about to write a file: for the diff shown, and for undo."""
        self.gate.on_change(change)
        self.journal.record(change)

    async def _mark_turn(self, number: int, text: str) -> None:
        """Keep what ``/rewind`` needs to come back to the start of this turn."""
        try:
            state = await self.checkpointer.load(self.id)
            if state is not None:
                await self._snapshots.save(state, f"t{number}")
            dropped = self.journal.begin(
                rewind_mod.TurnMark(
                    turn=number,
                    label=_title(text),
                    at=now_iso(),
                    context_used=self.context_used,
                    had_state=state is not None,
                )
            )
            for old in dropped:
                await self._snapshots.delete(f"t{old}")
        except Exception:
            # Going back is a convenience: a turn never fails for the lack of it.
            log.debug("rewind mark not kept", exc_info=True)

    async def _rewind_turn(self, arguments: str) -> TurnResult:
        """``/rewind``: the turns that can be gone back to; ``/rewind <turn>`` goes back."""
        marks = self.journal.marks()
        wanted = arguments.strip().lower()
        if not marks:
            await self.host.notice("info", "Nothing to rewind", "No turn has been recorded yet.")
            return TurnResult(stop_reason="end_turn")
        if not wanted:
            listed = "; ".join(
                f'{mark.turn}: "{mark.label}"'
                + (f" ({_many(mark.changes, 'file change')})" if mark.changes else "")
                for mark in reversed(marks[-10:])
            )
            await self.host.notice(
                "info",
                "Turns you can go back to",
                f"{listed}. /rewind <number> goes back to before that turn; /rewind last "
                "undoes the latest.",
            )
            return TurnResult(stop_reason="end_turn")
        chosen = marks[-1] if wanted == "last" else None
        if chosen is None and wanted.isdigit():
            chosen = next((mark for mark in marks if mark.turn == int(wanted)), None)
        if chosen is None:
            await self.host.notice(
                "warning", "No such turn", "/rewind lists the turns you can go back to."
            )
            return TurnResult(stop_reason="end_turn")
        if self.jobs.running():
            await self.host.notice(
                "warning",
                "Not rewound",
                "A background agent is still working and may change files. /tasks stop ends it.",
            )
            return TurnResult(stop_reason="end_turn")
        try:
            if chosen.had_state:
                state = await self._snapshots.load(f"t{chosen.turn}")
                if state is None:
                    raise LookupError("the conversation as it was then is no longer on disk")
                await self.checkpointer.save(
                    state, self.id, metadata={"source": "rewind", "to": chosen.turn}
                )
            else:
                await self.checkpointer.delete(self.id)
        except Exception as exc:
            await self.host.notice("error", "Could not rewind", _error_text(exc))
            return TurnResult(stop_reason="end_turn", error=_error_text(exc))
        undone = await asyncio.to_thread(self.journal.undo, chosen.turn)
        for mark in marks:
            if mark.turn >= chosen.turn:
                with contextlib.suppress(Exception):
                    await self._snapshots.delete(f"t{mark.turn}")
        self.store.append("rewind", to=chosen.turn)
        self.context_used = chosen.context_used
        self.meta.context_used = chosen.context_used
        self.meta.updated_at = now_iso()
        self.store.save_meta(self.meta)
        left = [_relative(path, self.cwd) for path in undone.left]
        self._next_notes.clear()
        self._next_notes.append(prompt_mod.rewound_note(left))
        detail = f"{_many(len(undone.restored), 'file')} put back."
        if left:
            detail += f" Left as they are, changed since: {', '.join(left)}."
        detail += " What commands changed is not undone."
        title = f'Back to before turn {chosen.turn}: "{chosen.label}"'
        await self.host.notice("info", title, detail)
        self.store.append("notice", severity="info", title=title, text=detail)
        await self.host.usage(self.usage())
        return TurnResult(stop_reason="end_turn")

    # ------------------------------------------------------- background --

    def _background_usage(self, usage: dict[str, int] | None, cost: float | None) -> None:
        """A background subagent made a model call: it counts like any other."""
        if usage:
            self.tokens.add(_tokens(usage))
            self.meta.tokens = self.tokens.as_dict()
        self._spend(usage, reported=cost)

    async def _background_done(self, job: background.Job) -> None:
        """A background subagent ended: tell the person, and the agent next turn."""
        word = {"done": "finished", "failed": "stopped early", "stopped": "was stopped"}
        title = f"Background agent {word.get(job.status, 'ended')}: {job.description}"
        calls = f"{job.tool_calls} tool call{'' if job.tool_calls == 1 else 's'}"
        detail = f"{job.id} · {calls} · {job.seconds:.0f}s"
        severity = "info" if job.status == "done" else "warning"
        await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
        self.store.append("notice", severity=severity, title=title, text=detail)
        await self.host.usage(self.usage())
        if self._turn is None and not self._busy:
            await self._wake_for_background()

    async def _wake_for_background(self, *, command: bool = False) -> None:
        """Background work ended and nobody is working: ask for a turn about it.

        A subagent the person stopped is not news. A running turn is not
        interrupted: the wake is raised when it ends, if the agent has not
        read the report by then.
        """
        if not self.can_wake or self.settings.wake.get("background") is False:
            return
        ended = [job for job in self.jobs.unread() if job.status != "stopped"]
        if not ended and not command:
            return
        names = ", ".join(job.id for job in ended)
        await self.waker.background(
            "Going on: background work ended",
            prompt_mod.BACKGROUND_WAKE,
            names if names else "",
        )

    def _background_notes(self) -> list[str]:
        """What ended in the background since the agent last looked, for the next turn."""
        notes = []
        for job in self.jobs.unread():
            report = render.cap(self.jobs.report(job), REPORT_NOTE_CHARS, REPORT_NOTE_CHARS // 2)
            notes.append(prompt_mod.background_report(job.id, job.description, job.status, report))
        watch = self._shell_watch
        for ended in watch.look() if watch is not None else []:
            notes.append(_shell_note(ended))
        return notes

    def _watch_background(self) -> None:
        """The turn is over: keep an eye on the commands it left running."""
        watch = self._shell_watch
        if watch is None:
            return
        # Commands that ended during the turn ended in front of the agent.
        watch.look()
        if watch.watching and (self._watcher is None or self._watcher.done()):
            self._watcher = asyncio.get_running_loop().create_task(self._watch_shells())

    async def _watch_shells(self) -> None:
        """While nobody is working, say when a background command exits."""
        watch = self._shell_watch
        while watch is not None and watch.watching:
            await asyncio.sleep(WATCH_SECONDS)
            if self._turn is not None or self._busy:
                return  # the turn that is starting looks for itself
            for ended in watch.look():
                self._next_notes.append(_shell_note(ended))
                title = f"Background command exited with code {ended.exit_code}"
                detail = f"{ended.handle} · {render.one_line(ended.command, 100)}"
                severity = "info" if ended.exit_code == 0 else "warning"
                await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
                self.store.append("notice", severity=severity, title=title, text=detail)
                await self._wake_for_background(command=True)

    # --------------------------------------------------------- worktrees --

    async def enter_worktree(self, name: str = "") -> str:
        """Move the session into a worktree of its own. Returns what happened, in words.

        In the middle of a turn the tools follow at once; the agent itself (its
        instructions, the project's settings) is built for the new folder when
        the turn ends.
        """
        if self.worktree is not None:
            raise worktree_mod.WorktreeError(
                f"this session already works in the worktree {self.worktree.name}. Leave it first."
            )
        made = worktree_mod.create(self.cwd, name.strip() or None)
        origin = self.cwd
        self.meta.origin = str(origin)
        await self._relocate(worktree_mod.place(origin, made))
        how = "a new worktree" if made.created else "the worktree"
        said = (
            f"Now working in {how} {made.name}: {self.cwd}, on branch {made.branch}. Every "
            f"path and every command is there from here on. The checkout you left is {origin}."
        )
        if made.note:
            said += f" Note: {made.note}."
        await self._tell("info", f"Moved into the worktree {made.name}", f"{self.cwd}")
        return said

    async def exit_worktree(self, action: str = "keep", discard: bool = False) -> str:
        """Go back to the folder the session left. Returns what happened, in words."""
        worktree = self.worktree
        if worktree is None:
            raise worktree_mod.WorktreeError("this session is not in a worktree")
        if not self.meta.origin:
            raise worktree_mod.WorktreeError(
                f"this session was started in the worktree {worktree.name}: it is kept or "
                "removed when the session ends"
            )
        action = action.strip().lower() or "keep"
        if action not in ("keep", "remove"):
            raise worktree_mod.WorktreeError('action is "keep" or "remove"')
        held = worktree_mod.state(worktree)
        if action == "remove":
            if not held.clean and not discard:
                raise worktree_mod.HoldsWorkError(f"{worktree.name} has {held.describe()}")
            try:
                running = [job for job in self.backend.list_background() if job.running]
            except Exception:
                running = []
            if running:
                raise worktree_mod.WorktreeError(
                    f"{_many(len(running), 'command')} still running in the background "
                    "would lose the folder under them: stop them first"
                )
        origin = Path(self.meta.origin)
        if not origin.is_dir():
            origin = worktree.repo
        self.meta.origin = ""
        await self._relocate(origin)
        if action == "keep":
            said = (
                f"The worktree {worktree.name} is kept at {worktree.path}, on branch "
                f"{worktree.branch or '(none)'}: {held.describe()}."
            )
        elif worktree_mod.open_sessions(worktree.path):
            said = f"The worktree {worktree.name} is kept: another session is open in it."
        else:
            said = worktree_mod.remove(origin, worktree.name, force=discard)
        await self._tell("info", f"Back in {origin}", said)
        return f"Back in {origin}: every path and every command is there from here on. {said}"

    def _isolated_make(self) -> background.Isolated:
        """A git worktree for one subagent, and the tools that work in it.

        The file and command tools are made again for that folder, behind a
        gate that follows the session's: the same person is asked, in the
        same mode, and paths are weighed from the worktree. Tools that do not
        depend on the folder (the web, the docs, MCP servers) are the session's.
        """
        made = worktree_mod.create(self.cwd, f"agent-{uuid.uuid4().hex[:6]}")
        backend = Workspace(made.path, env=self.settings.env)
        backend.box = self.shellbox
        gate = self.gate.follower(
            made.path, rules_from_settings(self.settings.permissions, made.path, [])
        )
        harness = build_harness(
            backend,
            tools=self._harness_names,
            wrap=_harness_wrap(gate, self.shellbox),
            config=HarnessConfig(
                on_change=gate.on_change,
                environment="local",
                vision=bool(self._model_info and self._model_info.vision),
                result_store=self.store.results(),
            ),
        )
        gate.harness = harness
        tools = [*harness.tools, background.make_wait_shell(backend)]
        tools_mod.make_portable(tools)
        own = {tool.name for tool in tools}
        tools.extend(
            tool
            for tool in self._subagent_pool
            if tool.name not in own and tool.name not in FOLDER_BOUND
        )
        place = background.Isolated(
            name=made.name,
            path=made.path,
            branch=made.branch,
            repo=made.repo,
            tools=tools,
            backend=backend,
        )
        self._isolated.append(place)
        return place

    def _isolated_end(self, place: background.Isolated) -> str:
        """A subagent that had a worktree ended: what the agent is told about it."""
        worktree = worktree_mod.Worktree(place.name, place.path, place.branch, place.repo)
        try:
            held = worktree_mod.state(worktree)
            if held.clean:
                worktree_mod.remove(place.repo, place.name)
                return prompt_mod.ISOLATED_CLEAN
        except worktree_mod.WorktreeError as exc:
            return prompt_mod.ISOLATED_UNREAD.format(path=place.path, why=exc)
        return prompt_mod.ISOLATED_LEFT.format(
            path=place.path, branch=place.branch, held=held.describe()
        )

    def _isolated_again(self, place: background.Isolated) -> None:
        """The subagent is continued: its worktree is made again when it is gone."""
        if not place.path.is_dir():
            worktree_mod.create(place.repo, place.name)

    async def _relocate(self, target: Path) -> None:
        """Work in ``target`` from here on, in the middle of a turn or between two."""
        target = target.resolve()
        self.cwd = target
        self.meta.cwd = str(target)
        self.backend.move(target)
        self.gate.move(target, rules_from_settings(self.settings.permissions, target, []))
        self._files = FileIndex(target)
        self.worktree = worktree_mod.describe(target) if git_root(target) is not None else None
        self.store.save_meta(self.meta)
        self._moved = True
        await self.host.moved(str(target))

    async def _resettle(self) -> None:
        """The session moved: read the new folder's settings and build the agent for it."""
        self._moved = False
        self.settings = load_settings(self.cwd)
        self.problems = list(self.settings.problems)
        if self.servers is not None:
            # A language server answers for the folder it was started in.
            with contextlib.suppress(Exception):
                await self.servers.close()
            self.servers = None
        self._servers_found = False
        self._build()
        await self.host.commands(self.command_infos())

    async def _worktree_turn(self, arguments: str) -> TurnResult:
        """``/worktree``: where the session is; ``enter`` and ``exit`` move it."""
        words = arguments.split()
        verb = words[0].lower() if words else ""
        try:
            if verb == "enter":
                await self.enter_worktree(words[1] if len(words) > 1 else "")
            elif verb in ("exit", "leave"):
                how = words[1].lower() if len(words) > 1 else "keep"
                if how not in ("keep", "remove", "discard"):
                    raise worktree_mod.WorktreeError("/worktree exit takes keep, remove or discard")
                await self.exit_worktree(
                    "keep" if how == "keep" else "remove", discard=how == "discard"
                )
            elif verb:
                raise worktree_mod.WorktreeError(
                    "/worktree takes enter [name] or exit [keep | remove | discard]"
                )
            else:
                await self._worktree_shown()
        except worktree_mod.WorktreeError as exc:
            text = str(exc)
            if isinstance(exc, worktree_mod.HoldsWorkError):
                text += (
                    ". /worktree exit keeps it; /worktree exit discard removes it with that work"
                )
            await self.host.notice("warning", "Worktree", text[:1].upper() + text[1:] + ".")
        if self._moved:
            await self._resettle()
        return TurnResult(stop_reason="end_turn")

    async def _worktree_shown(self) -> None:
        worktree = self.worktree
        if worktree is None:
            try:
                others = [found.name for found, _ in worktree_mod.listing(self.cwd)]
            except worktree_mod.WorktreeError:
                others = []
            known = f" Worktrees of this repository: {', '.join(others)}." if others else ""
            await self.host.notice(
                "info",
                "This session is in the main checkout",
                f"/worktree enter [name] moves it into a worktree of its own.{known}",
            )
            return
        try:
            held = worktree_mod.state(worktree).describe()
        except worktree_mod.WorktreeError:
            held = "its state cannot be read"
        back = (
            f"/worktree exit goes back to {self.meta.origin}; add remove to delete the worktree."
            if self.meta.origin
            else "The session was started in it: it is kept or removed when the session ends."
        )
        await self.host.notice(
            "info",
            f"In the worktree {worktree.name}",
            f"{worktree.path}, branch {worktree.branch or '(none)'}: {held}. {back}",
        )

    def _leave_worktree(self) -> list[str]:
        """The session is ending in a worktree it moved into: what becomes of it.

        One nothing was changed in is removed and the session is back where it
        was. One that holds work is kept, and the session opens in it again.
        """
        worktree = self.worktree
        if worktree is None or not self.meta.origin or not worktree.ours:
            return []
        try:
            if worktree_mod.open_sessions(worktree.path) or not worktree_mod.state(worktree).clean:
                held = worktree_mod.state(worktree).describe()
                branch = f"branch {worktree.branch}" if worktree.branch else "no branch"
                return [
                    f"Worktree {worktree.name} is kept: {worktree.path}",
                    f"  {branch}: {held}",
                    f"  Go back to it:  locus --resume {self.id}",
                    f"  Remove it:      locus worktree remove {worktree.name}",
                ]
            origin = self.meta.origin
            self.meta.cwd, self.meta.origin = origin, ""
            self.store.save_meta(self.meta)
            worktree_mod.remove(Path(origin), worktree.name)
        except (worktree_mod.WorktreeError, OSError) as exc:
            return [f"Worktree {worktree.name} is kept at {worktree.path} ({exc})."]
        return [f"Worktree {worktree.name} removed: nothing was changed in it."]

    # ------------------------------------------------------------ loops --

    async def _send_wake(self, wake: wake_mod.Wake, withdrawn: bool) -> None:
        await self.host.wake(wake.id, wake.title, withdrawn=withdrawn)

    async def _not_scheduled(self, woke: wake_mod.Wake, name: str) -> TurnResult:
        """A scheduled prompt names a command only a person runs: it is not run."""
        entry = woke.entry
        if entry is not None and self.waker.holds(entry):
            await self.waker.remove(entry)
        await self._tell(
            "warning",
            f"{woke.title} was not run",
            f"Its prompt is /{name}, which only you can run. The schedule was ended.",
        )
        return TurnResult(stop_reason="end_turn")

    async def _loop_turn(self, arguments: str, typed: str) -> TurnResult:
        """``/loop``: run a prompt again and again; list and end what is scheduled."""
        done = TurnResult(stop_reason="end_turn")
        if not self.can_wake:
            off = self.settings.wake.get("enabled") is False
            await self.host.notice(
                "warning",
                "Loops are not available here",
                "They are turned off in the settings (wake)."
                if off
                else "This client cannot be asked to start a turn.",
            )
            return done
        words = arguments.split()
        if not words or words[0] == "list":
            lines = self.waker.lines()
            await self.host.notice(
                "info",
                f"Scheduled: {len(lines)}",
                "; ".join(lines)
                or "Nothing is scheduled. /loop 5m <prompt> runs a prompt every five minutes; "
                "/loop <prompt> lets the agent choose the pace.",
            )
            return done
        if words[0] == "stop":
            return await self._loop_stop(words[1] if len(words) > 1 else "all")
        seconds, prompt = wake_mod.split_interval(arguments)
        named = commands_mod.split_command(prompt)
        if named is not None and named[0] in _PERSON_ONLY:
            await self.host.notice(
                "warning", "Not a prompt to loop", f"/{named[0]} is run by you, once."
            )
            return done
        try:
            entry = self.waker.add(prompt, by=wake_mod.BY_YOU, every=seconds, paced=seconds is None)
        except wake_mod.ScheduleError as exc:
            reason = str(exc)
            await self.host.notice(
                "warning", "Could not start the loop", f"{reason[:1].upper()}{reason[1:]}."
            )
            return done
        woke = self.waker.begin(entry)
        try:
            return await self._prompt(
                [{"type": "text", "text": entry.prompt}], woke=woke, typed=typed
            )
        finally:
            if self.waker.running is woke:  # the round ended before it began
                await self.waker.finished(woke, stopped=False, failed=False)

    # -------------------------------------------------------------- goal --

    def _set_goal(self, text: str | None) -> None:
        """Set the session's goal, or drop it, and save that."""
        self.goal = goal_mod.Goal(text) if text else None
        self.meta.goal = text or ""
        self.store.save_meta(self.meta)

    async def _goal_turn(self, arguments: str, typed: str) -> TurnResult:
        """``/goal``: set a condition to work toward until it is met; show it; drop it."""
        done = TurnResult(stop_reason="end_turn")
        asked = arguments.strip()
        if not asked:
            if self.goal is None:
                await self.host.notice(
                    "info",
                    "No goal is set",
                    "/goal <condition> sets one, and the agent works until a check says it "
                    "is met: /goal every test in tests/ passes",
                )
            else:
                await self.host.notice(
                    "info",
                    "Goal",
                    f"{self.goal.text} — {self.goal.status()}. /goal clear drops it.",
                )
            return done
        if asked.lower() in goal_mod.CLEAR_WORDS:
            if self.goal is None:
                await self.host.notice("info", "No goal is set")
                return done
            self._set_goal(None)
            await self._tell(
                "info", "Goal cleared", "The agent stops when its turn ends, as usual."
            )
            return done
        named = commands_mod.split_command(asked)
        if named is not None:
            await self.host.notice(
                "warning",
                "Not a goal",
                f"A goal is a condition in words, not the command /{named[0]}.",
            )
            return done
        text = goal_mod.clean(asked)
        self._set_goal(text)
        checker = goal_mod.judge_model(self.settings, self.meta.model)
        limit = goal_mod.checks_per_turn(self.settings)
        return await self._prompt(
            [{"type": "text", "text": goal_mod.START.format(goal=text)}],
            typed=typed,
            announce=(
                "Goal set",
                f"{text} — checked by {checker} when the agent stops, up to {limit} times a "
                "turn. Esc stops the work; /goal clear drops the goal.",
            ),
        )

    async def _goal_next(self, turn: _Turn) -> str | None:
        """Check the goal where the agent stopped. Returns what sends it on, or ``None``."""
        goal = self.goal
        if (
            goal is None
            or turn.stop != "end_turn"
            or turn.error is not None
            or turn.looped
            or self._stopped.is_set()
        ):
            return None
        await self._flush_text(turn)
        wanted = goal_mod.judge_model(self.settings, self.meta.model)
        if self._judge is None or self._judge.name != wanted:
            self._judge = goal_mod.Judge(wanted, self.settings)
        state = await self.agent.get_state(self.id)
        try:
            verdict, usage = await self._judge.check(
                goal.text, list(getattr(state, "messages", None) or []), turn.last_text
            )
        except goal_mod.GoalError as exc:
            reason = str(exc)
            await self._tell(
                "warning",
                "The goal could not be checked",
                f"{reason[:1].upper()}{reason[1:]}. It stays set: /goal shows it.",
            )
            return None
        self.count_usage(usage, self._judge.name)
        goal.checks += 1
        goal.last = verdict
        turn.goal = verdict
        if verdict.met:
            self._set_goal(None)
            await self._tell("info", "Goal met", verdict.reason)
            return None
        if verdict.blocked:
            await self._tell("info", "The goal waits for you", verdict.reason)
            return None
        turn.goal_checks += 1
        limit = goal_mod.checks_per_turn(self.settings)
        if turn.goal_checks >= limit:
            await self._tell(
                "warning",
                f"Goal not met after {limit} check{'s' if limit != 1 else ''}",
                f"{verdict.reason} Send a message to go on, or /goal clear to drop it.",
            )
            return None
        await self._tell(
            "info", f"Goal not met yet (check {turn.goal_checks} of {limit})", verdict.reason
        )
        return goal_mod.GO_ON.format(reason=verdict.reason, goal=goal.text)

    async def _loop_stop(self, name: str) -> TurnResult:
        done = TurnResult(stop_reason="end_turn")
        if name == "all":
            count = await self.waker.clear()
            if count:
                await self._tell("info", "Stopped", f"{_many(count, 'schedule')} ended.")
            else:
                await self.host.notice("info", "Nothing is scheduled", "")
            return done
        entry = self.waker.find(name)
        if entry is None:
            await self.host.notice("info", f"Nothing is scheduled as {name}", "/loop lists them.")
            return done
        await self.waker.remove(entry)
        await self._tell("info", f"Stopped {entry.title}", "")
        return done

    async def _tasks_turn(self, arguments: str) -> TurnResult:
        """``/tasks``: what is running in the background; ``/tasks stop`` ends it."""
        words = arguments.split()
        if words and words[0] == "stop":
            return await self._tasks_stop(words[1] if len(words) > 1 else "")
        if words and words[0] == "tell":
            name = words[1] if len(words) > 1 else ""
            return await self._tasks_tell(name, arguments.partition(name)[2] if name else "")
        jobs = [job.line() for job in self.jobs.all()]
        try:
            shells = [status.describe() for status in self.backend.list_background()]
        except Exception:
            shells = []
        listed = "; ".join([*jobs, *shells])
        count = len(self.jobs.running()) + sum(" is running " in line for line in shells)
        await self.host.notice(
            "info",
            f"Background: {count} running",
            listed or "Nothing has been started in the background.",
        )
        return TurnResult(stop_reason="end_turn")

    async def _tasks_tell(self, name: str, message: str) -> TurnResult:
        """``/tasks tell <id> <message>``: the person's word to a background agent."""
        job = self.jobs.find(name) if name else None
        if job is None or not message.strip():
            known = ", ".join(j.id for j in self.jobs.all()) or "none has been started"
            await self.host.notice(
                "info", "Usage: /tasks tell <id> <message>", f"Background agents: {known}."
            )
            return TurnResult(stop_reason="end_turn")
        said = self.jobs.send(job, message)
        severity = "warning" if said.startswith(("Nothing", "refused")) else "info"
        await self.host.notice(severity, said, "")  # type: ignore[arg-type]
        return TurnResult(stop_reason="end_turn")

    async def _tasks_stop(self, name: str) -> TurnResult:
        if name in ("", "all"):
            chosen = self.jobs.running()
        else:
            job = self.jobs.find(name)
            chosen = [job] if job is not None and job.running else []
        if not chosen:
            what = "No background agent is running" if name in ("", "all") else f"No running {name}"
            await self.host.notice("info", what, "/tasks lists them.")
            return TurnResult(stop_reason="end_turn")
        for job in chosen:
            await self.jobs.stop(job)
        await self.host.notice("info", "Stopped", ", ".join(job.id for job in chosen))
        return TurnResult(stop_reason="end_turn")

    async def _export_turn(self, arguments: str) -> TurnResult:
        """``/export``: the conversation as a Markdown file in the workspace."""
        from locus_code.engine import export

        entries = self.store.shown()
        if not any(entry.get("kind") in ("user", "assistant") for entry in entries):
            await self.host.notice("info", "Nothing to export yet", "The conversation is empty.")
            return TurnResult(stop_reason="end_turn")
        named = arguments.strip()
        target = Path(named).expanduser() if named else Path(export.default_name(self.meta.title))
        if not target.is_absolute():
            target = self.cwd / target
        if named and target.exists():
            await self.host.notice(
                "warning", "Not exported", f"{_short(target)} already exists. Name another file."
            )
            return TurnResult(stop_reason="end_turn")
        target = export.free_path(target)
        text = export.to_markdown(
            entries,
            title=self.meta.title,
            facts={
                "Session": self.id,
                "Folder": str(self.cwd),
                "Model": self.meta.model,
                "Started": self.meta.created_at,
                "Exported": now_iso(),
            },
            produced=ledger_mod.shown(self.ledger.produced, lambda path: _relative(path, self.cwd)),
        )
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            await self.host.notice("error", "Could not export", _error_text(exc))
            return TurnResult(stop_reason="end_turn", error=_error_text(exc))
        await self.host.notice("info", "Exported", f"{_short(target)} · {len(text):,} characters")
        return TurnResult(stop_reason="end_turn")

    async def fork(self, title: str = "") -> SessionMeta:
        """Save the conversation so far as a second session. Returns the new one.

        The copy has what the person saw and what the model remembers, under
        its own id; this session goes on as before, and the two share nothing
        from here. The audit log is not copied: it records what was decided
        in this session.
        """
        copy = SessionStore(self.cwd, new_session_id())
        state = await self.agent.get_state(self.id)
        copy.dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            shutil.copyfile(self.store.transcript_path, copy.transcript_path)
        if state is not None:
            await FileCheckpointer(copy.checkpoints_dir).save(
                state, copy.session_id, metadata={"source": "fork", "of": self.id}
            )
        named = " ".join(title.split()) or f"{self.meta.title or 'Session'} (fork)"
        meta = replace(
            self.meta,
            session_id=copy.session_id,
            title=named[:TITLE_MAX_CHARS],
            tokens=dict(self.meta.tokens),
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        copy.save_meta(meta)
        if copy.problem:
            raise OSError(copy.problem)
        return meta

    async def _fork_turn(self, title: str) -> TurnResult:
        """``/fork``: keep a copy of the conversation as it stands."""
        if not self.meta.turns:
            await self.host.notice(
                "info", "Nothing to fork yet", "The conversation has not started."
            )
            return TurnResult(stop_reason="end_turn")
        try:
            made = await self.fork(title)
        except Exception as exc:
            await self.host.notice("error", "Could not fork", _error_text(exc))
            return TurnResult(stop_reason="end_turn", error=_error_text(exc))
        await self.host.notice(
            "info",
            "Forked",
            f'The conversation so far is saved as "{made.title}". This session goes on; open '
            f"the copy with /resume, or with: locus --resume {made.session_id}",
        )
        return TurnResult(stop_reason="end_turn")

    async def _login_turn(self, arguments: str) -> TurnResult:
        """``/login``: connect a model provider, then offer to move this session to it."""
        done = TurnResult(stop_reason="end_turn")
        words = arguments.split()
        signed = login_mod.summary(connections.status(self.settings))
        if words and words[0] in ("status", "list"):
            await self.host.notice("info", "Signed in", " · ".join(signed))
            return done
        host = self._raw_host
        if not (getattr(host, "can_ask", False) and getattr(host, "can_secret", False)):
            # A key typed here would be shown, or kept in a log.
            await self.host.notice(
                "info",
                "Sign in from a terminal",
                "Run `locus login` in a terminal, then choose a model of the provider with "
                "/model. " + " · ".join(signed),
            )
            return done
        outcome = await login_mod.login(_HostPrompter(host), provider=words[0] if words else "")
        made = outcome.connection
        if made is None:
            await self.host.notice("info", "Not signed in", outcome.message)
            return done
        pinned = sorted(
            key
            for key, value in self.settings.providers.get(made.name, {}).items()
            if key in made.kwargs() and made.kwargs()[key] != value
        )
        await self.host.notice(
            "info",
            outcome.message,
            f"Its models are written {made.name}:<model>; /model lists them."
            + (
                f" The settings file sets {', '.join(pinned)} for {made.name}, and that is "
                "what is used."
                if pinned
                else ""
            ),
        )
        current = self.meta.model
        if models.provider_of(current) == made.name:
            # The session is on this provider: it works with the new sign-in from here.
            try:
                self._build()
            except Exception as exc:
                await self.host.notice("warning", "The sign-in is not in use yet", str(exc))
        elif outcome.model:
            move = await host.ask(
                "",
                [
                    Question(
                        f"Move this session to {outcome.model}?",
                        "Model",
                        False,
                        [
                            {"label": "Yes", "description": f"Continue on {outcome.model}"},
                            {"label": "No", "description": f"Stay on {current}"},
                        ],
                    )
                ],
            )
            if move and move[0].strip() == "Yes":
                try:
                    await self.set_model(outcome.model)
                except Exception as exc:
                    await self.host.notice(
                        "warning", f"Could not move to {outcome.model}", str(exc)
                    )
        # The model list has the provider's models in it now.
        await self.host.model(self.meta.model)
        return done

    async def _logout_turn(self, arguments: str) -> TurnResult:
        """``/logout``: forget a stored sign-in."""
        done = TurnResult(stop_reason="end_turn")
        stored = connections.load()
        name = arguments.strip()
        if not name:
            if not stored:
                await self.host.notice(
                    "info", "Nothing to sign out of", "No sign-in is stored on this machine."
                )
                return done
            if len(stored) == 1:
                name = next(iter(stored))
            else:
                host = self._raw_host
                if not getattr(host, "can_ask", False):
                    await self.host.notice(
                        "info", "Say which", "/logout <name>: " + ", ".join(sorted(stored))
                    )
                    return done
                picked = await _HostPrompter(host).choose(
                    "Which sign-in should be removed?",
                    [
                        login_mod.Option(item.name, connections.describe(item))
                        for item in stored.values()
                    ],
                    header="Sign out",
                )
                if picked is None:
                    return done
                name = picked.strip()
        target = connections.get(name)
        if target is None:
            spec = connections.provider(name)
            target = connections.get(spec.id) if spec is not None else None
        message = login_mod.logout(name)
        still = ""
        if target is not None and models.provider_of(self.meta.model) == target.name:
            still = (
                f"This session keeps running on {self.meta.model} until it ends; "
                "/model moves it to another."
            )
        await self.host.notice("info", message, still)
        await self.host.model(self.meta.model)
        return done

    async def _trust_turn(self) -> TurnResult:
        """``/trust``: put this folder's own settings in force."""
        if self.settings.trusted or not self.settings.withheld:
            await self.host.notice(
                "info",
                "Nothing to trust",
                "This folder's settings hold nothing back.",
            )
            return TurnResult(stop_reason="end_turn")
        folder = git_root(self.cwd) or self.cwd
        withheld = list(self.settings.withheld)
        settings_mod.trust(folder)
        self.settings = load_settings(self.cwd)
        self.problems = list(self.settings.problems)
        # The commands the agent runs get the project's environment from now on.
        with contextlib.suppress(Exception):
            self.backend._stop()
        self.backend = Workspace(self.cwd, env=self.settings.env)
        self._build()
        await self._connect()
        wanted_mode = self.settings.default_mode
        if wanted_mode in MODE_IDS and wanted_mode != self.meta.mode and self.meta.turns == 0:
            await self.set_mode(wanted_mode)
        detail = ("Now in force: " + "; ".join(withheld) + ".") if withheld else ""
        wanted = self.settings.model
        if wanted and wanted != self.meta.model:
            stays = f" This session stays on {self.meta.model}: /model {wanted} switches it."
            if self.meta.turns == 0 and not self._model_named:
                # Nothing has been said yet and nobody named a model: the
                # folder's choice is the one that would have started it.
                try:
                    await self.set_model(wanted)
                except Exception as exc:
                    detail += f" The model stays {self.meta.model}: {_error_text(exc)}"
            else:
                # A conversation does not change model by itself.
                detail += stays
        await self.host.notice("info", f"Trusted {folder}", detail.strip())
        await self.host.commands(self.command_infos())
        return TurnResult(stop_reason="end_turn")

    async def close(self) -> list[str]:
        """Stop what is running and release the workspace.

        Returns what the person has to be told as the session ends: lines for
        the terminal, after the interface is gone.
        """
        self.cancel()
        if self._watcher is not None:
            self._watcher.cancel()
        for asking in list(self._asked.values()):
            asking.cancel()
        for checking in list(self._checks):
            checking.cancel()
        await self.waker.close()
        await self.jobs.close()
        if self.servers is not None:
            await self.servers.close()
        self.backend.interrupt()
        await self._lifecycle("SessionEnd", {"reason": "exit"})
        self.store.release()
        await extras.close_mcp(self._mcp_clients)
        self._mcp_clients = []
        if self.browser is not None:
            await self.browser.close()
        if self.reviewer is not None:
            await self.reviewer.close()
        self.shellbox.close()
        with contextlib.suppress(Exception):
            self.backend._stop()
        for place in self._isolated:
            with contextlib.suppress(Exception):
                place.backend._stop()
        try:
            return self._leave_worktree()
        except Exception:
            log.debug("the worktree was not looked at", exc_info=True)
            return []


# ------------------------------------------------------------------ helpers --


def _title(text: str) -> str:
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= 60 else line[:59] + "…"


def _relative(path: str, cwd: Path) -> str:
    if path.startswith("file://"):
        from urllib.parse import unquote, urlparse

        path = unquote(urlparse(path).path)
    candidate = Path(path)
    if candidate.is_absolute():
        with contextlib.suppress(ValueError):
            return candidate.resolve().relative_to(cwd.resolve()).as_posix()
        return str(candidate)
    return candidate.as_posix()


def _short(path: Path) -> str:
    """``path`` as a person writes it: ``~`` for their home folder."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def _many(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _shell_note(ended: Any) -> str:
    """What the next turn is told about a background command that has exited."""
    return prompt_mod.SHELL_EXITED.format(
        handle=ended.handle,
        command=render.one_line(ended.command, 160),
        code=ended.exit_code,
        seconds=ended.elapsed_s,
    )


def _tokens(usage: dict[str, int]) -> Tokens:
    """A model call's usage as a tally.

    Providers count a cached prompt in two ways. OpenAI-style usage has it
    inside ``prompt_tokens`` and says how much of that was cached. Claude
    reports what it read from and wrote to the cache next to
    ``prompt_tokens``, which is then only the part that was not cached: the
    prompt is the three together.
    """

    def count(key: str) -> int:
        return int(usage.get(key, 0) or 0)

    read, written = count("cache_read_input_tokens"), count("cache_creation_input_tokens")
    return Tokens(
        input=count("prompt_tokens") + read + written,
        output=count("completion_tokens"),
        cached=count("cached_tokens") or read,
    )


def _error_text(exc: BaseException) -> str:
    text = str(exc).strip() or type(exc).__name__
    return text if len(text) <= 1200 else text[:1200] + "…"


def _plan_status(status: str) -> Any:
    return status if status in ("pending", "in_progress", "completed") else "pending"


def _view_dict(view: ToolView) -> dict[str, Any]:
    data = asdict(view)
    # A transcript is for showing again, not for redoing: keep it small.
    for diff in data.get("diffs", []):
        for key in ("old", "new"):
            value = diff.get(key)
            if isinstance(value, str) and len(value) > 200_000:
                diff[key] = value[:200_000]
    return data


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The objects in ``value``, when it is a list; a saved line can hold anything."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _view_from(data: dict[str, Any]) -> ToolView | None:
    try:
        diffs = [Diff(**d) for d in _dicts(data.get("diffs"))]
        fields = {
            k: v for k, v in data.items() if k in ToolView.__dataclass_fields__ and k != "diffs"
        }
        return ToolView(diffs=diffs, **fields)
    except TypeError:
        return None


def _plain(record: Any) -> Any:
    """An audit record as JSON-ready data."""
    for method in ("model_dump", "to_dict", "as_dict"):
        dump = getattr(record, method, None)
        if callable(dump):
            try:
                return dump(mode="json") if method == "model_dump" else dump()
            except TypeError:
                return dump()
    if hasattr(record, "__dataclass_fields__"):
        return asdict(record)
    return record if isinstance(record, dict | list | str | int | float | bool) else str(record)
