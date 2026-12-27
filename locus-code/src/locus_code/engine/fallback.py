# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Other models to answer when the session's model does not.

``fallback`` in the settings names models to try, in order, when the model of
the session cannot be reached: its provider is overloaded or limits the rate,
returns a server error, does not start answering in time, or rejects the
sign-in. The call that failed is made again on the next model, and the work
goes on. It is the SDK's :class:`~locus.models.fallback.FallbackChain`:

- A model that failed three times in a minute is left out for half a minute,
  then tried again with one call.
- A request the provider refuses because of the request itself (a
  conversation too long for it, a picture it cannot read) is not sent to
  another model: every model would be asked the same thing.
- An answer that has begun is never continued by another model.

The models named are the person's choice, and are held to the same rules as
any model: one the administrator does not allow, or one that is not signed in
to, is left out and said so.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from locus.models.fallback import HEALTH_REASONS, FallbackChain, FallbackEvent, served_tier

from locus_code.engine import connections, models
from locus_code.engine.settings import Settings

#: How long a model may be given to start answering, in seconds.
_AFTER = (5.0, 600.0)

#: The HTTP status of a provider that does not know the model it was asked for.
NOT_FOUND = 404


@dataclass(frozen=True)
class Config:
    """The ``fallback`` settings, read."""

    #: The models to try after the session's own, in order.
    models: tuple[str, ...] = ()
    #: Seconds a model may take to start answering before the next is tried;
    #: ``None`` waits as long as the provider does.
    after: float | None = None


def read(settings: Settings, primary: str, problems: list[str]) -> Config:
    """The fallback models for a session on ``primary``, with what is wrong said in ``problems``."""
    said = settings.fallback
    if not said or said.get("enabled") is False:
        return Config()
    named = said.get("models")
    if not isinstance(named, list) or not all(isinstance(name, str) for name in named):
        problems.append('fallback: "models" is a list of models, each as provider:model')
        return Config()
    kept: list[str] = []
    for name in named:
        try:
            valid = models.validate(name)
        except models.ModelError as exc:
            problems.append(f"fallback: {exc}")
            continue
        if not models.allowed(valid, settings):
            problems.append(f"fallback: {models.not_allowed(valid, settings)}")
        elif valid != primary and valid not in kept:
            kept.append(valid)
    after = said.get("after")
    low, high = _AFTER
    if after is None:
        seconds = None
    elif isinstance(after, bool) or not isinstance(after, int | float) or not low <= after <= high:
        problems.append(f'fallback: "after" is a number of seconds from {low:g} to {high:g}')
        seconds = None
    else:
        seconds = float(after)
    return Config(tuple(kept), seconds)


class Chain(FallbackChain):
    """The SDK's chain, saying on the last piece of each answer which model wrote it.

    A session prices a call by the model that answered it. The chain knows
    which one that was; the stream of an answer does not say, so the name is
    put on the piece that ends it.
    """

    async def stream(
        self,
        messages: list[Any],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        async for chunk in super().stream(messages, tools, **kwargs):
            if getattr(chunk, "done", False):
                served = served_tier()
                if served is not None:
                    chunk = chunk.model_copy(update={"model": served.model})
            yield chunk


def chain(
    primary: str,
    model: Any,
    config: Config,
    *,
    build: Callable[[str], Any],
    on_event: Callable[[FallbackEvent], None],
    problems: list[str],
) -> tuple[Any, tuple[str, ...]]:
    """``model`` with the fallback models behind it, and the names of those that were built.

    ``build`` makes a model from its name and raises :class:`models.ModelError`
    for one that cannot be used. With none left, ``model`` is returned as it is.
    """
    built: list[Any] = []
    names: list[str] = []
    for name in config.models:
        try:
            built.append(build(name))
        except models.ModelError as exc:
            problems.append(f"fallback: {name} is left out. {exc}")
            continue
        names.append(name)
    if not built:
        return model, ()
    made = Chain(
        [model, *built],
        names=[primary, *names],
        first_chunk_timeout=config.after,
        should_fallback=_falls_back,
        on_event=on_event,
    )
    return made, tuple(names)


def _status(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    return code if isinstance(code, int) else None


def _falls_back(exc: BaseException, decision: Any) -> bool:
    """Whether a failed call is made again on the next model.

    The SDK's own policy, and one case more: a provider that answers "not
    found". It does not know the model (a name that was retired, or mistyped),
    and not every provider says so in words the SDK's reading recognizes.
    """
    return bool(
        decision.reason in HEALTH_REASONS or decision.should_fallback or _status(exc) == NOT_FOUND
    )


#: The provider's own sentence in the text of a failure, as the providers' clients
#: write one: ``... {'code': '400', 'message': 'Proxy model is not enabled ...'}``.
_MESSAGE = re.compile(r"""['"]message['"]:\s*(['"])(.+?)\1\s*[,}]""")

#: The failures whose reason says little by itself: the provider's own words go with them.
_SAYS_LITTLE = frozenset({"format_error", "unknown", ""})


def provider_said(reason: str | None, error: str | None) -> str:
    """The provider's own sentence about a failure that does not explain itself; else ``""``.

    Shown to the person, so it is cleared of any key the provider repeated, and kept short.
    """
    if (reason or "") not in _SAYS_LITTLE or not error:
        return ""
    found = _MESSAGE.search(error)
    if found is None:
        return ""
    return str(connections.scrub(found.group(2).strip()))[:160]


def reason_in_words(reason: str | None, error: str | None = None) -> str:
    """Why a model did not answer, as a person reads it."""
    if reason == "unknown" and error and f" {NOT_FOUND} " in f" {error} ":
        reason = "model_not_found"
    said = provider_said(reason, error)
    if said:
        return f'its provider refused the request ("{said}")'
    return {
        "format_error": "its provider refused the request",
        "rate_limit": "its provider limits the rate",
        "overloaded": "its provider is overloaded",
        "server_error": "its provider returned an error",
        "timeout": "it did not answer in time",
        "auth_transient": "its provider rejected the sign-in",
        "auth_permanent": "its provider rejected the sign-in",
        "billing": "its provider refused the call over billing",
        "model_not_found": "its provider does not know the model",
    }.get(reason or "", "it could not be reached")
