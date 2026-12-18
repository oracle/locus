# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A second opinion: the ``advisor`` tool.

The agent can put a question to another model before a decision that is hard
to undo, or when it is stuck. The model is named in the settings::

    "advisor": {"model": "anthropic:claude-fable-5-2"}

The advisor is given the conversation so far, shortened, and the question. It
has no tools and changes nothing: it answers, and the agent decides. Without
the setting there is no such tool.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from locus.tools import tool
from locus.tools.context import ToolContext, current_tool_context

from locus_code.engine import models, pictures

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.settings import Settings

#: How long the advisor gets to answer.
ADVISOR_SECONDS = 240.0
ANSWER_TOKENS = 4_000
#: The most of the conversation the advisor is given, and of one tool result in it.
DIGEST_CHARS = 120_000
RESULT_CHARS = 2_000
ARGUMENT_CHARS = 400

SYSTEM = """\
You advise another AI agent that is working on a software task in a user's project. You are \
given a digest of its conversation (the user's messages, the agent's replies, its tool calls \
and what they returned, some of it shortened) and one question from the agent.

Answer the question: what you would do and why, what the agent may have missed, what to \
check before going on. Be concrete and brief. You have no tools: when the digest does not \
show what you would need to see, say what that is instead of guessing. If the agent's \
approach is sound, say so in a line. Do not restate the digest."""

ASK = """\
<conversation>
{digest}
</conversation>

The agent asks:
{question}"""


class AdvisorError(Exception):
    """The advisor could not be reached, or did not answer."""


def advisor_model(settings: Settings) -> str | None:
    """The model the settings name as advisor, or ``None`` for no advisor."""
    configured = settings.advisor
    if configured.get("enabled") is False:
        return None
    named = configured.get("model")
    return named.strip() if isinstance(named, str) and named.strip() else None


def _role(message: Any) -> str:
    role = getattr(message, "role", "")
    return str(getattr(role, "value", role))


def _short(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit * 2 // 3
    return (
        f"{text[:head]}\n… ({len(text) - limit:,} characters left out) …\n{text[-(limit - head) :]}"
    )


def _entry(message: Any, result_chars: int = RESULT_CHARS) -> str:
    role = _role(message)
    content = pictures.removed(str(getattr(message, "content", "") or "")).strip()
    if role == "system":
        return ""
    if role == "tool":
        name = getattr(message, "name", None) or "tool"
        return f"RESULT of {name}:\n{_short(content, result_chars)}"
    if role == "user":
        return f"USER:\n{content}"
    lines = [f"AGENT:\n{content}"] if content else []
    for call in getattr(message, "tool_calls", None) or []:
        try:
            arguments = json.dumps(call.arguments, default=str)
        except (TypeError, ValueError):
            arguments = str(call.arguments)
        lines.append(f"AGENT calls {call.name}({_short(arguments, ARGUMENT_CHARS)})")
    return "\n".join(lines)


def digest(messages: list[Any], limit: int = DIGEST_CHARS, result_chars: int = RESULT_CHARS) -> str:
    """The conversation as text for the advisor: the first request, then the latest that fit."""
    entries = [e for e in (_entry(message, result_chars) for message in messages) if e]
    if not entries:
        return "(the conversation has not started)"
    # The first request is shortened to a quarter of the room, and that is
    # what it counts for: a long first message must not crowd out the latest.
    first, rest = _short(entries[0], limit // 4), entries[1:]
    kept: list[str] = []
    used = len(first)
    for entry in reversed(rest):
        if used + len(entry) > limit:
            break
        kept.append(entry)
        used += len(entry)
    left_out = len(rest) - len(kept)
    parts = [first]
    if left_out:
        parts.append(f"(… {left_out} earlier messages left out …)")
    parts.extend(reversed(kept))
    return "\n\n".join(parts)


class Advisor:
    """One advising model, built on first use."""

    def __init__(self, name: str, settings: Settings) -> None:
        self.name = name
        self._settings = settings
        self._model: Any = None

    async def ask(self, question: str, messages: list[Any]) -> tuple[str, dict[str, int]]:
        """The advisor's answer to ``question``, and what the call used."""
        from locus.core.messages import Message

        try:
            if self._model is None:
                self._model = models.build_model(self.name, self._settings)
            response = await asyncio.wait_for(
                self._model.complete(
                    [
                        Message.system(SYSTEM),
                        Message.user(ASK.format(digest=digest(messages), question=question)),
                    ],
                    max_tokens=ANSWER_TOKENS,
                ),
                ADVISOR_SECONDS,
            )
        except TimeoutError as exc:
            raise AdvisorError(f"{self.name} did not answer in {ADVISOR_SECONDS:.0f} s") from exc
        except Exception as exc:
            raise AdvisorError(f"{self.name} could not be asked: {exc}") from exc
        answer = (response.message.content or "").strip()
        if not answer:
            raise AdvisorError(f"{self.name} returned no text")
        return answer, dict(response.usage or {})


def make_tool(advisor: Advisor, on_usage: Callable[[dict[str, int] | None], None]) -> Tool:
    """The ``advisor`` tool over ``advisor``."""

    async def advisor_tool(question: str, ctx: ToolContext | None = None) -> str:
        """Ask a second model for its view. It sees this conversation and your question.

        Use it before a decision that is expensive to undo (a design, a migration, a
        deletion), when two approaches both look right, or when you have tried twice
        and are still stuck. Do not use it for what a tool can check. The advisor has
        no tools and does nothing: weigh what it says and decide yourself.

        Args:
            question: What you want its view on: the decision, the options you see,
                and what you are unsure about.
        """
        if not question.strip():
            return "Error: ask a question."
        context = ctx or current_tool_context()
        messages = list(getattr(context, "messages", None) or []) if context else []
        try:
            answer, usage = await advisor.ask(question.strip(), messages)
        except AdvisorError as exc:
            return f"Error: {exc}. Go on without the advisor."
        on_usage(usage)
        return f"The advisor ({advisor.name}) says:\n{answer}"

    return tool(name="advisor", read_only=True)(advisor_tool)
