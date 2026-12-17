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
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

from locus.agent import Agent
from locus.control import AuditTrail, PermissionRules
from locus.harness import DEFAULT_TOOLS, PATCH_TOOLS, HarnessConfig, build_harness
from locus.memory.backends import FileCheckpointer

from locus_code import __version__
from locus_code.engine import commands as commands_mod
from locus_code.engine import extras, models, render
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine.instructions import Instruction, git_branch, git_root, load_instructions
from locus_code.engine.permissions import PermissionGate
from locus_code.engine.settings import Settings, load_settings
from locus_code.engine.store import SessionMeta, SessionStore, new_session_id, now_iso
from locus_code.engine.views import (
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
from locus_code.engine.workspace import FileIndex, Workspace, describe

log = logging.getLogger("locus_code.session")

#: Model calls a single turn may make. High on purpose: a real task is long,
#: and the person can stop it at any time.
MAX_ITERATIONS = 250

#: How long a turn gets to end by itself after "stop" before it is cut off.
STOP_GRACE_SECONDS = 2.0

ATTACH_MAX_CHARS = 60_000
SHELL_TIMEOUT_SECONDS = 120.0
SHELL_NOTE_CHARS = 8_000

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

    @property
    def message_id(self) -> str:
        return f"t{self.number}-m{self.message_no}"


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
        reply: PermissionReply = await self._race(
            self._host.permission(request), PermissionReply(option=None)
        )
        return reply

    async def ask(self, tool_call_id: str, questions: list[Question]) -> dict[str, str] | None:
        answers: dict[str, str] | None = await self._race(
            self._host.ask(tool_call_id, questions), None
        )
        return answers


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
        self._shell_notes: list[str] = []
        self._model_info: models.ModelInfo | None = None
        self._mcp_tools: list[Any] = []
        self._mcp_clients: list[Any] = []
        self._background: set[asyncio.Task[Any]] = set()
        self.skills: list[Any] = []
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
    ) -> Session:
        """Start a new session in ``cwd``."""
        cwd = cwd.resolve()
        settings = settings or load_settings(cwd)
        chosen = models.choose_model(settings, model)
        store = SessionStore(cwd, new_session_id())
        start_mode = mode if mode in MODE_IDS else settings.default_mode
        meta = SessionMeta(session_id=store.session_id, cwd=str(cwd), model=chosen, mode=start_mode)
        session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
        session._build()
        await session._connect()
        store.save_meta(meta)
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
    ) -> Session:
        """Reopen a saved session, to continue it."""
        meta = store.load_meta()
        if meta is None:
            raise LookupError(f"no saved session {store.session_id}")
        cwd = Path(meta.cwd)
        settings = settings or load_settings(cwd)
        if model:
            meta.model = models.validate(model)
        elif not meta.model:
            meta.model = models.choose_model(settings)
        if mode in MODE_IDS:
            meta.mode = str(mode)
        session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
        session._build()
        await session._connect()
        return session

    async def _connect(self) -> None:
        """Connect the configured MCP servers and give the agent their tools."""
        await extras.close_mcp(self._mcp_clients)
        self._mcp_tools, self._mcp_clients = await extras.connect_mcp(
            self.settings, self.gate, self.problems
        )
        if self._mcp_tools:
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

    def _build(self) -> None:
        """Build the workspace, the gate, the tools and the agent."""
        settings = self.settings
        details = models.info(self.meta.model)
        self._model_info = details
        model = models.build_model(self.meta.model, settings)

        if not hasattr(self, "backend"):
            self.backend = Workspace(self.cwd, env=settings.env)
        try:
            rules = PermissionRules.from_settings(
                settings.permissions, source="settings", root=self.cwd
            )
        except (ValueError, TypeError) as exc:
            self.problems.append(f"permissions: {exc}. No rules from the settings are in force.")
            rules = PermissionRules.from_settings({}, source="settings", root=self.cwd)
        if not hasattr(self, "gate"):
            self.store.dir.mkdir(parents=True, exist_ok=True)
            self.gate = PermissionGate(
                cwd=self.cwd,
                mode=self.meta.mode,
                rules=rules,
                host=self.host,
                trail=AuditTrail(path=self.store.audit_path),
                on_mode=self.set_mode,
                on_stop=self.stop_turn,
            )
        self.gate.rules = rules

        names = PATCH_TOOLS if details.edit_format == "apply_patch" else DEFAULT_TOOLS
        harness = build_harness(
            self.backend,
            tools=names,
            wrap=self.gate.wrap,
            config=HarnessConfig(on_change=self.gate.on_change, environment="local"),
        )
        self.gate.harness = harness
        self.harness = harness

        toolset = list(harness.tools)
        toolset.append(tools_mod.make_web_fetch(self.gate))
        toolset.append(tools_mod.make_exit_plan_mode(self))
        if self._raw_host.can_ask:
            toolset.append(tools_mod.make_ask_user(self))
        problems: list[str] = []
        specs = tools_mod.subagent_specs(
            self.cwd, problems, trusted=settings.trusted, withheld=settings.withheld
        )
        self.problems.extend(problems)
        subagent_pool = [t for t in toolset if t.name not in tools_mod.MAIN_ONLY]
        toolset.append(
            tools_mod.make_task(
                specs=specs,
                pool=lambda: subagent_pool,
                model=model,
                resolve_model=lambda name: models.build_model(name, settings),
                agent_kwargs={"context_window": details.context_window},
            )
        )
        toolset.extend(self._mcp_tools)
        self._tool_names = [t.name for t in toolset]

        self.instructions = load_instructions(self.cwd)
        self.commands = commands_mod.load_commands(self.cwd)
        top = git_root(self.cwd)
        system = prompt_mod.system_prompt(
            cwd=self.cwd,
            model=self.meta.model,
            branch=git_branch(self.cwd),
            is_git=top is not None,
            workspace_label=describe(self.backend),
            harness_fragment=harness.prompt_fragment,
            instructions=self.instructions,
        )
        if not hasattr(self, "checkpointer"):
            self.checkpointer = FileCheckpointer(self.store.checkpoints_dir)
        config: dict[str, Any] = {
            "model": model,
            "tools": toolset,
            "system_prompt": system,
            "checkpointer": self.checkpointer,
            "max_iterations": MAX_ITERATIONS,
            "context_window": details.context_window,
            "name": "locus-code",
        }
        cap = models.reply_cap(details)
        if cap is not None:
            config["max_tokens"] = cap
        problems = []
        self.skills = extras.load_skills(self.cwd, problems)
        if self.skills:
            config["skills"] = self.skills
        hooks = extras.build_hooks(
            settings,
            cwd=self.cwd,
            session_id=self.id,
            gate=self.gate,
            problems=problems,
            mode=lambda: self.meta.mode,
            on_run=self._on_hook_run,
        )
        if hooks:
            config["hooks"] = hooks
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
            cost_usd=self.cost_usd,
            tokens=self.tokens,
        )

    def status(self) -> dict[str, Any]:
        """The status object of the wire contract."""
        return {
            "model": self.meta.model,
            "mode": self.meta.mode,
            "cwd": str(self.cwd),
            "branch": git_branch(self.cwd),
            "workspace": describe(self.backend),
            "contextUsed": self.context_used,
            "contextSize": self.context_size,
            "costUsd": self.cost_usd,
            "tokens": self.tokens.as_dict(),
            "tools": list(self._tool_names),
            "instructions": [item.shown for item in self.instructions],
            "skills": [str(skill.name) for skill in self.skills],
            "title": self.meta.title,
            "sessionId": self.id,
            "engine": __version__,
            "problems": list(self.problems),
        }

    def command_infos(self) -> list[CommandInfo]:
        infos = [c.info() for c in self.commands.values()]
        infos.append(commands_mod.COMPACT)
        if self.settings.withheld:
            infos.append(commands_mod.TRUST)
        return sorted(infos, key=lambda c: c.name)

    async def announce(self) -> None:
        """Tell a newly attached host what it needs to draw its first screen."""
        await self.host.commands(self.command_infos())
        for problem in self.problems:
            await self.host.notice("warning", "Settings", problem)
        if self.settings.withheld:
            await self.host.notice(
                "warning",
                "This folder's settings are partly held back",
                "The folder is not trusted yet, so these are not in force: "
                + "; ".join(self.settings.withheld)
                + ". Its deny and ask rules apply. Review the files, then run /trust.",
            )

    # ------------------------------------------------------------- knobs --

    async def set_mode(self, mode: str) -> None:
        if mode not in MODE_IDS:
            raise ValueError(f"unknown mode {mode!r}")
        if mode == self.meta.mode:
            return
        self.meta.mode = mode
        self.gate.mode = mode
        self.store.save_meta(self.meta)
        await self.host.mode(mode)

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

    # ------------------------------------------------------------ a turn --

    def stop_turn(self) -> None:
        """End the running turn after the current step (the person said no)."""
        if self._turn is not None:
            self.agent.cancel(thread_id=self.id)

    def cancel(self) -> None:
        """Stop the running turn now (the person pressed Esc)."""
        if self._turn is None:
            return
        self._stopped.set()
        self.gate.halted = True
        self.agent.cancel(thread_id=self.id)
        if self.backend.interrupt():
            # A command was killed under these calls: they did not fail, they
            # were stopped, and the row should say so.
            self._turn.interrupted |= self._turn.running
        task = self._turn_task
        if task is None or task.done():
            return
        # Nothing running a tool means the wait is on the model: cut it now.
        # Otherwise give the killed command a moment to return its output.
        grace = STOP_GRACE_SECONDS if self._turn.running else 0.05
        loop = asyncio.get_running_loop()
        loop.call_later(grace, lambda: None if task.done() else task.cancel())

    async def prompt(self, blocks: list[dict[str, Any]]) -> TurnResult:
        """Run one turn: the person's message in, the agent's work out."""
        if self._turn is not None:
            raise RuntimeError("a turn is already running in this session")
        text, attachments = await self._ingest(blocks)
        if not text.strip() and not attachments:
            return TurnResult(stop_reason="end_turn")

        invoked = commands_mod.split_command(text)
        sent = text
        if invoked is not None:
            name, arguments = invoked
            if name == "compact":
                self.store.append("user", text=text)
                return await self._compact_turn(arguments)
            if name == "trust":
                return await self._trust_turn()
            command = self.commands.get(name)
            if command is None:
                await self.host.notice(
                    "warning",
                    f"Unknown command /{name}",
                    "Type / to see the commands.",
                )
                return TurnResult(stop_reason="end_turn")
            sent = command.expand(arguments)

        notes = list(self._shell_notes)
        self._shell_notes.clear()
        if self.meta.mode == "plan":
            notes.append(prompt_mod.PLAN_MODE_NOTE)
        full = prompt_mod.turn_prompt(sent, attachments=attachments, notes=notes)

        turn = _Turn(number=self.meta.turns + 1)
        self._turn = turn
        self._turn_task = asyncio.current_task()
        self._stopped.clear()
        self.gate.start_turn()
        self.store.append("user", text=text)
        if not self.meta.title:
            self.meta.title = _title(text)
        try:
            async for event in self.agent.run(full, thread_id=self.id, stream_tokens=True):
                await self._on_event(event, turn)
        except asyncio.CancelledError:
            if not self._stopped.is_set():
                raise
            # The turn was cut off by cancel(): that is an ending, not a failure.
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
        finally:
            self._turn = None
            self._turn_task = None

        await self._flush_text(turn)
        if self._stopped.is_set() or (self.gate.halted and turn.stop == "cancelled"):
            turn.stop = "cancelled"
        await self._settle(turn)
        if turn.error is not None:
            await self.host.notice("error", "The turn failed", turn.error)
            self.store.append("notice", severity="error", title="The turn failed", text=turn.error)
        return TurnResult(
            stop_reason=turn.stop,  # type: ignore[arg-type]
            tokens=turn.tokens,
            error=turn.error,
            text=turn.last_text,
        )

    async def _settle(self, turn: _Turn) -> None:
        """Close what the turn left open and save where the session stands."""
        for view in turn.views.values():
            if view.status in ("pending", "in_progress"):
                view.status = "failed"
                view.summary = "Interrupted" if turn.stop == "cancelled" else "Did not finish"
                await self.host.tool(view, started=False)
                self.store.append("tool", view=_view_dict(view))
        self.meta.turns += 1
        self.meta.updated_at = now_iso()
        self.meta.tokens = self.tokens.as_dict()
        self.meta.cost_usd = self.cost_usd
        self.meta.context_used = self.context_used
        self.store.save_meta(self.meta)
        await self.host.usage(self.usage())
        await self.host.info(self.meta.title, self.meta.updated_at)

    async def _ingest(self, blocks: list[dict[str, Any]]) -> tuple[str, list[str]]:
        """The person's text, and the files they attached, read through the gate."""
        texts: list[str] = []
        attachments: list[str] = []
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
                attachments.append(
                    prompt_mod.attached_file(shown, await self._read_attachment(shown))
                )
            elif kind == "embedded":
                name = str(block.get("name") or "attachment")
                body = str(block.get("text", ""))[:ATTACH_MAX_CHARS]
                attachments.append(prompt_mod.attached_file(name, body))
        return " ".join(part for part in texts if part).strip(), attachments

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
            self._count(getattr(event, "usage", None), turn, main=True)
            cost = getattr(event, "cost_usd", None)
            if cost is not None:
                self.cost_usd = (self.cost_usd or 0.0) + float(cost)
            await self.host.usage(self.usage())

    def _count(self, usage: dict[str, int] | None, turn: _Turn, *, main: bool) -> None:
        if not usage:
            return
        sent = int(usage.get("prompt_tokens", 0) or 0)
        said = int(usage.get("completion_tokens", 0) or 0)
        cached = int(usage.get("cached_tokens", 0) or usage.get("cache_read_input_tokens", 0) or 0)
        step = Tokens(input=sent, output=said, cached=cached)
        turn.tokens.add(step)
        self.tokens.add(step)
        if main and sent + said:
            # What the next call will carry: everything sent, plus the reply.
            self.context_used = sent + said

    def count_usage(self, usage: dict[str, int] | None) -> None:
        """Add tokens spent outside a turn (a summary) to the session's totals."""
        if not usage:
            return
        self.tokens.add(
            Tokens(
                input=int(usage.get("prompt_tokens", 0) or 0),
                output=int(usage.get("completion_tokens", 0) or 0),
            )
        )
        self.meta.tokens = self.tokens.as_dict()

    async def _flush_text(self, turn: _Turn) -> None:
        """Close the message the model was writing."""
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

    async def _on_tool_complete(self, event: Any, turn: _Turn) -> None:
        call_id = str(event.tool_call_id)
        turn.running.discard(call_id)
        view = turn.views.get(call_id)
        if view is None:
            view = render.view_for(call_id, str(event.tool_name), {}, str(self.cwd))
            turn.views[call_id] = view
        record = self.gate.take(call_id)
        error = getattr(event, "error", None)
        result = str(getattr(event, "result", None) or error or "")
        view.diffs = list(record.diffs)
        view.duration_ms = getattr(event, "duration_ms", None)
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
            view.summary = render.summarize(
                view.tool, view.raw_input, result, view.diffs, view.duration_ms
            )
            view.text = render.shown_text(view.tool, result, view.diffs)
        await self.host.tool(view, started=False)
        self.store.append("tool", view=_view_dict(view))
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
            self._count(getattr(inner, "usage", None), turn, main=False)
            cost = getattr(inner, "cost_usd", None)
            if cost is not None:
                self.cost_usd = (self.cost_usd or 0.0) + float(cost)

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
        for index, entry in enumerate(self.store.transcript()):
            kind = entry.get("kind")
            if kind == "user":
                await self.host.user_text(str(entry.get("text", "")), f"r{index}")
            elif kind == "assistant":
                await self.host.agent_text(str(entry.get("text", "")), f"r{index}")
            elif kind == "tool":
                view = _view_from(entry.get("view") or {})
                if view is not None:
                    await self.host.tool(view, started=True)
            elif kind == "plan":
                items = [
                    PlanItem(
                        content=str(i.get("content", "")), status=_plan_status(str(i.get("status")))
                    )
                    for i in entry.get("items") or []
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
        result = await asyncio.to_thread(self.backend.exec, command, timeout=SHELL_TIMEOUT_SECONDS)
        output = result.output.decode("utf-8", errors="replace")
        code = result.exit_code
        status = "timed out" if result.timed_out else f"exit {code}"
        shown = render.cap(output.rstrip("\n"), SHELL_NOTE_CHARS, SHELL_NOTE_CHARS // 2)
        self._shell_notes.append(
            "The user ran this command themselves, in the workspace:\n"
            f"$ {command}\n{status}\n{shown or '(no output)'}"
        )
        view = ToolView(
            id=f"shell-{now_iso()}-{len(self._shell_notes)}",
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
        return {"exitCode": code, "output": output, "timedOut": result.timed_out}

    def audit(self) -> dict[str, Any]:
        """The session's permission decisions and whether the chain is intact."""
        trail = self.gate.trail
        records = [_plain(record) for record in trail.records()]
        try:
            verified = bool(trail.verify())
        except Exception:
            verified = False
        return {"records": records, "verified": verified, "path": str(self.store.audit_path)}

    async def compact(self, instructions: str = "") -> dict[str, Any]:
        """Replace the conversation so far with a summary of it.

        A conversation too short to gain from a summary is left as it is:
        that is an answer (``compacted`` false, with the ``reason``), not a
        failure.
        """
        from locus_code.engine.compact import NothingToCompact, compact_thread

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
        return TurnResult(stop_reason="end_turn")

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
        self._build()
        await self._connect()
        if self.settings.default_mode != self.meta.mode and self.meta.turns == 0:
            await self.set_mode(self.settings.default_mode)
        await self.host.notice(
            "info",
            f"Trusted {folder}",
            ("Now in force: " + "; ".join(withheld) + ".") if withheld else "",
        )
        await self.host.commands(self.command_infos())
        return TurnResult(stop_reason="end_turn")

    async def close(self) -> None:
        """Stop what is running and release the workspace."""
        self.cancel()
        await extras.close_mcp(self._mcp_clients)
        self._mcp_clients = []
        with contextlib.suppress(Exception):
            self.backend._stop()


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


def _view_from(data: dict[str, Any]) -> ToolView | None:
    try:
        diffs = [Diff(**d) for d in data.get("diffs") or []]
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
