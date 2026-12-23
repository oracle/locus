# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Claude with its reasoning shown, and kept between the steps of a task.

The SDK's Anthropic adapter streams the text of a reply and reads the tool
calls from the finished message. What the model reasoned on the way is lost
twice. It is never asked for in a form a person can read, so there is nothing
to show. And the blocks that carry it are not sent back, so a model working
through a task one tool call at a time starts every step without the
reasoning of the step before.

:class:`Claude` is that adapter with these additions, each only where the
model and the endpoint take it:

- the reasoning is asked for as a summary and streamed while it is written;
- within the task in hand, a reply goes back the way it came, reasoning
  blocks included. The service ties such a block to the conversation that
  came before it. Where the engine has changed that conversation since (a
  compaction, a tool loaded on demand, new instructions), the service is told
  to drop the block and go on, not to refuse the request;
- how hard the model thinks is a setting (``effort``);
- a reply the provider's safety system stopped says so in plain words.

An endpoint that refuses one of the additions is asked again without it,
once, and is not offered it again: a gateway in front of Claude need not know
every field.
"""

from __future__ import annotations

import logging
import re
from collections import OrderedDict
from collections.abc import AsyncIterator
from contextvars import ContextVar
from typing import Any
from urllib.parse import urlparse

from locus.core.events import ModelChunkEvent
from locus.core.messages import Message, Role, ToolCall
from locus.models.native.anthropic import AnthropicModel
from pydantic import PrivateAttr

from locus_code.engine import effort as effort_mod

log = logging.getLogger("locus_code.claude")

EFFORTS = effort_mod.LEVELS

#: The request header that lets a request say what happens to a reasoning
#: block whose conversation has changed.
BINDING_BETA = "thinking-binding-controls-2026-08-01"

#: The models that decide for themselves how much to think.
_THINKS = re.compile(
    r"^claude-(?:opus-(?:4-[6-9]|[5-9])|sonnet-(?:4-[6-9]|[5-9])|haiku-[5-9]|fable-\d|mythos-\d)"
)

#: The models whose reasoning a request can turn off, for an answer of a few
#: words. The newest large models reason on every request: they are asked for
#: their lowest level and given room for it.
_QUIET = re.compile(
    r"^claude-(?:haiku-5-5|opus-5(?:$|-(?!5))|opus-4-[6-8]|sonnet-5(?:$|-(?!5))|sonnet-4-6)"
)
#: Room for the reasoning of a model that cannot go without it.
BRIEF_ROOM = 1024

#: What a request is given: everything, the summary and the effort only, or
#: nothing beyond what the SDK sends.
FULL, SHOWN, PLAIN = 0, 1, 2

#: Replies remembered for sending back. Old ones go first.
KEPT_REPLIES = 400

#: True while the request of a streamed step is being built: only there are
#: remembered replies put back.
_CARRYING: ContextVar[bool] = ContextVar("locus_code_claude_carrying", default=False)

REFUSED = (
    "The model declined this request: the provider's safety system stopped the reply{why}. "
    "Rephrase what you asked for, or choose another model with /model."
)


def family(model: str) -> str:
    """``model`` as Anthropic names it: no vendor in front, dashes for dots."""
    return model.strip().lower().rsplit("/", 1)[-1].replace(".", "-")


def thinks(model: str) -> bool:
    """Whether ``model`` takes the adaptive reasoning setting."""
    return bool(_THINKS.match(family(model)))


def effort_for(model: str, wanted: Any) -> str | None:
    """The effort to ask ``model`` for; ``None`` for a model without the setting.

    A level the model does not take runs as the highest it takes below it.
    Without a choice it is the level the model usually runs at.
    """
    return effort_mod.held("anthropic", model, wanted)


def _own_endpoint(base_url: str | None) -> bool:
    """Whether requests go to Anthropic itself, not to a gateway in front of it."""
    if not base_url:
        return True
    return (urlparse(base_url).hostname or "").lower() == "api.anthropic.com"


def _blocks(final: Any) -> list[dict[str, Any]] | None:
    """A reply's blocks as they are sent back; ``None`` when one cannot be."""
    kept: list[dict[str, Any]] = []
    for block in getattr(final, "content", None) or []:
        kind = getattr(block, "type", None)
        if kind == "thinking":
            kept.append(
                {
                    "type": "thinking",
                    "thinking": str(getattr(block, "thinking", "") or ""),
                    "signature": str(getattr(block, "signature", "") or ""),
                }
            )
        elif kind == "redacted_thinking":
            kept.append({"type": "redacted_thinking", "data": str(getattr(block, "data", ""))})
        elif kind == "text":
            kept.append({"type": "text", "text": str(getattr(block, "text", "") or "")})
        elif kind == "tool_use":
            given = getattr(block, "input", None)
            kept.append(
                {
                    "type": "tool_use",
                    "id": str(getattr(block, "id", "") or ""),
                    "name": str(getattr(block, "name", "") or ""),
                    "input": given if isinstance(given, dict) else {},
                }
            )
        else:
            # A block of the provider's own tools: its shape is not ours to rebuild.
            return None
    return kept


def _reasons(blocks: list[dict[str, Any]]) -> bool:
    return any(block["type"] in ("thinking", "redacted_thinking") for block in blocks)


def _key(ids: list[str]) -> str:
    return "|".join(ids)


def _said(blocks: Any) -> tuple[str, list[tuple[str, str, Any]]]:
    """The text and the tool calls of a turn's blocks, for comparing two forms of it."""
    if isinstance(blocks, str):
        return blocks, []
    text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
    calls = [
        (str(b.get("id", "")), str(b.get("name", "")), b.get("input"))
        for b in blocks
        if b.get("type") == "tool_use"
    ]
    return text, calls


#: What a refusal names when one of this module's additions is what it refuses.
_ABOUT_ADDITIONS = re.compile(
    r"thinking|block_binding|display|output_config|effort|anthropic-beta|\bbeta\b|signature"
    r"|extra inputs",
    re.IGNORECASE,
)


def _is_request_error(exc: BaseException) -> bool:
    """Whether the endpoint refused the request over something this module added.

    A request refused for another reason (a conversation too long for the
    model) is the caller's to hear about, as it is.
    """
    if getattr(exc, "status_code", None) != 400:
        return False
    return bool(_ABOUT_ADDITIONS.search(str(exc)))


class Claude(AnthropicModel):
    """The SDK's Anthropic model, with the model's reasoning shown and kept."""

    _reasoning: dict[str, Any] = PrivateAttr(default_factory=dict)
    #: Turned off as a whole in the settings: the SDK's own request goes out.
    _off: bool = PrivateAttr(default=False)
    _level: int = PrivateAttr(default=FULL)
    _kept: OrderedDict[str, list[dict[str, Any]]] = PrivateAttr(default_factory=OrderedDict)
    #: Reasoning blocks the service left out because the conversation before
    #: them had changed. A figure for the log and for tests.
    _dropped: int = PrivateAttr(default=0)

    @property
    def dropped(self) -> int:
        return self._dropped

    @dropped.setter
    def dropped(self, value: int) -> None:
        self._dropped = value

    def __init__(
        self,
        model: str = "claude-sonnet-5-5",
        reasoning: dict[str, Any] | bool | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(model=model, **kwargs)
        given = dict(reasoning) if isinstance(reasoning, dict) else {}
        if reasoning is False or given.get("enabled") is False:
            # Turned off as a whole: the SDK's own request, nothing added.
            given = {"show": False, "carry": False, "effort": "default"}
            self._off = True
        self._reasoning = given

    # ------------------------------------------------------------ settings --

    @property
    def shows_reasoning(self) -> bool:
        return thinks(self.config.model) and self._reasoning.get("show") is not False

    @property
    def carries_reasoning(self) -> bool:
        return (
            thinks(self.config.model)
            and self._reasoning.get("carry") is not False
            and _own_endpoint(self.base_url)
        )

    @property
    def effort(self) -> str | None:
        if self._off:
            return None
        return effort_for(self.config.model, self._reasoning.get("effort"))

    def set_effort(self, level: str) -> str | None:
        """Change how hard the model thinks from the next step on. Returns what holds now."""
        self._reasoning["effort"] = level
        return self.effort

    # --------------------------------------------------------------- brief --

    def _brief_params(self, system: str, user: str, max_tokens: int) -> dict[str, Any]:
        """The request of :meth:`brief`."""
        # Built here, not by the SDK's request builder: a question that differs
        # every time has nothing to read back from the prompt cache, and
        # would pay to write to it.
        params: dict[str, Any] = {
            "model": self.wire_model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        name = family(self.config.model)
        if self._off or not thinks(name):
            return params
        if _QUIET.match(name):
            params["thinking"] = {"type": "disabled"}
        else:
            params["max_tokens"] = max(max_tokens, BRIEF_ROOM)
        if effort_mod.levels("anthropic", name):
            params["output_config"] = {**(params.get("output_config") or {}), "effort": "low"}
        return params

    async def brief(self, system: str, user: str, max_tokens: int) -> tuple[str, dict[str, int]]:
        """A few words back as fast as the model gives them, and what the call used.

        For a check on the side of the work, not for the work: the model's
        reasoning is turned off where a request can do that, and asked for at
        the lowest level where it cannot.
        """
        response = await self.client.messages.create(**self._brief_params(system, user, max_tokens))
        said = "".join(
            block.text for block in response.content if getattr(block, "type", "") == "text"
        )
        return said, _usage(response.usage)

    # ------------------------------------------------------------- history --

    def _split_messages(self, messages: list[Message]) -> tuple[list[str], list[dict[str, Any]]]:
        system, turns = super()._split_messages(messages)
        if not _CARRYING.get() or not self._kept:
            return system, turns
        # The task in hand: what came after the person's last message. Blocks
        # of earlier tasks are left out, oldest first, which the service allows
        # and which keeps a long session from carrying every thought it had.
        start = max((i for i, m in enumerate(messages) if m.role == Role.USER), default=-1)
        live = {
            _key([call.id for call in m.tool_calls])
            for m in messages[start + 1 :]
            if m.role == Role.ASSISTANT and m.tool_calls
        }
        for turn in turns:
            if turn.get("role") != "assistant" or isinstance(turn.get("content"), str):
                continue
            _, calls = _said(turn["content"])
            key = _key([call_id for call_id, _, _ in calls])
            kept = self._kept.get(key) if key in live else None
            # Sent back only as it was said: a turn the engine has rewritten
            # since goes as the engine now has it, without its reasoning.
            if kept is not None and _said(kept) == _said(turn["content"]):
                turn["content"] = [dict(block) for block in kept]
        return system, turns

    def _remember(self, final: Any) -> None:
        blocks = _blocks(final)
        if not blocks or not _reasons(blocks):
            return
        ids = [block["id"] for block in blocks if block["type"] == "tool_use"]
        if not ids:
            return  # a reply with no tool call ends the task: nothing follows it
        self._kept[_key(ids)] = blocks
        while len(self._kept) > KEPT_REPLIES:
            self._kept.popitem(last=False)

    def _note_dropped(self, final: Any) -> None:
        """Count the reasoning blocks the service left out of the request just answered."""
        extra = getattr(final, "model_extra", None) or {}
        listed = extra.get("input_transformations") or getattr(final, "input_transformations", None)
        dropped = [
            entry
            for entry in listed or []
            if isinstance(entry, dict) and entry.get("type") == "thinking_dropped"
        ]
        if dropped:
            self.dropped += len(dropped)
            reasons = sorted({str(entry.get("reason", "")) for entry in dropped})
            log.info(
                "the service left %d reasoning block(s) out of the request (%s): the "
                "conversation before them had changed",
                len(dropped),
                ", ".join(reasons),
            )

    # ------------------------------------------------------------- request --

    def _shaped(
        self, messages: list[Message], tools: list[dict[str, Any]] | None, kwargs: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """The request of a streamed step, with what this level adds to it."""
        level = PLAIN if self._off else self._level
        carrying = level == FULL and self.carries_reasoning
        token = _CARRYING.set(carrying)
        try:
            params, structured = self._request_params(messages, tools, kwargs)
        finally:
            _CARRYING.reset(token)
        if structured or level == PLAIN or not thinks(self.config.model):
            # A forced tool call and reasoning do not go together.
            return params, structured
        thinking: dict[str, Any] = {"type": "adaptive"}
        if self.shows_reasoning:
            thinking["display"] = "summarized"
        if carrying:
            thinking["block_binding"] = {"prefix_mismatch_behavior": "drop_block"}
            headers = dict(params.get("extra_headers") or {})
            betas = [b for b in str(headers.get("anthropic-beta", "")).split(",") if b]
            if BINDING_BETA not in betas:
                betas.append(BINDING_BETA)
            headers["anthropic-beta"] = ",".join(betas)
            params["extra_headers"] = headers
        params["thinking"] = thinking
        effort = self.effort
        if effort is not None:
            params["output_config"] = {**(params.get("output_config") or {}), "effort": effort}
        return params, structured

    def _step_down(self, exc: BaseException) -> bool:
        """After a refused request: offer less next time. False when nothing is left to drop."""
        if not _is_request_error(exc) or self._level >= PLAIN:
            return False
        self._level += 1
        if self._level > FULL:
            self._kept.clear()
        log.info("the endpoint refused the request (%s); asking with less", exc)
        return True

    # -------------------------------------------------------------- stream --

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunkEvent]:
        """Stream a reply: its reasoning as ``reasoning`` chunks, its text as ``content``."""
        while True:
            params, structured = self._shaped(messages, tools, dict(kwargs))
            if structured:
                # The SDK's own handling of an answer in a given shape.
                async for event in super().stream(messages, tools, **kwargs):
                    yield event
                return
            started = False
            try:
                async with self.client.messages.stream(**params) as stream:
                    thought = False
                    async for raw in stream:
                        started = True
                        kind = getattr(raw, "type", "")
                        if kind == "content_block_start":
                            block = getattr(raw, "content_block", None)
                            if getattr(block, "type", "") == "thinking" and thought:
                                # Two thoughts in one reply read as two paragraphs.
                                yield ModelChunkEvent(reasoning="\n\n")
                        elif kind == "content_block_delta":
                            delta = getattr(raw, "delta", None)
                            form = getattr(delta, "type", "")
                            words = str(getattr(delta, "text", "") or "")
                            reasoned = str(getattr(delta, "thinking", "") or "")
                            if form == "text_delta" and words:
                                yield ModelChunkEvent(content=words)
                            elif form == "thinking_delta" and reasoned:
                                thought = True
                                yield ModelChunkEvent(reasoning=reasoned)
                    final = await stream.get_final_message()
            except Exception as exc:
                # Refused before anything was said: the same step, asked for with less.
                if not started and self._step_down(exc):
                    continue
                raise
            break

        if self._level == FULL and self.carries_reasoning:
            self._remember(final)
            self._note_dropped(final)

        tool_calls: list[ToolCall] = []
        said = False
        for block in final.content or []:
            if getattr(block, "type", None) == "text" and getattr(block, "text", ""):
                said = True
            if getattr(block, "type", None) != "tool_use":
                continue
            given = getattr(block, "input", None)
            tool_calls.append(
                ToolCall(
                    id=str(getattr(block, "id", "") or ""),
                    name=str(getattr(block, "name", "") or ""),
                    arguments=given if isinstance(given, dict) else {},
                )
            )
        if final.stop_reason == "refusal" and not said and not tool_calls:
            details = getattr(final, "stop_details", None)
            category = getattr(details, "category", None) or (
                details.get("category") if isinstance(details, dict) else None
            )
            yield ModelChunkEvent(content=REFUSED.format(why=f" ({category})" if category else ""))
        if tool_calls:
            yield ModelChunkEvent(tool_calls=tool_calls)

        usage = _usage(final.usage) if final.usage is not None else None
        yield ModelChunkEvent(
            done=True,
            usage=usage,
            stop_reason=final.stop_reason,
            cost_usd=_cost(final.usage) if final.usage is not None else None,
        )


def _usage(usage: Any) -> dict[str, int]:
    """Token counts in the SDK's keys, the prompt cache's included."""
    out = {"prompt_tokens": usage.input_tokens, "completion_tokens": usage.output_tokens}
    for name in ("cache_creation_input_tokens", "cache_read_input_tokens"):
        value = getattr(usage, name, None)
        if isinstance(value, int) and not isinstance(value, bool):
            out[name] = value
    return out


def _cost(usage: Any) -> float | None:
    """The call's cost in USD when the endpoint reports one."""
    cost = getattr(usage, "cost", None)
    if isinstance(cost, bool) or not isinstance(cost, int | float):
        return None
    return float(cost)


def make(model: str, **kwargs: Any) -> Claude:
    """The factory the SDK's registry is given for ``anthropic:`` models."""
    return Claude(model=model, **kwargs)
