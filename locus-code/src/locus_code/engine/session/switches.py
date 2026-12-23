# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What can be changed while a session runs: its mode and its model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus_code.engine import (
    models,
    pictures,
)
from locus_code.engine.session.common import BYPASS_WARNING
from locus_code.engine.views import (
    BYPASS,
    MODE_IDS,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def set_mode(self: Session, mode: str) -> None:
    if mode not in MODE_IDS and mode != BYPASS:
        raise ValueError(f"unknown mode {mode!r}")
    if mode == self.meta.mode:
        return
    if mode in self.settings.disabled_modes:
        raise ValueError(
            f"the {mode} mode is turned off by your administrator ({self.settings.managed})"
        )
    if mode == BYPASS:
        await self._confirm_bypass()
    self.meta.mode = mode
    self.gate.mode = mode
    self.store.save_meta(self.meta)
    await self.host.mode(mode)
    if mode == "auto" and self.reviewer is not None:
        self.reviewer.warm()  # its model is chosen before the first call needs it
    if mode == BYPASS:
        await self.host.notice("warning", "Bypass permissions is on", BYPASS_WARNING)


async def set_model(self: Session, model: str) -> None:
    """Continue this conversation on another model."""
    name = models.validate(model)
    if name == self.meta.model:
        return
    previous = self.meta.model
    self.meta.model = name
    try:
        self._build()
    except Exception:
        self.meta.model = previous
        self._build()
        raise
    self.store.save_meta(self.meta)
    await self.host.model(name)
    await self.host.usage(self.usage())
    if not self.sees_pictures and await self._drop_pictures():
        await self.host.notice(
            "warning",
            f"{name} cannot see pictures",
            "The pictures sent earlier in this conversation were taken out of it: "
            "a request that carries one would be refused. Send them again after "
            "switching back to a model marked vision.",
        )


async def _drop_pictures(self: Session) -> int:
    """Take the person's pictures out of the saved conversation.

    A model that cannot see pictures refuses a request that carries one,
    and every request carries the whole conversation. Returns how many
    messages changed. Pictures in tool results stay: an adapter leaves
    those out by itself for a model that cannot see them.
    """
    try:
        state = await self.agent.get_state(self.id)
    except Exception:
        return 0
    if state is None:
        return 0
    changed = 0
    messages = []
    for message in state.messages:
        content = getattr(message, "content", None)
        role = str(getattr(getattr(message, "role", ""), "value", ""))
        if role == "user" and isinstance(content, str) and pictures.count(content):
            message = message.model_copy(update={"content": pictures.removed(content)})
            changed += 1
        messages.append(message)
    if changed:
        await self.checkpointer.save(
            state.model_copy(update={"messages": tuple(messages)}),
            self.id,
            metadata={"source": "pictures_removed"},
        )
    return changed
