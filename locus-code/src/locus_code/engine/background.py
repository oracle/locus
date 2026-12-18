# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Work that goes on while the agent does something else.

Two things can run in the background of a session: a subagent started with
``task(background=true)``, and a command started with ``bash(background=true)``.
This module keeps track of the first kind and adds what both were missing:

- ``task`` with a ``background`` argument: the call returns at once with an
  id, the subagent keeps working, and the agent goes on with something else.
- ``task_output``: what a background subagent has to say, waiting for it up
  to a number of seconds; with no id, the list of them.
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
from typing import TYPE_CHECKING, Any

from locus.agent.subagent import Subagent, parent_hooks
from locus.agent.tasks import DEFAULT_SUBAGENT_PROMPT, TaskRegistry
from locus.harness import JobError
from locus.tools import tool

from locus_code.engine import render
from locus_code.engine.permissions import IN_BACKGROUND

if TYPE_CHECKING:
    from locus.agent import AgentSpec
    from locus.tools.decorator import Tool

#: The tools that manage background subagents. The agent the person talks to
#: has them; a subagent does not.
NAMES = ("task_output", "task_stop")

#: How many background subagents may run at once.
MAX_RUNNING = 6
#: The longest one ``task_output`` or ``wait_shell`` call waits.
MAX_WAIT_SECONDS = 600
#: How long a stopped subagent gets to end by itself before it is cut.
STOP_GRACE_SECONDS = 3.0
#: The most of a command's new output one ``wait_shell`` call returns.
WAIT_OUTPUT_CHARS = 12_000
WAIT_POLL_SECONDS = 0.25
#: A pattern longer than this is not a line to wait for.
PATTERN_CHARS = 300

BACKGROUND_NOTE = (
    "\n\nSet `background` to true for work you do not need before you can go on: a long "
    "check, a build, research for a later step. The call returns at once with an id; read "
    "the result with task_output when you need it, and do other work meanwhile. Do not "
    "start in the background something whose answer your next step depends on."
)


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

    def start(self, subagent: Subagent, *, agent: str, description: str, prompt: str) -> Job:
        """Run ``subagent`` on ``prompt`` without waiting for it."""
        self._count += 1
        job = Job(
            id=f"bg{self._count}",
            agent=agent,
            description=description.strip() or "background task",
            task_id=subagent.task_id,
        )
        self._jobs[job.id] = job
        # A context of its own: the turn that starts it ends before it does, and
        # nothing of that turn (its stop signal, its budgets) may follow it.
        context = contextvars.Context()
        context.run(IN_BACKGROUND.set, True)
        job.runner = asyncio.get_running_loop().create_task(
            self._run(job, subagent, prompt), context=context
        )
        return job

    async def _run(self, job: Job, subagent: Subagent, prompt: str) -> None:
        try:
            result = await subagent.send(
                prompt, on_event=lambda event: self._on_event(job, event), cancel_signal=job.stop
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
) -> Tool:
    """The ``task`` tool, able to start a subagent in the background.

    ``sdk_task`` is the SDK's tool: a call that waits for its subagent is
    handed to it unchanged. ``jobs`` is ``None`` for a run nobody attends,
    where a background subagent would be cut off when the answer is given:
    there a background call waits like any other.
    """
    by_name = {spec.name: spec for spec in specs if spec.is_subagent}
    inner = sdk_task.fn

    async def task(
        description: str,
        prompt: str,
        subagent_type: str = default_type,
        task_id: str | None = None,
        background: bool = False,
    ) -> str:
        """Run a subagent and return its final answer.

        Args:
            description: A short (3-5 word) label for the task, for whoever is watching.
            prompt: The full task: what to do, what to return, and any context the
                subagent needs. It sees nothing else.
            subagent_type: Which kind of subagent to use (see the list).
            task_id: Continue an earlier subagent's conversation instead of starting
                a new one. Its type is kept.
            background: Start it and return at once, without waiting for the answer.
        """
        if task_id and jobs is not None:
            job = jobs.find(task_id)
            if job is not None and job.running:
                return (
                    f"{job.id} is still working in the background. Wait for it with "
                    f"task_output, or stop it with task_stop, before sending it more."
                )
            if job is not None:
                job.collected = True
                task_id = job.task_id
        if not background or jobs is None or task_id:
            return str(
                await inner(
                    description=description,
                    prompt=prompt,
                    subagent_type=subagent_type,
                    task_id=task_id,
                )
            )
        spec = by_name.get(subagent_type)
        if spec is None:
            return f"unknown subagent_type {subagent_type!r}; available: {', '.join(by_name)}"
        if len(jobs.running()) >= MAX_RUNNING:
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
        subagent = Subagent(
            model=chosen,
            # A background subagent does not delegate further.
            tools=[t for t in spec.select_tools(pool()) if getattr(t, "name", "") != "task"],
            system_prompt=spec.prompt or DEFAULT_SUBAGENT_PROMPT,
            name=spec.name,
            max_iterations=spec.max_turns or max_iterations,
            # The hooks of the run that starts it: delegating must not be a way
            # around a policy attached to the agent.
            hooks=list(parent_hooks()),
            **child_kwargs,
        )
        registry.add(spec.name, subagent)
        job = jobs.start(subagent, agent=spec.name, description=description, prompt=prompt)
        return (
            f"Started in the background as {job.id} ({spec.name}). Go on with other work. "
            f'Read its result with task_output(task_id="{job.id}"); you are told when it '
            "finishes while you are idle."
        )

    description = sdk_task.description + (BACKGROUND_NOTE if jobs is not None else "")
    return tool(name="task", description=description, emits_progress=True)(task)


def make_tools(jobs: Jobs) -> list[Tool]:
    """``task_output`` and ``task_stop``."""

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
            return job.line() + "\nIt has not finished. Do other work, or wait longer."
        return jobs.report(job)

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
