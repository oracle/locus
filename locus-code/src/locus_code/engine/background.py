# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Work that goes on while the agent does something else.

Two things can run in the background of a session: a subagent started with
``task(background=true)``, and a command started with ``bash(background=true)``.
This module keeps track of the first kind and adds what both were missing:

- ``task`` with a ``background`` argument: the call returns at once with an
  id, the subagent keeps working, and the agent goes on with something else.
- ``task`` with ``isolation="worktree"``: the subagent works in a git worktree
  of its own, so that what it changes does not touch the checkout the session
  is in until it is merged.
- ``task_output``: what a background subagent has to say, waiting for it up
  to a number of seconds; with no id, the list of them.
- ``task_send``: a message to one that is still working; it reads it after the
  step it is on.
- ``task_stop``: stop one.
- ``wait_shell``: wait for a background command to exit or to print a line
  that matches, instead of polling ``bash_output``.

A background subagent is the SDK's :class:`~locus.agent.subagent.Subagent`
run outside the turn that started it: the same tools behind the same
permission gate, its own stop signal, and a conversation that ``task`` can
continue afterwards by ``task_id``.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.agent.subagent import Subagent, parent_hooks
from locus.agent.tasks import DEFAULT_SUBAGENT_PROMPT, TaskRegistry
from locus.harness import JobError
from locus.hooks.provider import HookPriority, HookProvider
from locus.tools import tool

from locus_code.engine import render
from locus_code.engine.permissions import IN_BACKGROUND

if TYPE_CHECKING:
    from locus.agent import AgentSpec
    from locus.tools.decorator import Tool

#: The tools that manage background subagents. The agent the person talks to
#: has them; a subagent does not.
NAMES = ("task_output", "task_send", "task_stop")

#: How many background subagents may run at once.
MAX_RUNNING = 6
#: The longest one ``task_output`` or ``wait_shell`` call waits.
MAX_WAIT_SECONDS = 600

#: How ``task`` answers when it started a subagent without waiting, and how
#: ``task_output`` ends when one is still working. A saved workflow reads
#: both (:mod:`locus_code.engine.workflows`), so they are said in one place.
STARTED_AS = "Started in the background as "
NOT_FINISHED = "It has not finished. Do other work, or wait longer."
#: How long a stopped subagent gets to end by itself before it is cut.
STOP_GRACE_SECONDS = 3.0
#: The most of a command's new output one ``wait_shell`` call returns.
WAIT_OUTPUT_CHARS = 12_000
WAIT_POLL_SECONDS = 0.25
#: A pattern longer than this is not a line to wait for.
PATTERN_CHARS = 300
#: The longest message a working subagent is sent.
MESSAGE_CHARS = 4_000
#: How many times a subagent goes on because a message arrived as it finished.
FOLLOW_UPS = 5

BACKGROUND_NOTE = (
    "\n\nSet `background` to true for work you do not need before you can go on: a long "
    "check, a build, research for a later step. The call returns at once with an id; read "
    "the result with task_output when you need it, and do other work meanwhile. Do not "
    "start in the background something whose answer your next step depends on. Something "
    "to add while it works goes to it with task_send."
)

#: Added to the result of the step a subagent was on when a message arrived.
MESSAGE_NOTE = (
    "[A message from the agent that started you, sent while you were working. Take it into "
    "account from here on:\n{messages}]"
)
#: Sent as a new turn when the message arrived after the subagent's last step.
FOLLOW_UP = (
    "A message from the agent that started you arrived as you were finishing:\n{messages}\n\n"
    "Take it into account, do what it asks, and give your final answer again."
)


ISOLATION_NOTE = (
    '\n\nSet `isolation` to "worktree" for a subagent that changes files while you or '
    "another subagent work on the same project: it gets a git worktree of its own, on a "
    "branch of its own, made from the commit you are on. Nothing it changes is in your "
    "checkout until you merge its branch; its answer says where the worktree is and what "
    "it holds. Uncommitted changes of your checkout are not in it."
)

#: Added to the instructions of a subagent that was given a worktree.
ISOLATED_PROMPT = (
    "\n\nYou work in a git worktree of your own: {path}, on branch {branch}. Every path "
    "and every command of yours is there. Do not read or change files of the main checkout "
    "({repo}) or of another worktree. When the work is done, commit it on this branch with "
    "git add and git commit, so that it can be merged, and say in your answer what you "
    "committed."
)


@dataclass
class Isolated:
    """A worktree made for one subagent, and the tools that work in it."""

    name: str
    path: Path
    branch: str
    repo: Path
    tools: list[Any]
    backend: Any = None
    #: Whether the subagent runs behind the turn: stopping the turn leaves it.
    background: bool = False


@dataclass
class Isolation:
    """How a session gives a subagent a worktree, and what becomes of it."""

    #: Make a worktree and the tools for it. Raises when it cannot be made.
    make: Callable[[], Isolated]
    #: The subagent ended: remove a worktree nothing was changed in, and
    #: return what the agent is told about it.
    end: Callable[[Isolated], str]
    #: The subagent is continued: make its worktree again when it is gone.
    again: Callable[[Isolated], None]


class Inbox(HookProvider):
    """Messages for a subagent that is still working.

    A subagent cannot be interrupted in the middle of a step, and a message
    pushed into the middle of its conversation would be gone at the next model
    call. So a message waits here and is added to the result of the next tool
    call that ends: it is read with that result, and it stays in the
    conversation. A message that arrives after the last tool call is sent as
    a turn of its own (see :meth:`Jobs._run`).
    """

    def __init__(self, note: str = MESSAGE_NOTE) -> None:
        self._waiting: list[str] = []
        #: What wraps the messages when they are added to a result.
        self._note = note

    @property
    def priority(self) -> int:
        return HookPriority.DEFAULT

    def put(self, text: str) -> None:
        self._waiting.append(text)

    def take(self) -> list[str]:
        """The messages nobody has read yet. They are not waiting afterwards."""
        waiting, self._waiting = self._waiting, []
        return waiting

    def __len__(self) -> int:
        return len(self._waiting)

    async def on_after_tool_call(self, event: Any) -> None:
        # A failed call has no result to add to: the next one carries the message.
        if not self._waiting or not isinstance(getattr(event, "result", None), str):
            return
        event.result = f"{event.result}\n\n{self._note.format(messages=listed(self.take()))}"


def listed(messages: list[str]) -> str:
    return "\n".join(f"- {message}" for message in messages)


@dataclass
class Job:
    """One subagent working in the background."""

    id: str
    agent: str
    description: str
    task_id: str
    started: float = field(default_factory=time.monotonic)
    status: str = "running"
    result: str = ""
    tool_calls: int = 0
    #: What it is doing now: the title of its latest tool call.
    doing: str = ""
    ended: float | None = None
    #: Whether the agent has read the result.
    collected: bool = False
    stop: threading.Event = field(default_factory=threading.Event)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    runner: asyncio.Task[Any] | None = None
    #: What it was sent while it worked, and has not read yet.
    inbox: Inbox = field(default_factory=Inbox)
    #: The subagent itself: a finished one starts again when it is sent a message.
    subagent: Subagent | None = None
    #: Called when it ends, for a line to add to its result (its worktree).
    after: Callable[[], str] | None = None
    #: Called before it starts again.
    before: Callable[[], None] | None = None

    @property
    def running(self) -> bool:
        return self.status == "running"

    @property
    def seconds(self) -> float:
        return (self.ended or time.monotonic()) - self.started

    def line(self) -> str:
        """One line for a list: what it is and where it stands."""
        took = _took(self.seconds)
        calls = f"{self.tool_calls} tool call{'' if self.tool_calls == 1 else 's'}"
        if self.running:
            now = f", now: {self.doing}" if self.doing else ""
            return f"{self.id} ({self.agent}) {self.description}: running, {calls}, {took}{now}"
        read = "" if self.collected else ", result not read yet"
        return f"{self.id} ({self.agent}) {self.description}: {self.status}, {calls}, {took}{read}"


def _took(seconds: float) -> str:
    return f"{seconds:.0f}s" if seconds < 120 else f"{seconds / 60:.0f}m"


OnUsage = Callable[[dict[str, int] | None, float | None], None]
OnDone = Callable[[Job], Awaitable[None]]


class Jobs:
    """The background subagents of one session."""

    def __init__(self, *, on_usage: OnUsage, on_done: OnDone) -> None:
        self._jobs: dict[str, Job] = {}
        self._count = 0
        self._on_usage = on_usage
        self._on_done = on_done

    # ------------------------------------------------------------ lookup --

    def all(self) -> list[Job]:
        return list(self._jobs.values())

    def running(self) -> list[Job]:
        return [job for job in self._jobs.values() if job.running]

    def find(self, name: str) -> Job | None:
        """A job by its id, or by the ``task_id`` of its conversation."""
        name = name.strip()
        job = self._jobs.get(name)
        if job is not None:
            return job
        return next((j for j in self._jobs.values() if j.task_id == name), None)

    # ------------------------------------------------------------- start --

    def start(
        self,
        subagent: Subagent,
        *,
        agent: str,
        description: str,
        prompt: str,
        inbox: Inbox | None = None,
        after: Callable[[], str] | None = None,
        before: Callable[[], None] | None = None,
    ) -> Job:
        """Run ``subagent`` on ``prompt`` without waiting for it.

        ``inbox`` is the one among the subagent's hooks, when it has one:
        what :meth:`send` puts there is read between two of its steps.
        """
        self._count += 1
        job = Job(
            id=f"bg{self._count}",
            agent=agent,
            description=description.strip() or "background task",
            task_id=subagent.task_id,
            subagent=subagent,
            after=after,
            before=before,
        )
        if inbox is not None:
            job.inbox = inbox
        self._jobs[job.id] = job
        self._launch(job, subagent, prompt)
        return job

    def _launch(self, job: Job, subagent: Subagent, prompt: str) -> None:
        # A context of its own: the turn that starts it ends before it does, and
        # nothing of that turn (its stop signal, its budgets) may follow it.
        context = contextvars.Context()
        context.run(IN_BACKGROUND.set, True)
        job.runner = asyncio.get_running_loop().create_task(
            self._run(job, subagent, prompt), context=context
        )

    def send(self, job: Job, message: str) -> str:
        """Give ``job`` a message. Returns what happened, in words for the sender.

        One that is working reads it after the step it is on. One that has
        finished starts again on it, with the conversation it had.
        """
        message = message.strip()
        if not message:
            return "Nothing was sent: the message is empty."
        if len(message) > MESSAGE_CHARS:
            return f"Nothing was sent: the message is longer than {MESSAGE_CHARS} characters."
        if job.running:
            job.inbox.put(message)
            return f"Sent to {job.id}. It reads the message after the step it is on."
        if job.subagent is None:
            return f"{job.id} has finished and cannot be started again."
        if len(self.running()) >= MAX_RUNNING:
            return (
                f"refused: {MAX_RUNNING} subagents are already working in the background. "
                "Wait for one with task_output, or stop one with task_stop."
            )
        if job.before is not None:
            try:
                job.before()
            except Exception as exc:
                return f"{job.id} cannot be started again: {exc}"
        was = job.status
        job.status = "running"
        job.result = ""
        job.ended = None
        job.collected = False
        job.started = time.monotonic()
        job.stop = threading.Event()
        job.done = asyncio.Event()
        self._launch(job, job.subagent, message)
        return f"{job.id} had ended ({was}). It is working again, on your message."

    async def _run(self, job: Job, subagent: Subagent, prompt: str) -> None:
        try:
            result = await subagent.send(
                prompt, on_event=lambda event: self._on_event(job, event), cancel_signal=job.stop
            )
            # A message that came after its last step was read by nobody: it
            # goes on with it, so that what was sent is never lost.
            for _ in range(FOLLOW_UPS):
                if not len(job.inbox) or job.stop.is_set() or not result.success:
                    break
                result = await subagent.send(
                    FOLLOW_UP.format(messages=listed(job.inbox.take())),
                    on_event=lambda event: self._on_event(job, event),
                    cancel_signal=job.stop,
                )
        except asyncio.CancelledError:
            job.status = "stopped"
        except Exception as exc:
            job.status = "failed"
            job.result = f"The subagent failed: {str(exc).strip() or type(exc).__name__}"
        else:
            job.result = result.text.strip() or "(the subagent finished without a final message)"
            if job.stop.is_set():
                job.status = "stopped"
            elif result.success:
                job.status = "done"
            else:
                job.status = "failed"
                job.result += f"\n\n(It stopped early: {result.stop_reason}.)"
        if job.after is not None:
            with contextlib.suppress(Exception):
                job.result = f"{job.result}\n\n{job.after()}".strip()
        job.ended = time.monotonic()
        job.done.set()
        with contextlib.suppress(Exception):
            await self._on_done(job)

    def _on_event(self, job: Job, event: Any) -> None:
        kind = getattr(event, "event_type", "")
        if kind == "tool_start":
            job.tool_calls += 1
            job.doing = render.tool_title(
                str(getattr(event, "tool_name", "")), dict(getattr(event, "arguments", None) or {})
            )
        elif kind == "model_chunk" and getattr(event, "done", False):
            self._on_usage(getattr(event, "usage", None), getattr(event, "cost_usd", None))

    # -------------------------------------------------------------- stop --

    async def stop(self, job: Job) -> None:
        """Stop ``job``: ask it to end, then cut it if it does not."""
        if not job.running:
            return
        job.stop.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(job.done.wait(), STOP_GRACE_SECONDS)
        if job.running and job.runner is not None:
            job.runner.cancel()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(job.done.wait(), STOP_GRACE_SECONDS)

    def stop_all(self) -> int:
        """Ask every running job to end. Returns how many were running."""
        running = self.running()
        for job in running:
            job.stop.set()
        return len(running)

    async def close(self) -> None:
        """The session is ending: nothing may go on working."""
        for job in self.running():
            job.stop.set()
            if job.runner is not None:
                job.runner.cancel()
        runners = [job.runner for job in self._jobs.values() if job.runner is not None]
        if runners:
            await asyncio.gather(*runners, return_exceptions=True)

    # ------------------------------------------------------------- notes --

    def unread(self) -> list[Job]:
        """Finished jobs whose result the agent has not read."""
        return [job for job in self._jobs.values() if not job.running and not job.collected]

    def report(self, job: Job) -> str:
        """What a finished job has to say, as the agent reads it. Marks it read."""
        job.collected = True
        footer = (
            f"\n\n[task_id={job.task_id}, subagent={job.agent}, {job.status} after "
            f"{_took(job.seconds)} and {job.tool_calls} tool calls — pass task_id to task to "
            "continue this subagent's conversation]"
        )
        return (job.result or "(it was stopped before it reported anything)") + footer


# -------------------------------------------------------------------- tools --


def make_task(
    sdk_task: Tool,
    jobs: Jobs | None,
    *,
    specs: list[AgentSpec],
    pool: Callable[[], list[Tool]],
    model: Any,
    resolve_model: Callable[[str], Any] | None,
    registry: TaskRegistry,
    max_iterations: int,
    default_type: str,
    agent_kwargs: dict[str, Any],
    worktrees: Isolation | None = None,
) -> Tool:
    """The ``task`` tool, able to start a subagent in the background or in a worktree.

    ``sdk_task`` is the SDK's tool: a call that waits for its subagent in the
    session's own folder is handed to it unchanged. ``jobs`` is ``None`` for a
    run nobody attends, where a background subagent would be cut off when the
    answer is given: there a background call waits like any other.
    ``worktrees`` is ``None`` outside a git repository: it makes a subagent's worktree.
    """
    by_name = {spec.name: spec for spec in specs if spec.is_subagent}
    inner = sdk_task.fn
    #: The worktree of each subagent that was given one, by its conversation.
    places: dict[str, Isolated] = {}

    async def task(
        description: str,
        prompt: str,
        subagent_type: str = default_type,
        task_id: str | None = None,
        background: bool = False,
        isolation: str = "",
    ) -> str:
        """Run a subagent and return its final answer.

        Args:
            description: A short (3-5 word) label for the task, for whoever is watching.
            prompt: The full task: what to do, what to return, and any context the
                subagent needs. It sees nothing else.
            subagent_type: Which kind of subagent to use (see the list).
            task_id: Continue an earlier subagent's conversation instead of starting
                a new one. Its type and its worktree are kept.
            background: Start it and return at once, without waiting for the answer.
            isolation: "worktree" gives the subagent a git worktree of its own.
                Leave empty to let it work in your folder.
        """
        if task_id and jobs is not None:
            job = jobs.find(task_id)
            if job is not None and job.running:
                return (
                    f"{job.id} is still working in the background. Send it a message with "
                    "task_send, wait for it with task_output, or stop it with task_stop."
                )
            if job is not None:
                job.collected = True
                task_id = job.task_id
        wanted = isolation.strip().lower()
        if wanted not in ("", "none", "worktree"):
            return f'unknown isolation {isolation!r}: it is "worktree" or empty'
        isolate = wanted == "worktree" and not task_id
        if isolate and worktrees is None:
            return (
                "refused: this project is not a git repository, so a subagent cannot be "
                "given a worktree. Start it without isolation."
            )
        place = places.get(task_id) if task_id else None
        if place is not None and worktrees is not None:
            # Its worktree was removed when it left nothing there: it gets it back.
            try:
                worktrees.again(place)
            except Exception as exc:
                return f"refused: the worktree of {task_id} cannot be made again: {exc}"
        if not isolate and (not background or jobs is None or task_id):
            said = str(
                await inner(
                    description=description,
                    prompt=prompt,
                    subagent_type=subagent_type,
                    task_id=task_id,
                )
            )
            if place is not None and worktrees is not None:
                said = _with_place(said, worktrees.end(place))
            return said
        spec = by_name.get(subagent_type)
        if spec is None:
            return f"unknown subagent_type {subagent_type!r}; available: {', '.join(by_name)}"
        behind = background and jobs is not None
        if behind and jobs is not None and len(jobs.running()) >= MAX_RUNNING:
            return (
                f"refused: {MAX_RUNNING} subagents are already working in the background. "
                "Wait for one with task_output, or stop one with task_stop."
            )
        child_kwargs = dict(agent_kwargs)
        if spec.temperature is not None:
            child_kwargs["temperature"] = spec.temperature
        if spec.token_budget is not None:
            child_kwargs["token_budget"] = spec.token_budget
        if spec.model is None:
            chosen = model
        else:
            chosen = resolve_model(spec.model) if resolve_model is not None else spec.model
        instructions = spec.prompt or DEFAULT_SUBAGENT_PROMPT
        offered = pool()
        if isolate and worktrees is not None:
            try:
                place = worktrees.make()
            except Exception as exc:
                return f"refused: a worktree could not be made for the subagent: {exc}"
            place.background = behind
            offered = place.tools
            instructions += ISOLATED_PROMPT.format(
                path=place.path, branch=place.branch, repo=place.repo
            )
        inbox = Inbox()
        subagent = Subagent(
            model=chosen,
            # A subagent started here does not delegate further.
            tools=[t for t in spec.select_tools(offered) if getattr(t, "name", "") != "task"],
            system_prompt=instructions,
            name=spec.name,
            max_iterations=spec.max_turns or max_iterations,
            # The hooks of the run that starts it: delegating must not be a way
            # around a policy attached to the agent. The inbox is its own.
            hooks=[*parent_hooks(), inbox],
            **child_kwargs,
        )
        registry.add(spec.name, subagent)
        after = before = None
        if place is not None and worktrees is not None:
            places[subagent.task_id] = place
            kept, how = place, worktrees
            after = lambda: how.end(kept)  # noqa: E731
            before = lambda: how.again(kept)  # noqa: E731
        if not behind or jobs is None:
            # It was given a worktree and the agent waits for it.
            result = await subagent.send(prompt)
            said = result.text.strip() or "(the subagent finished without a final message)"
            parts = [f"task_id={result.task_id}", f"subagent={spec.name}"]
            if not result.success:
                parts.append(f"stopped={result.stop_reason}")
            footer = f"[{', '.join(parts)} — pass task_id to continue this subagent's conversation]"
            return _with_place(f"{said}\n\n{footer}", after() if after is not None else "")
        job = jobs.start(
            subagent,
            agent=spec.name,
            description=description,
            prompt=prompt,
            inbox=inbox,
            after=after,
            before=before,
        )
        where = f" in a worktree of its own ({place.path})" if place is not None else ""
        return (
            f"{STARTED_AS}{job.id} ({spec.name}){where}. Go on with other "
            f'work. Read its result with task_output(task_id="{job.id}"); you are told when '
            "it finishes while you are idle."
        )

    description = (
        sdk_task.description
        + (BACKGROUND_NOTE if jobs is not None else "")
        + (ISOLATION_NOTE if worktrees is not None else "")
    )
    return tool(name="task", description=description, emits_progress=True)(task)


def _with_place(said: str, place: str) -> str:
    """``said`` with what became of the subagent's worktree, before its closing line."""
    if not place:
        return said
    head, mark, footer = said.rpartition("\n\n[task_id=")
    if not mark:
        return f"{said}\n\n{place}"
    return f"{head}\n\n{place}\n\n[task_id={footer}"


def make_tools(jobs: Jobs) -> list[Tool]:
    """``task_output``, ``task_send`` and ``task_stop``."""

    async def task_output(task_id: str = "", wait_seconds: int = 0) -> str:
        """Read what a background subagent has to say, or list the background subagents.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...). Leave empty to list them all.
            wait_seconds: How long to wait for it to finish when it is still working
                (0 to 600). 0 returns where it stands now.
        """
        if not task_id.strip():
            found = jobs.all()
            if not found:
                return "No subagent has been started in the background."
            return "\n".join(job.line() for job in found)
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        wait = max(0, min(int(wait_seconds), MAX_WAIT_SECONDS))
        if job.running and wait:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(job.done.wait(), wait)
        if job.running:
            return job.line() + f"\n{NOT_FINISHED}"
        return jobs.report(job)

    async def task_send(task_id: str, message: str) -> str:
        """Send a message to a background subagent.

        One that is still working reads it after the step it is on, without
        stopping: use it to add something you learned, to narrow the task or to
        correct its course. One that has finished starts working again on the
        message, with the conversation it had.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...).
            message: What to tell it. It sees nothing else of this conversation.
        """
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        return jobs.send(job, message)

    async def task_stop(task_id: str) -> str:
        """Stop a background subagent.

        Args:
            task_id: The id `task` returned (bg1, bg2, ...).
        """
        job = jobs.find(task_id)
        if job is None:
            known = ", ".join(j.id for j in jobs.all()) or "none"
            return f"No background subagent {task_id!r}. Known: {known}."
        if not job.running:
            return f"{job.id} had already finished ({job.status})."
        await jobs.stop(job)
        if job.running:
            return f"{job.id} was asked to stop and has not ended yet."
        return f"Stopped {job.id} after {_took(job.seconds)} and {job.tool_calls} tool calls."

    return [
        tool(name="task_output", read_only=True)(task_output),
        tool(name="task_send")(task_send),
        tool(name="task_stop")(task_stop),
    ]


def make_wait_shell(backend: Any) -> Tool:
    """The ``wait_shell`` tool: wait for a background command."""
    offsets: dict[str, int] = {}

    async def wait_shell(handle: str, seconds: int = 60, until: str = "") -> str:
        """Wait for a background command instead of polling it.

        Returns when the command exits, when its new output has a line matching
        `until`, or after `seconds`, whichever comes first, with the output printed
        since the last wait.

        Args:
            handle: The handle bash returned for the background command (sh1, sh2, ...).
            seconds: The longest to wait (1 to 600).
            until: A regular expression. The wait ends at the first new line it matches,
                for example "listening on|ERROR". Leave empty to wait for the exit.
        """
        pattern = None
        if until.strip():
            if len(until) > PATTERN_CHARS:
                return f"Error: `until` is longer than {PATTERN_CHARS} characters."
            try:
                pattern = re.compile(until)
            except re.error as exc:
                return f"Error: `until` is not a regular expression: {exc}"
        deadline = time.monotonic() + max(1, min(int(seconds), MAX_WAIT_SECONDS))
        start = offsets.get(handle, 0)
        seen = start
        matched: str | None = None
        while True:
            try:
                read = await asyncio.to_thread(backend.read_background, handle, seen)
            except JobError as exc:
                return f"Error: {exc}"
            status = read.status
            if pattern is not None and read.data:
                for line in read.data.decode("utf-8", errors="replace").splitlines():
                    if pattern.search(line):
                        matched = line.strip()
                        break
            seen = read.offset
            if matched is not None or not status.running or time.monotonic() >= deadline:
                break
            await asyncio.sleep(WAIT_POLL_SECONDS)
        try:
            shown = await asyncio.to_thread(backend.read_background, handle, start)
        except JobError as exc:
            return f"Error: {exc}"
        offsets[handle] = shown.offset
        text = render.cap(
            shown.data.decode("utf-8", errors="replace").rstrip("\n"),
            WAIT_OUTPUT_CHARS,
            WAIT_OUTPUT_CHARS // 2,
        )
        if matched is not None:
            head = f"{handle} printed a line matching `until`: {matched[:200]}"
        elif not status.running:
            head = f"{handle} exited with code {status.exit_code} after {status.elapsed_s:.0f}s."
        else:
            head = f"{handle} is still running after the wait ({status.elapsed_s:.0f}s so far)."
        return f"{head}\n{text or '(no new output)'}"

    return tool(name="wait_shell", read_only=True)(wait_shell)


# ------------------------------------------------------- finished commands --


class ShellWatch:
    """Notices when a command left in the background has exited.

    The harness tells nobody: the agent finds out the next time it reads the
    command's output. This remembers which commands were running, and
    :meth:`finished` names the ones that have ended since it last looked.
    """

    def __init__(self, backend: Any) -> None:
        self.backend = backend
        self._running: dict[str, str] = {}

    def look(self) -> list[Any]:
        """The background commands that ended since the last look."""
        try:
            jobs = list(self.backend.list_background())
        except Exception:
            return []
        ended = []
        now: dict[str, str] = {}
        for job in jobs:
            if job.running:
                now[job.handle] = job.command
            elif job.handle in self._running:
                ended.append(job)
        self._running = now
        return ended

    @property
    def watching(self) -> bool:
        return bool(self._running)
