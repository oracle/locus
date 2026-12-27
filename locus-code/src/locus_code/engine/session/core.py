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
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from locus.agent import Agent
from locus.agent.tasks import TaskRegistry
from locus.harness import Harness
from locus.memory.backends import FileCheckpointer
from locus.tools.structured_output import StructuredOutputTool

from locus_code.engine import (
    answercheck,
    autocheck,
    background,
    confine,
    dropped,
    knowledge,
    live,
    models,
    suggest,
    typed,
)
from locus_code.engine import browser as browser_mod
from locus_code.engine import commands as commands_mod
from locus_code.engine import goal as goal_mod
from locus_code.engine import keeper as keeper_mod
from locus_code.engine import ledger as ledger_mod
from locus_code.engine import lsp as lsp_mod
from locus_code.engine import memory as memory_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import remote as remote_mod
from locus_code.engine import rewind as rewind_mod
from locus_code.engine import sandbox as sandbox_mod
from locus_code.engine import telemetry as telemetry_mod
from locus_code.engine import wake as wake_mod
from locus_code.engine import worktree as worktree_mod
from locus_code.engine.instructions import Instruction
from locus_code.engine.permissions import (
    IN_BACKGROUND,
    PermissionGate,
)
from locus_code.engine.session import (
    answers,
    assembly,
    attachments,
    budgeting,
    bypass,
    effort_turns,
    events,
    fallbacks,
    forking,
    hooking,
    lifecycle,
    loops,
    mcpturn,
    media_made,
    metering,
    observing,
    overview,
    remoting,
    rewinding,
    sidedoors,
    signin,
    signing,
    skilluse,
    staged,
    suggestions,
    switches,
    tracing,
    turns,
    watching,
    worktrees,
)
from locus_code.engine.session.common import _Turn
from locus_code.engine.settings import Settings
from locus_code.engine.store import SessionMeta, SessionStore
from locus_code.engine.views import (
    Host,
    PermissionReply,
    PermissionRequest,
    Question,
    Tokens,
)
from locus_code.engine.workspace import (
    FileIndex,
    Workspace,
)


class _Attended:
    """The host, with every question answered "no" once the turn is stopped."""

    def __init__(
        self, host: Host, stopped: asyncio.Event, waiting: Callable[[str, str], None]
    ) -> None:
        self._host = host
        self._stopped = stopped
        #: Told what the person is about to be asked: a hook may tell them too.
        self._waiting = waiting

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
        if IN_BACKGROUND.get() or not self._stopped.is_set():
            # Only where the question is put: once the turn is stopped it is not.
            about = request.view.title or request.view.tool
            self._waiting(hooking.NEEDS_APPROVAL, f"Locus Code needs your approval: {about}")
        if IN_BACKGROUND.get():
            # A background subagent is not part of the turn that was stopped.
            return await self._host.permission(request)
        reply: PermissionReply = await self._race(
            self._host.permission(request), PermissionReply(option=None)
        )
        return reply

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        if not self._stopped.is_set():
            first = questions[0].question if questions else ""
            self._waiting(hooking.ASKS, f"Locus Code has a question: {first}")
        answers: list[str] | None = await self._race(self._host.ask(tool_call_id, questions), None)
        return answers


class Session:
    """One conversation. Build with :meth:`create` or :meth:`open`."""

    #: What a command of the session's own waits on while a person is busy
    #: elsewhere (a sign-in in the browser). Esc stops it.
    _own_wait: asyncio.Future[Any] | None = None

    #: The settings as they were read for the folder the session was in before
    #: it first moved to another one. A move keeps them.
    _settings_before_moves: Settings | None = None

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
        self.host: Host = cast("Host", _Attended(host, self._stopped, self._needs_person))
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
        self.jobs = background.Jobs(on_done=self._background_done)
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
        # Set by the first build, as the four above are. Declared here because
        # the methods that set them live in the modules of this package.
        self.harness: Harness
        self.shellbox: sandbox_mod.Sandbox
        self.docs: knowledge.LocusDocs
        self.system_prompt: str
        self._uses_locus: bool
        self._agent_names: list[str]
        self._tool_names: list[str] = []

    @property
    def mode(self) -> str:
        return self.meta.mode

    @property
    def model(self) -> str:
        return self.meta.model

    @property
    def context_size(self) -> int | None:
        return self._model_info.context_window if self._model_info else None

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

    budget = property(budgeting.budget)
    #: The id of the key the audit log is signed with (``""`` unsigned), and why
    #: no turn runs when a key is named that cannot be used.
    _audit_key: str = ""
    _audit_broken: str = ""
    #: Holds the results of a step to what fits in the window: ``engine.fitting``.
    _fitting: Any = None
    #: The traces of the session, where the settings name a collector.
    _tracing: telemetry_mod.Tracing | None = None
    #: The remote workspace the session works on; ``None`` on this machine's folder.
    remote: remote_mod.Target | None = None
    workdir = property(remoting.workdir)
    #: Why the spending limit ended the turn at work (``""`` while it has not),
    #: a rough count of what joined the conversation since the last model call,
    #: and why no turn runs at all (a limit nobody could read).
    _budget_hit: str = ""
    _budget_pending: int = 0
    _budget_broken: str = ""
    #: The fallback models behind the session's own, as the agent was last built.
    _fallback_names: tuple[str, ...] = ()
    #: The model each kind of subagent runs on, where its file names one; and
    #: how many calls each fallback model answered. Both are replaced whole,
    #: never changed in place.
    _subagent_models: dict[str, str] = {}  # noqa: RUF012
    _answered: dict[str, int] = {}  # noqa: RUF012

    @property
    def can_wake(self) -> bool:
        """Whether a turn can start without a message: the client can, and the settings allow."""
        able = bool(getattr(self._raw_host, "can_wake", False))
        return able and self.settings.wake.get("enabled") is not False

    @property
    def sees_pictures(self) -> bool:
        """Whether the session's model can be shown a picture."""
        return bool(self._model_info and self._model_info.vision)

    @property
    def bypass_offered(self) -> bool:
        """Whether this session may be put in the bypass-permissions mode."""
        return self._bypass_refusal() is None

    @property
    def _schedules_path(self) -> Path:
        return self.store.dir / "schedules.json"

    # Making a session and ending it: ``lifecycle``
    #: The loop the session runs on, noted when it starts. A hook's program
    #: runs in a worker thread and reports from there: what it has to say to
    #: the person goes to this loop.
    _loop: asyncio.AbstractEventLoop | None = None

    create = classmethod(lifecycle.create)
    open = classmethod(lifecycle.open_)
    _remembers = lifecycle._remembers
    _started = lifecycle._started
    _lifecycle = lifecycle._lifecycle
    _open_trail = signing._open_trail
    _signer = signing._signer
    audit_signing = signing.audit_signing
    _connect = lifecycle._connect
    _on_hook_run = lifecycle._on_hook_run
    _box = lifecycle._box
    _review = lifecycle._review
    close = lifecycle.close

    # Building what a session runs on: ``assembly``
    _build = assembly._build

    # What a session says about itself: ``overview``
    usage = overview.usage
    status = overview.status
    _sandbox_line = overview._sandbox_line
    command_infos = overview.command_infos
    announce = overview.announce
    tell_opening = overview.tell_opening

    # What can be changed while a session runs: ``switches``
    set_mode = switches.set_mode
    set_model = switches.set_model
    _drop_pictures = switches._drop_pictures

    # Bypass permissions: ``bypass``
    _bypass_refusal = bypass._bypass_refusal
    _start_in_bypass = bypass._start_in_bypass
    _confirm_bypass = bypass._confirm_bypass

    # A turn: ``turns``
    stop_turn = turns.stop_turn
    cancel = turns.cancel
    typed_waiting = turns.typed_waiting
    _take_typed = turns._take_typed
    ask_later = turns.ask_later
    _await_answer = turns._await_answer
    prompt = turns.prompt
    _no_turn = turns._no_turn
    _stopped_outside = turns._stopped_outside
    _unmanaged = signing._held
    wake = turns.wake
    _prompt = turns._prompt
    _too_long = turns._too_long
    _record_start = turns._record_start
    _keep_schedules = turns._keep_schedules
    _saved_schedules = turns._saved_schedules
    _heard = turns._heard
    _tell = turns._tell
    _settle = turns._settle
    _unsaved_hint = turns._unsaved_hint
    _tell_unsaved = turns._tell_unsaved
    _ingest = attachments._ingest
    _read_attachment = attachments._read_attachment

    # The agent's events turned into what the person sees: ``events``
    _on_event = events._on_event
    _on_chunk = events._on_chunk
    _count = events._count
    count_usage = events.count_usage
    _spend = events._spend
    _flush_text = events._flush_text
    _show_held = events._show_held
    _on_think = events._on_think
    _on_tool_start = events._on_tool_start
    _workspaces = events._workspaces
    _show_live = events._show_live
    _check_answer = events._check_answer
    _revise = answers._revise
    _check_later = answers._check_later
    _check_now = answers._check_now
    answer_checked = answers.answer_checked

    # The guess at the next message, and the examples before the first: ``suggestions``
    # What a session starts with: no guess, none at work, no examples read yet.
    # Each is set on the session itself once it is something.
    suggester: suggest.Suggester | None = None
    _suggesting: asyncio.Task[None] | None = None
    _guess_after: bool = False
    #: Whether this session said that a model nobody chose will guess.
    _suggestions_told: bool = False
    _examples: tuple[Path, list[str]] | None = None
    _remembered = suggestions._remembered
    _suggest_later = suggestions._suggest_later
    _suggest_now = suggestions._suggest_now
    _tell_suggesting = suggestions._tell_suggesting
    _unsuggest = suggestions._unsuggest
    _take_message = suggestions._take_message
    suggestion = suggestions.suggestion
    suggestion_choices = suggestions.suggestion_choices
    suggestion_model = suggestions.suggestion_model
    examples = suggestions.examples
    choose_suggestions = suggestions.choose_suggestions
    _suggest_turn = suggestions._suggest_turn
    _program_tool = staged._program_tool
    _workflows = staged._workflows
    _note_held_workflows = staged._note_held_workflows
    _workflow_tool = staged._workflow_tool
    _team_prompt = staged._team_prompt
    _workflow_prompt = staged._workflow_prompt
    inner_started = events.inner_started
    inner_ended = events.inner_ended
    _output_tool = events._output_tool
    _comes_back = events._comes_back
    _watch_for_repeats = events._watch_for_repeats
    _on_tool_complete = events._on_tool_complete
    _publish_plan = events._publish_plan
    _on_subagent = events._on_subagent
    _on_terminate = events._on_terminate

    # The tools that make pictures, speech and video: ``media_made``
    _media_tools = media_made._media_tools
    _recorded = media_made._recorded
    _media_progress = media_made._media_progress

    # What reaches a session besides a prompt: ``sidedoors``
    replay = sidedoors.replay
    files = sidedoors.files
    shell = sidedoors.shell
    audit = sidedoors.audit
    compact = sidedoors.compact
    _compact_turn = sidedoors._compact_turn
    _rename_turn = sidedoors._rename_turn
    _skills_again = sidedoors._skills_again
    _keep_wanted = sidedoors._keep_wanted
    _keep_later = sidedoors._keep_later
    _keep_pass = sidedoors._keep_pass
    _memory_turn = sidedoors._memory_turn
    _sandbox_turn = sidedoors._sandbox_turn
    _artifacts_turn = sidedoors._artifacts_turn

    # Skills as a person meets them: ``skilluse``
    _skills_turn = skilluse._skills_turn
    _skill_prompt = skilluse._skill_prompt
    skill_infos = skilluse.skill_infos

    # How hard the model thinks, for this session: ``effort_turns``
    effort_levels = effort_turns.effort_levels
    effort_wanted = effort_turns.effort_wanted
    _wired = effort_turns._wired
    _child_model = effort_turns._child_model
    effort_held = effort_turns.effort_held
    effort_shown = effort_turns.effort_shown
    _effort_line = effort_turns._effort_line
    set_effort = effort_turns.set_effort
    _effort_refused = effort_turns._effort_refused
    _effort_turn = effort_turns._effort_turn
    choose_effort = effort_turns.choose_effort

    # Going back: ``rewinding``
    _on_change = rewinding._on_change
    _mark_turn = rewinding._mark_turn
    _rewind_turn = rewinding._rewind_turn

    # Background work as the session sees it: ``watching``
    _child_call = metering._child_call
    _background_done = watching._background_done
    _wake_for_background = watching._wake_for_background
    _background_notes = watching._background_notes
    _watch_background = watching._watch_background
    _watch_shells = watching._watch_shells

    # A session, or a subagent, in a git worktree of its own: ``worktrees``
    enter_worktree = worktrees.enter_worktree
    exit_worktree = worktrees.exit_worktree
    _isolated_make = worktrees._isolated_make
    _isolated_end = worktrees._isolated_end
    _isolated_again = worktrees._isolated_again
    _relocate = worktrees._relocate
    _resettle = worktrees._resettle
    _worktree_turn = worktrees._worktree_turn
    _worktree_shown = worktrees._worktree_shown
    _leave_worktree = worktrees._leave_worktree

    # Turns the session starts by itself: ``loops``
    _send_wake = loops._send_wake
    _not_scheduled = loops._not_scheduled
    _loop_turn = loops._loop_turn
    _set_goal = loops._set_goal
    _goal_turn = loops._goal_turn
    _goal_next = loops._goal_next
    _loop_stop = loops._loop_stop
    _tasks_turn = loops._tasks_turn
    _tasks_tell = loops._tasks_tell
    _tasks_stop = loops._tasks_stop

    # A session as a document, and a copy of a session: ``forking``
    _export_turn = forking._export_turn
    fork = forking.fork
    _fork_turn = forking._fork_turn

    # Signing in and out of a model provider, and trusting a project: ``signin``
    _login_turn = signin._login_turn
    _logout_turn = signin._logout_turn
    _trust_turn = signin._trust_turn

    # The models that answer when the session's own does not: ``fallbacks``
    _with_fallback = fallbacks._with_fallback
    _served_by = fallbacks._served_by
    _on_fallback = fallbacks._on_fallback
    fallback_status = fallbacks.fallback_status
    answered_by = fallbacks.answered_by

    # Traces of the session, at a collector the person names: ``tracing``
    _tracing_hook = tracing._tracing_hook
    _traces_failed = tracing._traces_failed
    _tracing_close = tracing._tracing_close
    telemetry_status = tracing.telemetry_status

    # Large old tool outputs as placeholders the agent reads back: ``observing``
    _observation_config = observing._observation_config
    _pack = observing._pack
    _recall_tool = observing._recall_tool
    _observation_archive = observing._observation_archive
    _copy_archive = observing._copy_archive
    observation_status = observing.observation_status

    # A workspace on another machine: ``remoting``
    _open_workspace = remoting._open_workspace
    _instructions = remoting._instructions
    _git_top = remoting._git_top

    # The hook events only a session fires: ``hooking``
    _settings_hooks = hooking._settings_hooks
    _subagent_stop = hooking._subagent_stop
    _needs_person = hooking._needs_person

    # The spending limit, what stops at it, and /budget: ``budgeting``
    budget_standing = budgeting.budget_standing
    budget_status = budgeting.budget_status
    budget_report = budgeting.budget_report
    budget_stopped = budgeting.budget_stopped
    set_budget = budgeting.set_budget
    _budget_out = budgeting._budget_out
    _budget_added = budgeting._budget_added
    _budget_watch = budgeting._budget_watch
    _budget_ending = budgeting._budget_ending
    _over_budget = budgeting._over_budget
    _budget_at_start = budgeting._budget_at_start
    _budget_turn = budgeting._budget_turn

    # The MCP servers, listed, added, signed in to and removed: ``mcpturn``
    _mcp_turn = mcpturn._mcp_turn
