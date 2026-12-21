# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The background subagents of a session: each one's inbox and state, and the table that
starts, follows and stops them.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from locus.agent.subagent import Subagent
from locus.hooks.provider import HookPriority, HookProvider

from locus_code.engine import render
from locus_code.engine.background.base import (
    FOLLOW_UP,
    FOLLOW_UPS,
    MAX_RUNNING,
    MESSAGE_CHARS,
    MESSAGE_NOTE,
    STOP_GRACE_SECONDS,
)
from locus_code.engine.permissions import IN_BACKGROUND

if TYPE_CHECKING:
    pass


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
