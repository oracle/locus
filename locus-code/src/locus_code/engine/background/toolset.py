# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools for background work: ``task`` with its background and isolation arguments, the
tools that read, message and stop a subagent, and ``wait_shell``.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from locus.agent.subagent import Subagent, parent_hooks
from locus.agent.tasks import DEFAULT_SUBAGENT_PROMPT, TaskRegistry
from locus.harness import JobError
from locus.tools import tool

from locus_code.engine import render
from locus_code.engine.background.base import (
    BACKGROUND_NOTE,
    ISOLATED_PROMPT,
    ISOLATION_NOTE,
    MAX_RUNNING,
    MAX_WAIT_SECONDS,
    NOT_FINISHED,
    PATTERN_CHARS,
    STARTED_AS,
    WAIT_OUTPUT_CHARS,
    WAIT_POLL_SECONDS,
    Isolated,
    Isolation,
)
from locus_code.engine.background.jobs import Inbox, Jobs, _took

if TYPE_CHECKING:
    from locus.agent import AgentSpec
    from locus.tools.decorator import Tool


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
