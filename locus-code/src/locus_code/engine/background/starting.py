# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``task`` with its background and isolation arguments: a subagent started in the session's
folder or in a worktree of its own, waited for or left working.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from locus.agent.subagent import Subagent, parent_hooks
from locus.agent.tasks import DEFAULT_SUBAGENT_PROMPT, TaskRegistry
from locus.tools import tool

from locus_code.engine.background.base import (
    BACKGROUND_NOTE,
    ISOLATED_PROMPT,
    ISOLATION_NOTE,
    MAX_RUNNING,
    STARTED_AS,
    Isolated,
    Isolation,
)
from locus_code.engine.background.jobs import Inbox, Jobs

if TYPE_CHECKING:
    from locus.agent import AgentSpec
    from locus.tools.decorator import Tool


@dataclass
class _Starter:
    """What one ``task`` tool starts subagents with; the arguments of :func:`make_task`."""

    inner: Any
    jobs: Jobs | None
    by_name: dict[str, AgentSpec]
    pool: Callable[[], list[Tool]]
    model: Any
    resolve_model: Callable[[str], Any] | None
    registry: TaskRegistry
    max_iterations: int
    agent_kwargs: dict[str, Any]
    worktrees: Isolation | None
    #: The worktree of each subagent that was given one, by its conversation.
    places: dict[str, Isolated] = field(default_factory=dict)

    def earlier(self, task_id: str | None) -> tuple[str, str | None]:
        """Why the subagent ``task_id`` names cannot be continued yet, and its conversation."""
        if not task_id or self.jobs is None:
            return "", task_id
        job = self.jobs.find(task_id)
        if job is not None and job.running:
            return (
                f"{job.id} is still working in the background. Send it a message with "
                "task_send, wait for it with task_output, or stop it with task_stop."
            ), task_id
        if job is not None:
            job.collected = True
            task_id = job.task_id
        return "", task_id

    async def handed_on(
        self,
        description: str,
        prompt: str,
        subagent_type: str,
        task_id: str | None,
        place: Isolated | None,
    ) -> str:
        """A call that waits in the session's own folder, or continues a conversation: the SDK's."""
        said = str(
            await self.inner(
                description=description,
                prompt=prompt,
                subagent_type=subagent_type,
                task_id=task_id,
            )
        )
        if place is not None and self.worktrees is not None:
            said = _with_place(said, self.worktrees.end(place))
        return said

    def settings(self, spec: AgentSpec) -> tuple[dict[str, Any], Any]:
        """The keyword arguments and the model of a subagent of this kind."""
        child_kwargs = dict(self.agent_kwargs)
        if spec.temperature is not None:
            child_kwargs["temperature"] = spec.temperature
        if spec.token_budget is not None:
            child_kwargs["token_budget"] = spec.token_budget
        if spec.model is None:
            chosen = self.model
        else:
            chosen = (
                self.resolve_model(spec.model) if self.resolve_model is not None else spec.model
            )
        return child_kwargs, chosen

    async def run(
        self,
        description: str,
        prompt: str,
        subagent_type: str,
        task_id: str | None,
        background: bool,
        isolation: str,
    ) -> str:
        """One call of ``task``."""
        refusal, task_id = self.earlier(task_id)
        if refusal:
            return refusal
        wanted = isolation.strip().lower()
        if wanted not in ("", "none", "worktree"):
            return f'unknown isolation {isolation!r}: it is "worktree" or empty'
        isolate = wanted == "worktree" and not task_id
        if isolate and self.worktrees is None:
            return (
                "refused: this project is not a git repository, so a subagent cannot be "
                "given a worktree. Start it without isolation."
            )
        place = self.places.get(task_id) if task_id else None
        if place is not None and self.worktrees is not None:
            # Its worktree was removed when it left nothing there: it gets it back.
            try:
                self.worktrees.again(place)
            except Exception as exc:
                return f"refused: the worktree of {task_id} cannot be made again: {exc}"
        if not isolate and (not background or self.jobs is None or task_id):
            return await self.handed_on(description, prompt, subagent_type, task_id, place)
        spec = self.by_name.get(subagent_type)
        if spec is None:
            return f"unknown subagent_type {subagent_type!r}; available: {', '.join(self.by_name)}"
        behind = background and self.jobs is not None
        if behind and self.jobs is not None and len(self.jobs.running()) >= MAX_RUNNING:
            return (
                f"refused: {MAX_RUNNING} subagents are already working in the background. "
                "Wait for one with task_output, or stop one with task_stop."
            )
        child_kwargs, chosen = self.settings(spec)
        instructions = spec.prompt or DEFAULT_SUBAGENT_PROMPT
        offered = self.pool()
        if isolate and self.worktrees is not None:
            try:
                place = self.worktrees.make()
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
            max_iterations=spec.max_turns or self.max_iterations,
            # The hooks of the run that starts it: delegating must not be a way
            # around a policy attached to the agent. The inbox is its own.
            hooks=[*parent_hooks(), inbox],
            **child_kwargs,
        )
        self.registry.add(spec.name, subagent)
        after = before = None
        if place is not None and self.worktrees is not None:
            self.places[subagent.task_id] = place
            kept, how = place, self.worktrees
            after = lambda: how.end(kept)  # noqa: E731
            before = lambda: how.again(kept)  # noqa: E731
        if not behind or self.jobs is None:
            # It was given a worktree and the agent waits for it.
            return await _waited(subagent, spec.name, prompt, after)
        job = self.jobs.start(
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


async def _waited(
    subagent: Subagent, name: str, prompt: str, after: Callable[[], str] | None
) -> str:
    """The answer of a subagent the agent waits for, with what became of its worktree."""
    result = await subagent.send(prompt)
    said = result.text.strip() or "(the subagent finished without a final message)"
    parts = [f"task_id={result.task_id}", f"subagent={name}"]
    if not result.success:
        parts.append(f"stopped={result.stop_reason}")
    footer = f"[{', '.join(parts)} — pass task_id to continue this subagent's conversation]"
    return _with_place(f"{said}\n\n{footer}", after() if after is not None else "")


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
    starter = _Starter(
        inner=sdk_task.fn,
        jobs=jobs,
        by_name={spec.name: spec for spec in specs if spec.is_subagent},
        pool=pool,
        model=model,
        resolve_model=resolve_model,
        registry=registry,
        max_iterations=max_iterations,
        agent_kwargs=agent_kwargs,
        worktrees=worktrees,
    )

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
        return await starter.run(description, prompt, subagent_type, task_id, background, isolation)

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
