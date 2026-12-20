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

from locus.harness import (
    KIND_EXEC,
    KIND_READ,
)
from locus.tools.decorator import Tool
from locus.tools.structured_output import StructuredOutputTool

from locus_code.engine import (
    codemode,
    confine,
    models,
    pictures,
    render,
)
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import teams as teams_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import workflows as workflows_mod
from locus_code.engine.permissions import (
    UNCONFINED_PROGRAM,
)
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
    if reported is not None:
        cost = float(reported)
    else:
        price = models.prices(model or self.meta.model, self.settings)
        if price is None or not usage:
            return
        cost = models.cost_of(price, usage)
    self.cost_usd = (self.cost_usd or 0.0) + cost


async def _flush_text(self: Session, turn: _Turn) -> None:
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


async def _on_think(self: Session, event: Any, turn: _Turn) -> None:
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
    if self._stop_check is not None:
        return cast("str | None", await self._stop_check(draft, ctx))
    return None


def _program_tool(self: Session, reach: list[Any]) -> Tool | None:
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


def _workflows(self: Session) -> tuple[dict[str, workflows_mod.Workflow], int]:
    """The saved workflows, and how many of this folder's are held back."""
    return workflows_mod.saved(self.cwd, trusted=self.settings.trusted)


def _workflow_tool(self: Session, reach: list[Any]) -> Tool:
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


async def _team_prompt(self: Session, arguments: str) -> str | None:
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


async def _workflow_prompt(self: Session, arguments: str) -> str | None:
    """``/workflow``: what to send the agent, or ``None`` when it was answered here."""
    problems: list[str] = []
    found, held = workflows_mod.saved(self.cwd, trusted=self.settings.trusted, problems=problems)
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
    turn.stop = _STOP_REASONS.get(reason, "end_turn")
    final = getattr(event, "final_message", None)
    if reason == "complete" and final and not turn.streamed.strip() and final != turn.last_text:
        # The answer did not arrive as chunks: show it whole.
        turn.streamed = final
        await self.host.agent_text(final, turn.message_id)
    if reason == "error":
        turn.error = str(getattr(event, "error", None) or final or "the agent stopped on an error")
    notice = _STOP_NOTICES.get(reason)
    if notice is not None:
        await self.host.notice("warning", notice[0], notice[1])
        self.store.append("notice", severity="warning", title=notice[0], text=notice[1])
