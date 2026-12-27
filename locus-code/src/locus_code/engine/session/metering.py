# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the session's subagents spend, counted call by call.

The agent's own model calls are counted as its stream ends each of them. A
subagent does not stream: it runs to its end inside a tool call, or behind the
conversation. Its model calls are counted here, by a hook the subagent inherits
from the agent that started it, so that each call is in the session's totals,
and against its spending limit, the moment it returns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from locus.hooks.provider import HookPriority, HookProvider

from locus_code.engine.permissions import IN_BACKGROUND
from locus_code.engine.session.common import _tokens

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


class Meter(HookProvider):
    """Counts each model call of a subagent of ``session``."""

    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def priority(self) -> int:
        return int(HookPriority.OBSERVABILITY_DEFAULT)

    async def on_after_model_call(self, event: Any) -> None:
        run = getattr(event, "run", None)
        if run is None or run.thread_id == self._session.id:
            return  # the agent's own call: counted where its stream ends it
        self._session._child_call(event.response, str(run.agent_name or ""))


def _child_call(self: Session, response: Any, agent: str) -> None:
    """A subagent of kind ``agent`` made a model call: count it, at the price of the
    model that answered."""
    usage = getattr(response, "usage", None) or None
    answered = (getattr(response, "metadata", None) or {}).get("fallback") or {}
    model = answered.get("model")
    if model in self._fallback_names:
        self._answered = {**self._answered, model: self._answered.get(model, 0) + 1}
    else:
        # The model its own file names, when it names one; else the session's.
        model = self._subagent_models.get(agent)
    if usage:
        step = _tokens(usage)
        self.tokens.add(step)
        turn = self._turn
        if turn is not None and not IN_BACKGROUND.get():
            turn.tokens.add(step)
        self.meta.tokens = self.tokens.as_dict()
    self._spend(usage, model=model, reported=getattr(response, "cost_usd", None))
