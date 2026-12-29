# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What one step brings back fits in the context window.

A model can ask for many tools at once: a dozen files, read in one step. When
the results together are more than the window has room for, the agent has to
make room before the model has read any of them, and it does so by clearing
tool results: the model is then asked to go on from results it never saw.

So the results of one step are held to what fits. They are taken in the order
the model asked for them. Once the step has brought back as much as the model
can be sent, each further result is *held back*: kept whole under a key, as a
dropped result is (:mod:`~locus_code.engine.dropped`), with a note in its
place that says so and names the key. The model reads what it was given, and
asks for the rest in later steps. Nothing is cleared unread.

How much fits
-------------

The agent compacts when the conversation reaches a threshold a little under
the model's window (the SDK's :class:`~locus.memory.compaction.ContextCompactor`).
A step may bring back:

- half of what is left under that threshold, where that is a good part of the
  window: no room has to be made, the model reads everything, and it can take
  further steps before any is. Half, because a step that fills the window to
  the brim leaves the next one nothing: the first result after it clears most
  of what was just read. It also leaves room for the estimate of tokens to be
  wrong, which it is for logs and code, without the request passing the window;
- where little is left, as much as a compaction always keeps whole, less a
  margin: room is made by clearing results the model has read already, and
  this step's survive.

On a model with a large window the first is all that ever applies, and half of
what is left there is more than a step brings back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from locus.core.messages import Message, Role
from locus.hooks.provider import HookPriority, HookProvider
from locus.memory.compaction import ContextCompactor

from locus_code.engine import dropped
from locus_code.engine.session.common import _tokens

#: The share of what a compaction keeps whole that one step may fill: the rest
#: is for the difference between an estimate of tokens and the provider's count.
KEPT_SHARE = 0.8

#: The share of the threshold left free for what a request carries beside the
#: results: the notes for what was held back, and the estimate's error.
MARGIN_SHARE = 0.05

#: How many runs are remembered: past it, the one that was quiet the longest is forgotten.
MAX_RUNS = 256

#: Tools that read back what is kept. Their own results are not kept a second time.
READS_BACK = frozenset({"fetch_tool_result", "obs_recall"})


@dataclass
class Step:
    """One run's step: the context as the model was last sent it, and the room for results."""

    #: An estimate of the request the step began with, in tokens.
    sent: int = 0
    #: How many tokens of results the step may still bring back; ``None`` before
    #: the model has answered, and for a run nothing is known about.
    room: int | None = None
    #: How many results of the step the model is sent whole, and how many were held back.
    through: int = 0
    held: int = 0
    #: The words of the request the step works on.
    said: frozenset[str] = frozenset()


def held_note(tool: str, about: str, size: int, key: str | None, near: str = "") -> str:
    """What the model is sent in place of a result that was held back.

    ``near`` has the lines of the result nearest to the request
    (:func:`~locus_code.engine.dropped.near`).
    """
    what = f"{size:,} characters from {tool}" + (f" ({about})" if about else "")
    lead = (
        f"[Held back, not read yet: {what}. This step had already brought back as much as "
        "fits in the context window beside the rest of the conversation."
    )
    if key is None:
        return f"{lead} Ask for it again in a later step, and for fewer results in one step.{near}]"
    return (
        f"{lead} It is kept whole: read it in a later step, a page at a time, with "
        f'fetch_tool_result(key="{key}"). Take a few such results in a step, and write down '
        f"what you need from each before you go on: older results are cleared to make room.{near}]"
    )


class Fitting(HookProvider):
    """Holds back the results of a step that would not fit.

    ``compactor`` returns the session agent's compactor once the agent is
    built. The figures are the session model's; a subagent runs under the same
    window, and is held to the same.
    """

    def __init__(self, kept: dropped.Dropped, compactor: Callable[[], Any]) -> None:
        self._kept = kept
        self._compactor = compactor
        self._steps: dict[str, Step] = {}

    @property
    def priority(self) -> int:
        # After the hooks that may change a result (a person's own, a redaction):
        # what is measured and kept is what the model would have been sent.
        return int(HookPriority.OBSERVABILITY_DEFAULT)

    def _figures(self) -> ContextCompactor | None:
        found = self._compactor()
        return found if isinstance(found, ContextCompactor) else None

    def _step(self, event: Any) -> Step:
        run = getattr(event, "run", None)
        thread = str(getattr(run, "thread_id", "") or "")
        # Kept in the order of their last use. Every subagent is a run of its own,
        # and one that ended is not heard of again: past the limit, the run that
        # was quiet the longest is forgotten, which is one that ended long ago.
        step = self._steps.pop(thread, None) or Step()
        self._steps[thread] = step
        if len(self._steps) > MAX_RUNS:
            del self._steps[next(iter(self._steps))]
        return step

    async def on_before_model_call(self, event: Any) -> None:
        """A step begins: note how large the request is, by the compactor's own estimate."""
        figures = self._figures()
        step = self._step(event)
        step.room, step.through, step.held = None, 0, 0
        if figures is None:
            return
        tools = figures.tool_tokens(getattr(event, "tools", None))
        messages = list(event.messages)
        step.sent = figures.tokens(messages) + tools
        step.said = dropped.asked(messages, dropped.turn_start(messages))

    async def on_after_model_call(self, event: Any) -> None:
        """The model has answered: what its tool calls may bring back is what is left."""
        figures = self._figures()
        if figures is None:
            return
        step = self._step(event)
        response = event.response
        reply = getattr(response, "message", None)
        context = step.sent + (figures.tokens([reply]) if reply is not None else 0)
        usage = getattr(response, "usage", None)
        if usage:
            counted = _tokens(usage)
            # The provider's count is exact; the estimate runs low on code.
            context = max(context, counted.input + counted.output)
        threshold = figures.threshold
        left = threshold - context - int(threshold * MARGIN_SHARE)
        kept_whole = int(figures.tool_output_keep_tokens * KEPT_SHARE)
        step.room = max(left // 2, kept_whole)

    async def on_after_tool_call(self, event: Any) -> None:
        """A result came back: let it through while the step has room, else hold it back."""
        figures = self._figures()
        result = event.result
        if figures is None or not isinstance(result, str) or not result:
            return
        step = self._step(event)
        if step.room is None:
            return
        name, call_id = str(event.tool_name), str(event.tool_call_id or "")
        size = figures.tokens([Message(role=Role.TOOL, content=result, tool_call_id=call_id)])
        small = len(result) < dropped.MIN_CHARS
        if size <= step.room or not call_id or step.through == 0 or small:
            # The first result of a step goes through whatever its size: a step that
            # brought back nothing would be asked for again as it was. So does a short
            # one: the note in its place would be as long as the result.
            step.room = max(0, step.room - size)
            step.through += 1
            return
        step.held += 1
        about = dropped._about(event.arguments)
        near = dropped.near(result, step.said)
        if name in READS_BACK:
            note = held_note(name, about, len(result), None, near)
            self._kept.stand(call_id, note)
        else:
            note = held_note(name, about, len(result), dropped.key_for(call_id), near)
            self._kept.stand(call_id, note, content=result)
        event.result = note


def of(session: Any) -> Fitting:
    """The hook of ``session``, made once: it outlives the agents a session builds."""
    if session._fitting is None:
        session._fitting = Fitting(
            session._dropped,
            lambda: getattr(getattr(session, "agent", None), "_conversation_manager", None),
        )
    found: Fitting = session._fitting
    return found
