# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Manual compaction: replace a conversation with a summary of itself.

The SDK compacts by itself when the context nears the model's window. This is
the same compaction, run when the person asks for it: the SDK's
:class:`~locus.memory.compaction.ContextCompactor` with its threshold lowered
so that it always acts. The summary is written by the session's own model, the
last turns are kept word for word, and the result is saved as a new
checkpoint, so the earlier one is still there to inspect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.memory.compaction import CompactionTracker, ContextCompactor

if TYPE_CHECKING:
    from locus_code.engine.session import Session

#: The window assumed for a model whose own is unknown.
FALLBACK_WINDOW = 128_000

#: Recent turns kept as they were; everything older becomes the summary.
KEPT_TURNS = 2


class NothingToCompact(Exception):
    """The conversation is too short for a summary to save anything."""


async def compact_thread(session: Session, instructions: str = "") -> tuple[int, int]:
    """Compact the session's conversation. Returns its size before and after, in tokens."""
    try:
        state = await session.agent.get_state(session.id)
    except Exception as exc:
        raise NothingToCompact("There is not enough conversation to summarize yet.") from exc
    messages = list(state.messages) if state is not None else []
    if len(messages) < 4:
        raise NothingToCompact("There is not enough conversation to summarize yet.")

    window = session.context_size or FALLBACK_WINDOW
    compactor = ContextCompactor(
        context_length=window,
        summary_model=session.agent.model,
        # A threshold this low is under any conversation: compact now.
        trigger_fraction=1e-6,
        tail_turns=KEPT_TURNS,
    )
    outcome = await compactor.compact(
        messages,
        iteration=0,
        tracker=CompactionTracker(),
        instructions=instructions.strip() or None,
        # With the observation pack on, what is cleared stays readable with obs_recall.
        archive=session._observation_archive(),
    )
    session.count_usage(outcome.usage if outcome is not None else None)
    if outcome is None or outcome.tokens_after >= outcome.tokens_before:
        raise NothingToCompact(
            "The conversation is short enough that a summary would not be smaller."
        )

    await session.checkpointer.save(
        # A server-side continuation token would point at the old history.
        state.model_copy(update={"messages": tuple(outcome.messages)}).with_provider_state(None),
        session.id,
        metadata={"source": "manual_compaction"},
    )
    return int(outcome.tokens_before), int(outcome.tokens_after)
