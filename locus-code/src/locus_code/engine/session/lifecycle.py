# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Making a session and ending it: a new one, one opened from disk, and what both set up
before the first turn.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import AuditTrail

from locus_code.engine import (
    answercheck,
    autocheck,
    extras,
    mcpres,
    models,
    suggest,
)
from locus_code.engine import effort as effort_mod
from locus_code.engine import sandbox as sandbox_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine.session import remoting
from locus_code.engine.session.common import _error_text, log
from locus_code.engine.settings import Settings, load_settings
from locus_code.engine.store import SessionMeta, SessionStore, new_session_id
from locus_code.engine.views import (
    BYPASS,
    MODE_IDS,
    Host,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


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


async def create(
    cls: type[Session],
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
    meta.workspace = remoting.workspace_at_start("")
    session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
    session._budget_at_start()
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


async def open_(
    cls: type[Session],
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
    remoting.not_moved(meta.workspace, meta.turns)
    meta.workspace = remoting.workspace_at_start(meta.workspace)
    session = cls(cwd=cwd, host=host, store=store, meta=meta, settings=settings)
    session._budget_at_start()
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


async def _remembers(self: Session) -> bool:
    """Whether the model's own copy of the conversation is still there."""
    try:
        state = await self.agent.get_state(self.id)
    except Exception:
        return False
    return state is not None and bool(state.messages)


async def _started(self: Session, source: str) -> None:
    """Fire the ``SessionStart`` hooks; what they print is context for the first turn."""
    context = await self._lifecycle("SessionStart", {"source": source})
    if context:
        self._next_notes.append(f"A SessionStart hook added this context:\n{context}")


async def _lifecycle(self: Session, event: str, payload: dict[str, Any]) -> str:
    """Run the hooks of a session-level event. Returns the context they add."""
    self._loop = asyncio.get_running_loop()  # where a hook's notices go: _on_hook_run
    hooks = self._hooks
    if hooks is None:
        return ""
    try:
        outcome = await hooks.arun(event, payload, session_id=self.id)
    except Exception as exc:
        log.info("%s hook failed: %s", event, exc)
        return ""
    return str(getattr(outcome, "additional_context", "") or "").strip()


def _open_trail(self: Session) -> AuditTrail:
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


async def _connect(self: Session) -> None:
    """Connect the configured MCP servers and give the agent their tools."""
    await extras.close_mcp(self._mcp_clients)
    self._mcp_tools, self._mcp_clients = await extras.connect_mcp(
        self.settings, self.gate, self.problems
    )
    self._mcp_resources = await mcpres.offering(self._mcp_clients)
    if self._mcp_tools or self._mcp_resources:
        self._build()


def _on_hook_run(self: Session, run: Any) -> None:
    """A hook ran. Say so when it refused something or failed.

    The SDK runs a hook's program in a worker thread and reports from there,
    where no event loop runs. The notice is handed to the session's loop.
    """
    error = getattr(run, "error", None)
    decision = getattr(run, "decision", None)
    if not error and decision not in ("block", "deny"):
        return
    title = f"Hook failed ({run.event})" if error else f"A hook blocked this ({run.event})"
    detail = str(error or getattr(run, "reason", "") or "")
    printed = str(getattr(run, "stderr", "") or "").strip()
    if error and printed:
        detail = f"{detail}: {printed}"  # "exit 7" says little without what the hook printed
    detail = detail[:400]
    loop = self._loop
    if loop is None or loop.is_closed():
        return

    def say() -> None:
        task = loop.create_task(self.host.notice("warning", title, detail))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    try:
        here: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        here = None
    if here is loop:
        say()
    else:
        with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
            loop.call_soon_threadsafe(say)


def _box(self: Session) -> None:
    """The sandbox for shell commands, as the settings have it now."""
    policy = sandbox_mod.Policy.from_settings(self.settings.sandbox or None)
    if self.remote is not None:
        # It confines commands of this machine. One that runs on another host
        # must never be taken for confined, so there it is off, whatever the
        # settings say, and /sandbox does not switch it.
        policy = sandbox_mod.Policy.from_settings({"enabled": False})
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


def _review(self: Session) -> None:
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
        self.checker = answercheck.Checker(self.settings, self.meta.model, spent=self.count_usage)
    else:
        self.checker.configure(self.settings, self.meta.model)
    if self.suggester is None:
        self.suggester = suggest.Suggester(self.settings, self.meta.model, spent=self.count_usage)
    else:
        self.suggester.configure(self.settings, self.meta.model)


async def close(self: Session) -> list[str]:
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
    self._unsuggest()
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
    with contextlib.suppress(Exception):
        await self._tracing_close()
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
