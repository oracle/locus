# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The agent's events turned into what the person sees."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

from locus.tools.decorator import Tool
from locus.tools.structured_output import StructuredOutputTool

from locus_code.engine import (
    answercheck,
    models,
    pictures,
    render,
)
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.session import repeats
from locus_code.engine.session.common import (
    REPEATS_BEFORE_STOP,
    _as_arguments,
    _plan_status,
    _tokens,
    _Turn,
    _view_dict,
)
from locus_code.engine.views import (
    PlanItem,
    ToolView,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: Tools whose repeats are waiting, not looping.
WAITING_TOOLS = frozenset({"bash_output", "write_stdin", "todo_read", "todo_write", "task"})


_STOP_REASONS = {
    "complete": "end_turn",
    "cancelled": "cancelled",
    "max_iterations": "max_turn_requests",
    "context_exhausted": "max_tokens",
    "time_budget": "max_turn_requests",
    "cost_budget": "max_turn_requests",
    # The session's own limit (``/budget``) ended the turn: see ``budgeting``.
    "budget": "max_turn_requests",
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


async def _on_event(self: Session, event: Any, turn: _Turn) -> None:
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
        self.store.append("notice", severity="info", title="Conversation compacted", text=detail)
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


async def _on_chunk(self: Session, event: Any, turn: _Turn) -> None:
    reasoning = getattr(event, "reasoning", None)
    if reasoning:
        turn.thought += reasoning
        if turn.streamed.strip():
            turn.afterthought += reasoning
        await self.host.agent_thought(reasoning, turn.message_id + "-thought")
    content = getattr(event, "content", None)
    if content and (turn.held or repeats.announced(turn.afterthought)):
        # The model wrote text and then thought the question answered: what it
        # writes now may be that answer again. It waits for the end of the call.
        turn.held += content
        if not repeats.may_repeat(turn.held, turn.streamed):
            await self._show_held(turn)
    elif content:
        turn.streamed += content
        await self.host.agent_text(content, turn.message_id)
    if getattr(event, "done", False):
        usage = getattr(event, "usage", None)
        self._count(usage, turn, main=True)
        self._spend(usage, reported=getattr(event, "cost_usd", None))
        await self.host.usage(self.usage())


def _count(self: Session, usage: dict[str, int] | None, turn: _Turn, *, main: bool) -> None:
    if not usage:
        return
    step = _tokens(usage)
    sent, said = step.input, step.output
    turn.tokens.add(step)
    self.tokens.add(step)
    if main and sent + said:
        # What the next call will carry: everything sent, plus the reply.
        self.context_used = sent + said
        self._budget_pending = 0


def count_usage(self: Session, usage: dict[str, int] | None, model: str | None = None) -> None:
    """Add tokens spent outside a turn (a summary, a search) to the session's totals.

    ``model`` is the model that spent them, when it is not the session's.
    """
    if not usage:
        return
    self.tokens.add(_tokens(usage))
    self.meta.tokens = self.tokens.as_dict()
    self._spend(usage, model=model)


def _spend(
    self: Session,
    usage: dict[str, int] | None,
    *,
    model: str | None = None,
    reported: float | None = None,
) -> None:
    """Add what one model call cost: the provider's own figure, else its list price.

    The event stream carries a cost only where the provider reports one,
    so for everyone else it is worked out here from the token counts.
    """
    price = None if reported is not None else models.prices(model or self.meta.model, self.settings)
    if reported is not None:
        self.cost_usd = (self.cost_usd or 0.0) + float(reported)
    elif price is not None and usage:
        self.cost_usd = (self.cost_usd or 0.0) + models.cost_of(price, usage)
    # Every model call of the session ends here, priced or not: the limit is checked.
    self._budget_watch()


async def _show_held(self: Session, turn: _Turn) -> None:
    """Show the text that was held back: it is no second copy of the answer."""
    text, turn.held, turn.afterthought = turn.held, "", ""
    if text:
        turn.streamed += text
        await self.host.agent_text(text, turn.message_id)


async def _flush_text(self: Session, turn: _Turn, *, repeat: str = "") -> None:
    """Close the message the model was writing.

    ``repeat`` is a second copy of the answer that was left out: it is kept
    in the record of the session, beside the message it repeats.
    """
    await self._show_held(turn)
    if turn.thought.strip():
        # Kept with the conversation, so a resumed session shows it again.
        self.store.append(
            "thought", text=turn.thought.strip(), message_id=turn.message_id + "-thought"
        )
    if turn.streamed.strip():
        turn.last_text = turn.streamed
        turn.last_whole = turn.streamed + repeat
        left_out = {"left_out": repeat} if repeat else {}
        self.store.append("assistant", text=turn.streamed, message_id=turn.message_id, **left_out)
    turn.streamed = ""
    turn.thought = ""
    turn.afterthought = ""
    turn.message_no += 1


async def _on_think(self: Session, event: Any, turn: _Turn) -> None:
    calls = list(getattr(event, "tool_calls", None) or [])
    reasoning = getattr(event, "reasoning", None)
    if reasoning and not turn.streamed.strip() and not turn.thought.strip() and calls:
        # A provider that did not stream: show what it said with its calls.
        turn.streamed = reasoning
        await self.host.agent_text(reasoning, turn.message_id)
    repeat = ""
    if turn.held and not calls and repeats.restates(turn.held, turn.streamed):
        repeat, turn.held = turn.held, ""
    await self._flush_text(turn, repeat=repeat)
    for call in calls:
        if call.id in turn.views:
            continue
        view = render.view_for(call.id, call.name, dict(call.arguments or {}), str(self.cwd))
        turn.views[call.id] = view
        await self.host.tool(view, started=True)


async def _on_tool_start(
    self: Session, event: Any, turn: _Turn, *, parent: str | None, agent: str | None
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


def _workspaces(self: Session) -> list[Any]:
    """Where a command of this session may run: its folder, and each subagent's worktree."""
    return [self.backend, *(place.backend for place in self._isolated if place.backend)]


async def _show_live(self: Session, view: ToolView) -> None:
    """Report what the command of ``view`` has printed so far."""
    turn = self._turn
    if turn is not None and view.id in turn.running:
        await self.host.tool(view, started=False)


async def _check_answer(self: Session, draft: str, ctx: Any) -> str | None:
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


async def inner_started(
    self: Session, call_id: str, name: str, arguments: dict[str, Any], parent: str
) -> None:
    """A program is making a tool call: show it under the program."""
    turn = self._turn
    if turn is None:
        return
    event = SimpleNamespace(tool_call_id=call_id, tool_name=name, arguments=arguments)
    await self._on_tool_start(event, turn, parent=parent, agent=None)


async def inner_ended(
    self: Session, call_id: str, name: str, result: Any, error: str | None, duration_ms: float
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


def _output_tool(self: Session, out: StructuredOutputTool) -> Tool:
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


def _comes_back(self: Session, done: list[Any]) -> bool:
    """Whether the agent is started again without the person: the turn scheduled
    that, or it is a round of a schedule that repeats."""
    if any(
        getattr(call, "tool_name", "") in ("continue_later", "schedule_create") for call in done
    ):
        return True
    woke = self.waker.running
    entry = woke.entry if woke is not None else None
    return entry is not None and entry.repeats and self.waker.holds(entry)


def _watch_for_repeats(self: Session, turn: _Turn, view: ToolView, produced: str) -> None:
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


async def _on_tool_complete(self: Session, event: Any, turn: _Turn) -> None:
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
    took = getattr(event, "duration_ms", None)
    # The clock starts when the call arrives; the wait for an answer is not the call's.
    view.duration_ms = None if took is None else max(0.0, took - record.waited_ms)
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
    # What the check of the answer is read against: every call of the turn. The
    # calls of a subagent or of a program are among them, since an answer that
    # passes on their work reports it.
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
    if view.parent_id is None:
        # The agent's own call: its result joins the conversation the next call sends.
        # A subagent's stays in the subagent's own.
        self._budget_added(produced)
    if view.tool == "todo_write" and view.parent_id is None and not record.refused:
        await self._publish_plan()


async def _publish_plan(self: Session) -> None:
    items = [
        PlanItem(content=str(todo.content), status=_plan_status(str(todo.status)))
        for todo in self.harness.context.todos.snapshot()
    ]
    await self.host.plan(items)
    self.store.append("plan", items=[asdict(item) for item in items])


async def _on_subagent(self: Session, event: Any, turn: _Turn) -> None:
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


async def _on_terminate(self: Session, event: Any, turn: _Turn) -> None:
    reason = str(getattr(event, "reason", "complete"))
    if reason == "cancelled" and self._budget_hit and not self._stopped.is_set():
        reason = "budget"  # stopped by the session at its limit, not by the person
    turn.stop = _STOP_REASONS.get(reason, "end_turn")
    final = getattr(event, "final_message", None)
    shown = (turn.last_text, turn.last_whole)
    if reason == "complete" and final and not turn.streamed.strip() and final not in shown:
        # The answer did not arrive as chunks: show it whole.
        turn.streamed = final
        await self.host.agent_text(final, turn.message_id)
    if reason == "error":
        turn.error = str(getattr(event, "error", None) or final or "the agent stopped on an error")
    notice = self._budget_ending() if reason == "budget" else _STOP_NOTICES.get(reason)
    if notice is not None:
        await self.host.notice("warning", notice[0], notice[1])
        self.store.append("notice", severity="warning", title=notice[0], text=notice[1])
