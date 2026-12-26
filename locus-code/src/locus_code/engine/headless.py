# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""One prompt in, the answer out, no interface: ``locus -p``.

For scripts and pipelines. Nobody is there to approve anything, so a call
that would ask is refused; give the run what it needs up front with ``--mode``
or with allow rules in the settings.

Three output formats:

``text``
    The answer on standard output. Tool activity goes to standard error, so a
    pipe receives the answer alone.

    A command the session answers itself (``/mcp list``, ``/skills``) answers
    in notices and the agent writes nothing: what it reported is the answer,
    in every format.
``json``
    One JSON object when the run ends: the answer, how it stopped, usage.
``stream-json``
    One JSON object per line as things happen, ending with the same result
    object.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from locus_code.engine import commands, models
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore, find_session, list_sessions
from locus_code.engine.views import (
    NullHost,
    PlanItem,
    Severity,
    ToolView,
    TurnResult,
)

FORMATS = ("text", "json", "stream-json")


class HeadlessHost(NullHost):
    """Writes what happens to a stream. Approves nothing, asks nothing."""

    can_ask = False
    can_approve = False

    def __init__(self, fmt: str, out: TextIO, err: TextIO, *, quiet: bool = False) -> None:
        self.fmt = fmt
        self.out = out
        self.err = err
        self.quiet = quiet
        self.messages: dict[str, str] = {}
        self.notices: list[dict[str, str]] = []
        #: What the person has already been shown on the error stream.
        self.noted: set[str] = set()
        #: Whether the agent did anything: wrote, reasoned, or called a tool.
        self.worked = False

    def _emit(self, **event: Any) -> None:
        if self.fmt == "stream-json":
            self.out.write(json.dumps(event, default=str) + "\n")
            self.out.flush()

    def _note(self, line: str) -> None:
        if self.fmt == "text" and not self.quiet:
            self.err.write(line + "\n")
            self.err.flush()

    async def agent_text(self, text: str, message_id: str) -> None:
        self.worked = True
        self.messages[message_id] = self.messages.get(message_id, "") + text
        self._emit(type="text", messageId=message_id, text=text)

    async def agent_thought(self, text: str, message_id: str) -> None:
        self.worked = True
        self._emit(type="thought", messageId=message_id, text=text)

    async def tool(self, view: ToolView, *, started: bool) -> None:
        self.worked = True
        self._emit(
            type="tool",
            id=view.id,
            tool=view.tool,
            title=view.title,
            status=view.status,
            summary=view.summary,
            isError=view.is_error,
            parent=view.parent_id,
        )
        if view.status in ("completed", "failed"):
            mark = "x" if view.status == "failed" or view.is_error else "-"
            indent = "    " if view.parent_id else "  "
            tail = f"  ({view.summary})" if view.summary else ""
            self._note(f"{indent}{mark} {view.title}{tail}")

    async def plan(self, items: list[PlanItem]) -> None:
        self._emit(type="plan", entries=[{"content": i.content, "status": i.status} for i in items])

    async def mode(self, mode: str) -> None:
        self._emit(type="mode", mode=mode)

    async def notice(self, severity: Severity, title: str, description: str = "") -> None:
        self.notices.append({"severity": severity, "title": title, "description": description})
        self._emit(type="notice", severity=severity, title=title, description=description)
        if severity != "info" and self.fmt == "text" and not self.quiet:
            self._note(f"  ! {title}" + (f": {description}" if description else ""))
            self.noted.add(description)


#: Why a run that was given a schema failed when the agent ended without the answer.
NO_OUTPUT = "the agent ended without an answer that matches the schema"


def reported(notices: list[dict[str, str]]) -> str:
    """What a command that only reports said, as text.

    Such a command answers in notices. Each is its title, and below it what
    the notice adds. A warning or an error is not part of it: those go to
    standard error, and the run's result says whether it failed.
    """
    return "\n".join(
        notice["title"] + (f"\n{notice['description']}" if notice["description"] else "")
        for notice in notices
        if notice["severity"] == "info"
    )


def _effort_of(session: Session) -> dict[str, str]:
    """How hard the model thinks, as a key for an event; empty on a model without the setting."""
    shown = session.effort_shown()
    return {"effort": shown} if shown else {}


def result_object(
    session: Session, result: TurnResult, unbacked: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "type": "result",
        "result": result.text,
        "stopReason": result.stop_reason,
        "isError": result.error is not None,
        "error": result.error,
        "sessionId": session.id,
        "model": session.model,
        # Present only on a model that has the setting: the level it ran at.
        **_effort_of(session),
        "usage": {
            "inputTokens": result.tokens.input,
            "outputTokens": result.tokens.output,
            "totalTokens": result.tokens.total,
        },
        "costUsd": session.spent,
        # Present only when the session has a spending limit: the limit, and
        # whether it stands in the way of another model call.
        **({"budget": limit} if (limit := session.budget_report()) else {}),
        # Present only when a fallback model answered: how many calls each answered.
        **({"answeredBy": answered} if (answered := session.answered_by()) else {}),
        # Present only when the run was given a schema: the answer as a value.
        **({"structuredOutput": result.output} if session.output is not None else {}),
        # Present only when the run recorded some: files to take away, the
        # findings of a review, the sources of a piece of research.
        **({"produced": produced} if (produced := session.ledger.as_dict()) else {}),
        # Present only when a goal was checked: whether it was met, and why.
        **(
            {"goal": {"met": result.goal_met, "reason": result.goal_reason}}
            if result.goal_met is not None
            else {}
        ),
        # Present only when the check of the answer found something the tool
        # results do not back: what the answer says, and what they show.
        **({"answerCheck": unbacked} if unbacked else {}),
    }


async def _session(store: SessionStore | None, *, cwd: Path, **given: Any) -> Session:
    """The session of the run: a saved one taken up again, or a new one in ``cwd``."""
    if store is not None:
        return await Session.open(store=store, **given)
    return await Session.create(cwd=cwd, **given)


def _fail_unfinished(session: Session, result: TurnResult, schema: dict[str, Any] | None) -> None:
    """Nobody is there to send the agent on: what an attended turn would leave open is a
    failed run here."""
    if result.error is None and result.stop_reason == "max_turn_requests":
        stopped = session.budget_stopped()
        if stopped:
            result.error = f"stopped at the spending limit: {stopped}"
    if result.error is not None or result.stop_reason != "end_turn":
        return
    if schema is not None and not result.has_output:
        result.error = NO_OUTPUT
    elif result.goal_met is False:
        result.error = f"the goal was not met: {result.goal_reason}"
    elif session.goal is not None and result.goal_met is None:
        # A goal was set and no verdict came back: the caller cannot tell, so it is not a pass.
        result.error = "the goal could not be checked"


def _on_signals(
    loop: asyncio.AbstractEventLoop, interrupt: Callable[[], None]
) -> Callable[[], None]:
    """Call ``interrupt`` on Ctrl+C and on a request to end. Returns what undoes it.

    The event loop of Windows takes no signal handlers. Left at that, Ctrl+C
    ends the run where it stands: the turn is not cancelled and the result is
    never written. There the handler is Python's own, and hands the call on
    to the loop.
    """
    previous: dict[int, Any] = {}

    def handed_on(signum: int, frame: Any) -> None:
        with contextlib.suppress(RuntimeError):  # the loop has closed
            loop.call_soon_threadsafe(interrupt)

    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, interrupt)
        except NotImplementedError:
            # Python gives a handler to the main thread only.
            with contextlib.suppress(ValueError, OSError):
                previous[signum] = signal.signal(signum, handed_on)
        except RuntimeError:
            pass  # not the main thread: no handler, as before

    def undo() -> None:
        for signum, handler in previous.items():
            with contextlib.suppress(ValueError, OSError, TypeError):
                signal.signal(signum, handler)

    return undo


async def run_headless(
    prompt: str,
    *,
    cwd: Path,
    model: str | None = None,
    mode: str | None = None,
    fmt: str = "text",
    resume: str | None = None,
    continue_last: bool = False,
    quiet: bool = False,
    schema: dict[str, Any] | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    effort: str | None = None,
) -> int:
    """Run one prompt to the end. Returns the process exit code.

    With ``schema`` the answer is a JSON value that matches it: printed alone
    in the text format, and as ``structuredOutput`` in the result object. A
    run that ends without one has failed.
    """
    out = out or sys.stdout
    err = err or sys.stderr
    models.ensure_demo_provider()
    host = HeadlessHost(fmt, out, err, quiet=quiet)

    try:
        store: SessionStore | None = None
        if resume:
            store = find_session(resume)
            if store is None:
                err.write(f"locus: no saved session {resume}\n")
                return 2
        elif continue_last:
            saved = list_sessions(cwd)
            if saved:
                store = SessionStore(cwd.resolve(), saved[0].session_id)
        session = await _session(
            store, cwd=cwd, host=host, model=model, mode=mode, output_schema=schema, effort=effort
        )
    except models.ModelError as exc:
        err.write(f"locus: {exc}\n")
        return 2

    loop = asyncio.get_running_loop()
    interrupted = False
    checking: asyncio.Task[Any] | None = None

    def on_interrupt() -> None:
        nonlocal interrupted
        interrupted = True
        session.cancel()
        if checking is not None:
            checking.cancel()

    undo_signals = _on_signals(loop, on_interrupt)

    host._emit(
        type="init",
        sessionId=session.id,
        model=session.model,
        mode=session.mode,
        cwd=str(cwd),
        **_effort_of(session),
    )
    await session.tell_opening()
    opening = len(host.notices)
    said: list[str] = []
    unbacked: dict[str, Any] | None = None
    try:
        result = await session.prompt([{"type": "text", "text": prompt}])
        if not result.text and not host.worked and commands.split_command(prompt) is not None:
            # The session answered the command itself, in notices: a script
            # that ran `/mcp list` reads what it reported as the answer.
            result.text = reported(host.notices[opening:])
        if fmt == "text" and schema is None and result.text:
            # The answer first: the check of it takes a moment, and a pipe
            # should not wait for that.
            out.write(result.text.rstrip("\n") + "\n")
            out.flush()
        # Nobody is there to read a notice a moment later, so the check of the
        # answer against the tool results is waited for. It has a time limit.
        checking = asyncio.ensure_future(session.answer_checked())
        try:
            found = await checking
        except asyncio.CancelledError:
            if not checking.cancelled():
                raise
            found = None  # interrupted while the check was at work
        unbacked = found.record() if found is not None else None
    finally:
        said = await session.close()
        undo_signals()
    # A worktree the run moved into: a quiet run says only that one is left.
    for line in said:
        if not quiet or "is kept" in line or line.startswith("  "):
            print(line, file=sys.stderr)

    _fail_unfinished(session, result, schema)
    payload = result_object(session, result, unbacked)
    if fmt == "text":
        if schema is not None and result.has_output:
            out.write(json.dumps(result.output, default=str) + "\n")
        if result.error and result.error not in host.noted:
            err.write(f"locus: the run failed: {result.error}\n")
    else:
        out.write(json.dumps(payload, default=str) + "\n")
    out.flush()

    if interrupted or result.stop_reason == "cancelled":
        return 130
    return 1 if result.error else 0
