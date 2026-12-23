# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The model behind an endpoint of a Dedicated AI Cluster.

It is the SDK's model for OCI Generative AI, which reaches an endpoint through
the service's own chat API. The SDK decides how to ask from a model's id, and
an endpoint's id is an OCID that names no model, so three things are done
here for a session:

- The system messages are sent as one. A hosted model is asked through its
  own chat template, and many of those take a single system message at the
  start and refuse a conversation with two.
- A tool call is put together from the pieces the stream sends it in: its id
  and name first, then its arguments a few characters at a time.
- The stream is asked for the token counts, which it otherwise leaves out.

A Cohere model is asked in Cohere's request shape, by the name of the model
the endpoint serves. Each of these goes away once the SDK does it itself.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from locus.core.events import ModelChunkEvent
from locus.core.messages import Message, Role, ToolCall
from locus.models.base import ModelResponse
from locus.models.providers.oci import OCIModel
from locus.models.providers.oci.models import CohereProvider
from pydantic import BaseModel, PrivateAttr


def one_system(messages: list[Message]) -> list[Message]:
    """``messages`` with one system message, and that one first.

    The system messages that open the conversation are joined. One that comes
    later is sent as a note in a user message, as the SDK does for Claude.
    """
    opening: list[str] = []
    start = 0
    while start < len(messages) and messages[start].role == Role.SYSTEM:
        opening.append(messages[start].content or "")
        start += 1
    if len(opening) <= 1 and not any(m.role == Role.SYSTEM for m in messages[start:]):
        return messages
    joined = "\n\n".join(part for part in opening if part)
    return ([Message.system(joined)] if opening else []) + [
        Message.user(f"<system-note>\n{m.content or ''}\n</system-note>")
        if m.role == Role.SYSTEM
        else m
        for m in messages[start:]
    ]


class Calls:
    """Tool calls, put together from the pieces a stream sends them in."""

    def __init__(self) -> None:
        #: The id, the name and the arguments so far of each call.
        self._held: list[list[str]] = []

    def add(self, pieces: Any) -> None:
        for piece in pieces if isinstance(pieces, list) else ():
            if not isinstance(piece, dict):
                continue
            if piece.get("id") or piece.get("name") or not self._held:
                # A call opens with its id and its name; its arguments follow in pieces.
                self._held.append([str(piece.get("id") or ""), str(piece.get("name") or ""), ""])
            text = piece.get("arguments")
            if isinstance(text, str):
                self._held[-1][2] += text
            elif isinstance(text, dict):
                self._held[-1][2] = json.dumps(text)

    def made(self) -> list[ToolCall]:
        """The calls, whole. Arguments that are not JSON are kept as the model wrote them."""
        found: list[ToolCall] = []
        for ident, name, text in self._held:
            if not name:
                continue
            given: dict[str, Any] = {"id": ident} if ident else {}
            try:
                arguments = json.loads(text) if text.strip() else {}
            except ValueError:
                arguments = None
            if isinstance(arguments, dict):
                found.append(ToolCall(name=name, arguments=arguments, **given))
            else:
                found.append(ToolCall(name=name, malformed_arguments=text, **given))
        return found


def _text(message: Any) -> str:
    parts = message.get("content") if isinstance(message, dict) else None
    return "".join(
        str(part.get("text") or "")
        for part in (parts if isinstance(parts, list) else ())
        if isinstance(part, dict) and part.get("type") == "TEXT"
    )


def _usage(reported: Any) -> dict[str, int] | None:
    """The token counts of a stream's last event, in the SDK's names."""
    if not isinstance(reported, dict):
        return None
    found = {
        ours: int(reported[theirs])
        for ours, theirs in (
            ("prompt_tokens", "promptTokens"),
            ("completion_tokens", "completionTokens"),
        )
        if isinstance(reported.get(theirs), int)
    }
    return found or None


class EndpointModel(OCIModel):
    """The SDK's model for OCI Generative AI, asking an endpoint of a Dedicated AI Cluster."""

    #: The name of the model the endpoint serves; empty when it is not known.
    _hosted: str = PrivateAttr(default="")

    def __init__(self, built: OCIModel, hosted: str = "") -> None:
        # The SDK's own model for the endpoint, with its sign-in and its region.
        BaseModel.__init__(self, config=built.config)
        self._hosted = hosted

    def _get_provider(self) -> Any:
        if self._hosted.lower().startswith("cohere."):
            return CohereProvider()
        return super()._get_provider()

    async def complete(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        return await super().complete(one_system(messages), tools, **kwargs)

    def _stream_request(
        self, messages: list[Message], tools: list[dict[str, Any]] | None, kwargs: dict[str, Any]
    ) -> Any:
        """The chat request of a stream that reports its token counts."""
        from oci.generative_ai_inference import models

        request = self.provider.build_request(
            self.provider.convert_messages(messages, model_id=self.config.model_id),
            self.provider.convert_tools(tools),
            max_tokens=kwargs.pop("max_tokens", self.config.max_tokens),
            reasoning_effort=kwargs.pop("reasoning_effort", self.config.reasoning_effort),
            model_id=self.config.model_id,
        )
        request.is_stream = True
        if hasattr(models, "StreamOptions") and hasattr(request, "stream_options"):
            request.stream_options = models.StreamOptions(is_include_usage=True)
        return models.ChatDetails(
            compartment_id=self.client.compartment_id,
            serving_mode=self.client.get_serving_mode(self.config.model_id),
            chat_request=request,
        )

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunkEvent]:
        messages = one_system(messages)
        if isinstance(self.provider, CohereProvider):
            # Cohere's stream has events of its own, which the SDK reads.
            async for event in super().stream(messages, tools, **kwargs):
                yield event
            return
        loop = asyncio.get_running_loop()
        try:
            details = self._stream_request(messages, tools, kwargs)
            response = await loop.run_in_executor(None, lambda: self.client.chat(details))
        except Exception:
            # An endpoint that does not stream, or a request it refuses: asked
            # for the whole answer, it gives it or says what is wrong.
            whole = await self.complete(messages, tools, **kwargs)
            if whole.content:
                yield ModelChunkEvent(content=whole.content)
            if whole.tool_calls:
                yield ModelChunkEvent(tool_calls=whole.tool_calls)
            yield ModelChunkEvent(
                done=True, usage=whole.usage or None, stop_reason=whole.stop_reason
            )
            return
        events = response.data.events()

        def following() -> Any:
            return next(events, None)

        calls = Calls()
        usage: dict[str, int] | None = None
        stopped: str | None = None
        while True:
            event = await loop.run_in_executor(None, following)
            if event is None:
                break
            try:
                chunk = json.loads(getattr(event, "data", "") or "")
            except ValueError:
                continue
            if not isinstance(chunk, dict):
                continue
            message = chunk.get("message")
            text = _text(message)
            if text:
                yield ModelChunkEvent(content=text)
            calls.add(message.get("toolCalls") if isinstance(message, dict) else None)
            stopped = chunk.get("finishReason") or stopped
            usage = _usage(chunk.get("usage")) or usage
        made = calls.made()
        if made:
            yield ModelChunkEvent(tool_calls=made)
        yield ModelChunkEvent(done=True, usage=usage, stop_reason=stopped)


__all__ = ["Calls", "EndpointModel", "OCIModel", "one_system"]
