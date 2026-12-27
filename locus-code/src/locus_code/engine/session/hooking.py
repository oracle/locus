# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The hooks of the settings, at the points only a session knows of.

The SDK's :class:`~locus.hooks.ExternalHooks` runs a hook for a tool call, a
prompt and the end of a run. Three more events are the session's to fire:

``SubagentStop``
    A subagent is about to hand in its answer. The hook is the final-answer
    check of the subagent's own run, so a block sends it back to work.
``PreCompact``
    The agent is about to summarize the conversation by itself, in the middle
    of a turn (``/compact`` fires it too, in ``sidedoors``). The context the
    hook answers with is added to what the summary is told to keep.
``Notification``
    The session waits for the person: a call needs their approval, or the
    agent asked them a question. Nothing waits for the hook.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus.hooks.provider import HookPriority, HookProvider

from locus_code.engine import extras, fitting
from locus_code.engine.session.assembly import STOP_HOOK_ROUNDS
from locus_code.engine.session.metering import Meter

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: What a ``Notification`` hook is told the session waits for.
NEEDS_APPROVAL = "permission_prompt"
ASKS = "question"


class BeforeCompaction(HookProvider):
    """Runs the ``PreCompact`` hooks before the agent compacts by itself."""

    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def priority(self) -> int:
        return int(HookPriority.SECURITY_DEFAULT)

    async def on_before_compaction(self, event: Any) -> None:
        said = await self._session._lifecycle(
            "PreCompact", {"trigger": "auto", "custom_instructions": event.instructions or ""}
        )
        if said:
            # The last point at which the whole conversation is there: the
            # context a hook answers with is what the summary is told to keep.
            event.instructions = f"{event.instructions}\n{said}" if event.instructions else said


def _settings_hooks(self: Session) -> list[Any]:
    """Build the hooks the settings name, for the agent being put together.

    Returns what goes on the agent: the SDK's provider, the one that fires
    ``PreCompact`` where the settings name that event, and the one that counts
    what the subagents spend, which every session has.
    """
    problems: list[str] = []
    hooks = extras.build_hooks(
        self.settings,
        cwd=self.cwd,
        session_id=self.id,
        gate=self.gate,
        problems=problems,
        mode=lambda: self.meta.mode,
        on_run=self._on_hook_run,
    )
    self._hooks = hooks[0] if hooks else None
    self._program_hooks[:] = hooks
    self._stop_check = None
    if hooks and hooks[0].config.has("Stop"):
        # A Stop hook that blocks sends the model back to work.
        self._stop_check = hooks[0].verifier("Stop")
    self.problems.extend(problem for problem in problems if problem not in self.problems)
    # Every session has these two: what the subagents spend is counted, and a
    # step is held to what fits in the window.
    own = [Meter(self), fitting.of(self)]
    if hooks and hooks[0].config.has("PreCompact"):
        return [*hooks, BeforeCompaction(self), *own]
    return [*hooks, *own]


def _subagent_stop(self: Session) -> dict[str, Any]:
    """What a subagent's run is given so that ``SubagentStop`` hooks check its answer."""
    hooks = self._hooks
    if hooks is None or not hooks.config.has("SubagentStop"):
        return {}

    async def verify(draft: str, ctx: Any) -> str | None:
        run = getattr(ctx, "run", None)
        out = await hooks.arun(
            "SubagentStop",
            {
                "stop_hook_active": ctx.attempt > 0,
                "last_assistant_message": draft,
                "agent_type": str(getattr(run, "agent_name", "") or ""),
            },
            session_id=self.id,
        )
        if out.stop or not out.blocked:
            return None
        return str(out.reason or "a SubagentStop hook asked for more work before finishing")

    return {
        "final_answer_verifier": verify,
        "final_answer_verifier_max_replans": STOP_HOOK_ROUNDS,
    }


def _needs_person(self: Session, kind: str, message: str) -> None:
    """The session waits for the person: run the ``Notification`` hooks, without waiting.

    A hook that tells the person (a sound, a message on their phone) must not
    hold up the question it tells them of.
    """
    hooks = self._hooks
    if hooks is None or not hooks.config.has("Notification"):
        return
    task = asyncio.get_running_loop().create_task(
        self._lifecycle("Notification", {"notification_type": kind, "message": message})
    )
    self._background.add(task)
    task.add_done_callback(self._background.discard)
