# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Web search, run by a model that searches.

The engine has no crawler and no search key of its own. A search is one
request to a model whose provider runs the search server-side and cites what
it read: OpenAI has search models of its own, Anthropic runs it for the
Claude models, and OCI Generative AI runs it on its responses endpoint for a
model that has the search tool.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from locus_code.engine import models

if TYPE_CHECKING:
    from locus_code.engine.settings import Settings

#: The provider's own search tool, passed to the model as it is.
SEARCH_TOOL = {"type": "web_search"}
#: Anthropic's search tool, in the form the SDK passes through to its API.
CLAUDE_SEARCH_TOOL = {
    "native": {"anthropic": {"type": "web_search_20260318", "name": "web_search", "max_uses": 3}}
}
#: The model that searches when the settings name none, by the session's
#: provider. A Claude session searches with its own model. A session on OCI
#: Generative AI searches when the settings name a model for it.
DEFAULT_MODELS = {"openai": "openai:gpt-5-search-api"}

SEARCH_SECONDS = 90.0
ANSWER_TOKENS = 1_500
#: A Claude model thinks before it answers, and the thinking counts.
CLAUDE_ANSWER_TOKENS = 8_000
ANSWER_CHARS = 8_000
MAX_SOURCES = 10

_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https?://[^)\s]+)\)")
_TRACKING = re.compile(r"[?&]utm_[a-z]+=[^&#]*")

ASK = (
    "Search the web and answer the question below from what you find. Be brief: at most 200 "
    "words, no introduction. State versions and dates exactly, and cite every source as a "
    "markdown link.\n\nQuestion: {query}"
)


class SearchError(Exception):
    """A search that could not run, in words for the model and the person."""


@dataclass
class Found:
    """What a search came back with."""

    answer: str
    #: ``(title, address)`` of each page the answer cites, in order.
    sources: list[tuple[str, str]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)

    def as_text(self) -> str:
        lines = [self.answer.strip()[:ANSWER_CHARS] or "The search returned no text."]
        if self.sources:
            lines += ["", "Sources:"]
            lines += [f"{n}. {title} — {url}" for n, (title, url) in enumerate(self.sources, 1)]
        return "\n".join(lines)


def search_model(settings: Settings, session_model: str) -> str | None:
    """The model a session searches the web with, or ``None`` for no web search."""
    configured = settings.web_search
    if configured.get("enabled") is False:
        return None
    named = configured.get("model")
    if isinstance(named, str) and named.strip():
        return named.strip()
    provider = models.kind_of(session_model)
    if provider == "anthropic":
        return session_model
    if models.endpoint_of(session_model) is not None:
        # A session on a Dedicated AI Cluster calls no other model unless one is named.
        return None
    return DEFAULT_MODELS.get(provider)


def cited(text: str, most: int = MAX_SOURCES) -> list[tuple[str, str]]:
    """The pages a searched answer links to, once each, without tracking tags."""
    found: dict[str, str] = {}
    for title, url in _LINK.findall(text):
        clean = _TRACKING.sub("", url).rstrip("?&")
        if clean not in found:
            found[clean] = title.strip()
            if len(found) >= most:
                break
    return [(title, url) for url, title in found.items()]


class WebSearch:
    """One search model, built on first use."""

    def __init__(self, name: str, settings: Settings) -> None:
        self.name = name
        self._settings = settings
        self._model: Any = None

    def _build(self) -> Any:
        if self._model is None:
            name = models.validate(self.name)
            if not models.allowed(name, self._settings):
                raise models.ModelError(models.not_allowed(name, self._settings))
            kwargs = models.provider_kwargs(name, self._settings)
            if models.kind_of(name) == "oci":
                # The search tool exists on the responses endpoint only, and a
                # search has no conversation worth storing.
                kwargs = {**kwargs, "transport": "responses", "store": False}
            from locus.models import get_model

            self._model = get_model(models.sdk_name(name), **kwargs)
        return self._model

    async def search(self, query: str, *, max_results: int = 5) -> Found:
        try:
            model = self._build()
        except Exception as exc:
            raise SearchError(f"web search could not be set up on {self.name}: {exc}") from exc
        provider = models.kind_of(self.name)
        if provider == "openai":
            return await self._openai(model, query, max_results)
        from locus.core.messages import Message

        claude = provider == "anthropic"
        try:
            response = await asyncio.wait_for(
                model.complete(
                    [Message.user(ASK.format(query=query))],
                    tools=[CLAUDE_SEARCH_TOOL if claude else SEARCH_TOOL],
                    max_tokens=CLAUDE_ANSWER_TOKENS if claude else ANSWER_TOKENS,
                ),
                SEARCH_SECONDS,
            )
        except TimeoutError as exc:
            raise SearchError(f"the search did not answer in {SEARCH_SECONDS:.0f} s") from exc
        except Exception as exc:
            raise SearchError(f"the search failed on {self.name}: {exc}") from exc
        text = response.message.content or ""
        return Found(text, cited(text, max(1, max_results)), dict(response.usage or {}))

    async def _openai(self, model: Any, query: str, max_results: int) -> Found:
        from locus.providers.web_search import OpenAISearchPreviewProvider

        try:
            hits = await asyncio.wait_for(
                OpenAISearchPreviewProvider(model).search(query, max_results=max_results),
                SEARCH_SECONDS,
            )
        except TimeoutError as exc:
            raise SearchError(f"the search did not answer in {SEARCH_SECONDS:.0f} s") from exc
        except Exception as exc:
            raise SearchError(f"the search failed on {self.name}: {exc}") from exc
        answer = "\n".join(f"- {hit.title}: {hit.snippet}".rstrip(": ") for hit in hits)
        return Found(answer, [(hit.title, hit.url) for hit in hits])
