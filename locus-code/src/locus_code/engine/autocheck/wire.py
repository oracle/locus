# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The wire: one question sent to a model, read by its probabilities or by its letter,
and counted.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from locus.decision import (
    LETTERS,
    SYSTEM_PROMPT,
    Answer,
    DecisionError,
    DecisionProvider,
    Field,
    LogprobDecider,
    answer_from_logprobs,
)
from locus.decision import Decision as Answers

from locus_code.engine import models
from locus_code.engine.autocheck.base import LETTER, LETTER_TOKENS, REASONING_ROOM
from locus_code.engine.autocheck.models import Candidate
from locus_code.engine.settings import Settings

#: The token counts a provider may report, in the SDK's names.
_COUNTED = (
    "prompt_tokens",
    "completion_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


@dataclass
class Tally:
    """What the looks spent, until the session takes it."""

    used: dict[str, int] = field(default_factory=dict)

    def add(self, usage: Mapping[str, Any] | None) -> None:
        for key in _COUNTED if usage else ():
            value = usage.get(key) if usage else None
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                self.used[key] = self.used.get(key, 0) + value

    def read(self, payload: bytes) -> None:
        """Count the ``usage`` of a chat-completions response body."""
        try:
            body = json.loads(payload)
        except ValueError:
            return
        if isinstance(body, dict) and isinstance(body.get("usage"), dict):
            self.add(body["usage"])

    def take(self) -> dict[str, int]:
        taken, self.used = self.used, {}
        return taken


class _Wire(httpx.AsyncBaseTransport):
    """What the SDK's decider sends its requests on: signed where needed, and counted.

    :class:`~locus.decision.LogprobDecider` takes a bearer key or nothing. A
    provider that signs each request (OCI) signs it here, with the same signer
    its models use; and the tokens of each answer are counted here, because a
    decision does not carry them.
    """

    def __init__(
        self,
        tally: Tally,
        auth: httpx.Auth | None = None,
        inner: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._tally = tally
        self._auth = auth
        self._inner = inner if inner is not None else httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._auth is None:
            response = await self._inner.handle_async_request(request)
        else:
            await request.aread()  # the signature covers the body
            flow = self._auth.auth_flow(request)
            response = await self._inner.handle_async_request(next(flow))
            try:
                again = flow.send(response)
            except StopIteration:
                pass
            else:
                # The signer refreshed an expired sign-in: once more, signed anew.
                await response.aread()
                await response.aclose()
                response = await self._inner.handle_async_request(again)
        await response.aread()
        self._tally.read(response.content)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


_LETTER = re.compile(r"^[^A-Za-z]*([A-Za-z])(?![A-Za-z])")


class LetterDecider:
    """Typed decisions from a model that returns no probabilities.

    Each field is asked for the letter of one listed answer, with the SDK's own
    question and system message, and the letter written has all the weight. A
    reply that names no listed answer is an error, never a guess.
    """

    provider_name = "letter"

    def __init__(self, model: str, ask: Callable[[str, str], Awaitable[str]]) -> None:
        self.model = model
        self._ask = ask

    async def _one(self, text: str, question: Field) -> Answer:
        said = await self._ask(SYSTEM_PROMPT, question.render(text))
        found = _LETTER.match(said or "")
        letter = found.group(1).upper() if found else ""
        if not letter or letter not in LETTERS[: len(question.labels)]:
            raise DecisionError(f"field {question.name!r}: the reply names no listed answer")
        return answer_from_logprobs(question, [(letter, 0.0)])

    async def decide(self, text: str, fields: Sequence[Field]) -> Answers:
        """Answer every field about ``text``, one request each, at the same time."""
        if not fields:
            raise ValueError("ask at least one field")
        started = time.perf_counter()
        answers = await asyncio.gather(*(self._one(text, question) for question in fields))
        return Answers(
            answers={answer.field: answer for answer in answers},
            model=self.model,
            provider=self.provider_name,
            latency_ms=(time.perf_counter() - started) * 1000.0,
        )


def _asker(built: Any, tokens: int, tally: Tally) -> Callable[[str, str], Awaitable[str]]:
    """How a built model is asked for a letter."""

    async def ask(system: str, user: str) -> str:
        brief = getattr(built, "brief", None)
        if callable(brief):
            said, usage = await brief(system, user, tokens)
        else:
            from locus.core.messages import Message

            response = await built.complete(
                [Message.system(system), Message.user(user)], max_tokens=tokens
            )
            said, usage = response.message.content or "", dict(response.usage or {})
        tally.add(usage)
        return str(said or "")

    return ask


def build(
    candidate: Candidate, settings: Settings, timeout: float, tally: Tally
) -> DecisionProvider:
    """The decision provider for ``candidate``, on the sign-in its provider has.

    Raises :class:`~locus_code.engine.models.ModelError` for a model that is
    not known, not allowed by the administrator or cannot be set up.
    """
    name = candidate.model
    if candidate.how == LETTER:
        built = models.build_model(name, settings, effort="low")
        tokens = REASONING_ROOM if models.effort_levels(name) else LETTER_TOKENS
        return LetterDecider(name, _asker(built, tokens, tally))
    built = models.build_model(name, settings)
    config = built.config
    served = str(getattr(built, "wire_model", "") or config.model)
    if models.kind_of(name) == "oci":
        from locus.models.providers.oci import openai_compat as oci

        auth = oci.build_oci_request_auth(
            profile=config.profile,
            auth_type=config.auth_type,
            compartment_id=config.compartment_id,
            config_file=config.config_file,
        )
        base = config.base_url or oci.build_oci_openai_base_url(
            config.region or oci.DEFAULT_OCI_GENAI_REGION
        )
        return LogprobDecider(base, served, timeout=timeout, transport=_Wire(tally, auth))
    client = getattr(built, "client", None)
    base = str(getattr(client, "base_url", "") or "")
    if not base:
        raise models.ModelError(f"{name} is not asked over an OpenAI-style endpoint")
    key = getattr(client, "api_key", None)
    return LogprobDecider(
        base,
        served,
        api_key=key if isinstance(key, str) and key else None,
        timeout=timeout,
        transport=_Wire(tally),
    )


#: How far back along what caused an error its reason is looked for.
_CAUSES = 8


def _not_signed_in(exc: BaseException | None) -> bool:
    """Whether ``exc``, or what caused it, is the provider refusing the sign-in."""
    for _ in range(_CAUSES):
        if exc is None:
            return False
        if models.sign_in_refused(str(exc)):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _out_of_time(exc: BaseException | None) -> bool:
    """Whether ``exc``, or what caused it, says that an answer did not come in time."""
    for _ in range(_CAUSES):
        if exc is None:
            return False
        if isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower():
            return True
        exc = exc.__cause__ or exc.__context__
    return False
