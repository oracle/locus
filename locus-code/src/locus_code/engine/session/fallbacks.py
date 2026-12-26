# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The models that answer when the session's own does not: built, told of, and counted."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus_code.engine import fallback as fallback_mod
from locus_code.engine import models

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _with_fallback(self: Session, model: Any) -> Any:
    """``model`` with the fallback models of the settings behind it, when they name any."""
    problems: list[str] = []
    config = fallback_mod.read(self.settings, self.meta.model, problems)
    self._fallback_names = ()
    if config.models:
        model, self._fallback_names = fallback_mod.chain(
            self.meta.model,
            model,
            config,
            build=lambda name: models.build_model(name, self.settings),
            on_event=self._on_fallback,
            problems=problems,
        )
    self.problems.extend(problem for problem in problems if problem not in self.problems)
    return model


def _served_by(self: Session, event: Any) -> str | None:
    """The fallback model that wrote the answer ``event`` ends; ``None`` for the session's own.

    A call is priced by the model that answered it, and counted for it.
    """
    name = getattr(event, "model", None)
    if not name or name not in self._fallback_names:
        return None
    self._answered = {**self._answered, name: self._answered.get(name, 0) + 1}
    return str(name)


def _on_fallback(self: Session, event: Any) -> None:
    """A model did not answer, or is left out for a while: tell the person, and keep it."""
    if event.kind == "fallback":
        why = fallback_mod.reason_in_words(event.reason, event.error)
        tiers = (self.meta.model, *self._fallback_names)
        following = tiers[event.next_tier] if event.next_tier is not None else None
        title = f"{event.model} did not answer"
        detail = f"{why[:1].upper()}{why[1:]}. " + (
            f"{following} is asked instead." if following else "No other model is left to ask."
        )
    elif event.kind == "breaker" and event.state == "open":
        title = f"{event.model} is left out for now"
        detail = "It failed several times in a row. It is tried again in half a minute."
    else:
        return

    async def say() -> None:
        await self._tell("warning", title, detail)

    try:
        task = asyncio.get_running_loop().create_task(say())
    except RuntimeError:
        return  # reported from where no loop runs: the turn's own failure says it
    self._background.add(task)
    task.add_done_callback(self._background.discard)


def fallback_status(self: Session) -> str:
    """The fallback models as ``/status`` shows them; ``""`` when there are none."""
    if not self._fallback_names:
        return ""
    line = ", then ".join(self._fallback_names)
    answered = sum(self._answered.values())
    if answered:
        line += f" · answered {answered} call{'' if answered == 1 else 's'}"
    return line


def answered_by(self: Session) -> dict[str, int]:
    """How many calls each fallback model answered in this run of the session."""
    return dict(self._answered)
