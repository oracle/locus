# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Locus exception hierarchy.

All exceptions raised from within Locus subclass :class:`LocusError`,
so consumers can catch "any Locus-originated failure" with a single
handler::

    try:
        await agent.run(prompt, thread_id=thread_id)
    except LocusError as exc:
        logger.exception("agent run failed", extra={"kind": exc.kind})
        raise

Sub-hierarchies correspond to subsystems:

- :class:`ToolError` — tool registration, schema, or execution failure
- :class:`ModelError` — LLM provider call, authentication, throttling
- :class:`CheckpointError` — state save / load / list / delete
- :class:`RAGError` — embeddings, vector store, retrieval
- :class:`ValidationError` — bad input at a public API boundary
- :class:`ConfigError` — invalid or missing configuration
  (:class:`UnknownProviderError` for a provider name no registry knows)
- :class:`GuardrailError` — a guardrail hook blocked the prompt or a tool call

Each subclass of :class:`LocusError` exposes a ``kind`` attribute
(a short snake-case string) that can be used as a stable key in
structured logs and metrics, independent of the class name.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


class LocusError(Exception):
    """Base class for every exception raised by Locus.

    The ``kind`` class attribute is a short stable identifier suitable
    for structured logging and metrics. Subclasses override it.
    """

    kind: str = "locus_error"

    def __init__(self, message: str, *, cause: BaseException | None = None) -> None:
        super().__init__(message)
        if cause is not None:
            self.__cause__ = cause


# =============================================================================
# Tooling
# =============================================================================


class ToolError(LocusError):
    """Base for tool-related failures (registration, schema, execution)."""

    kind = "tool_error"


class ToolNotFoundError(ToolError):
    """Requested tool is not registered with the agent."""

    kind = "tool_not_found"


class ToolValidationError(ToolError):
    """Tool arguments failed schema validation."""

    kind = "tool_validation"


class ToolExecutionError(ToolError):
    """Tool raised an exception during execution."""

    kind = "tool_execution"


# =============================================================================
# Models
# =============================================================================


class ModelError(LocusError):
    """Base for LLM provider failures.

    Instances may optionally carry a :class:`~locus.models.failover.FailoverReason`
    that tells retry / credential-rotation / compaction layers *what to do*,
    independent of the exception class. See
    :func:`locus.models.failover.classify` for the classifier that produces
    the reason from an arbitrary provider SDK exception.
    """

    kind = "model_error"

    def __init__(
        self,
        message: str,
        *,
        cause: BaseException | None = None,
        reason: Any = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.reason = reason


class ModelAuthError(ModelError):
    """Authentication / authorization against the model provider failed."""

    kind = "model_auth"


class ModelThrottledError(ModelError):
    """Provider is rate-limiting or refusing capacity."""

    kind = "model_throttled"


class ModelResponseError(ModelError):
    """Provider returned an unusable response (malformed JSON, empty, refused)."""

    kind = "model_response"


# =============================================================================
# Memory / checkpointing
# =============================================================================


class CheckpointError(LocusError):
    """Base for checkpointer / storage-backend failures."""

    kind = "checkpoint_error"


class CheckpointNotFoundError(CheckpointError):
    """Requested thread / checkpoint does not exist."""

    kind = "checkpoint_not_found"


class CheckpointSerializationError(CheckpointError):
    """Saving or loading failed during (de)serialization."""

    kind = "checkpoint_serialization"


# =============================================================================
# RAG
# =============================================================================


class RAGError(LocusError):
    """Base for RAG-subsystem failures (embeddings, vector stores, retrieval)."""

    kind = "rag_error"


class EmbeddingError(RAGError):
    """Embedding-provider call failed."""

    kind = "embedding_error"


class VectorStoreError(RAGError):
    """Vector-store read/write failed."""

    kind = "vector_store_error"


# =============================================================================
# Public-API boundaries
# =============================================================================


class ValidationError(LocusError):
    """Caller passed invalid or inconsistent input at a public API boundary."""

    kind = "validation_error"


class ConfigError(LocusError):
    """Configuration is invalid or missing a required value."""

    kind = "config_error"


class UnknownProviderError(ConfigError, ValueError):
    """A registry was asked for a provider it does not have.

    Raised by :func:`locus.models.registry.get_model` for a model string
    that is not ``provider:model`` or whose provider prefix is not
    registered, and by :func:`locus.memory.registry.get_checkpointer` for an
    unregistered checkpointer name. The usual cause is an optional
    dependency that is not installed, or a typo in the prefix.

    It is also a :class:`ValueError`, which is what both registries raised
    before this class existed, so ``except ValueError`` handlers keep working.

    Attributes:
        provider: The provider name that was asked for; ``None`` when the
            string named none (no ``provider:`` prefix, or an empty one).
        available: The provider names registered at the time, in
            registration order.
    """

    kind = "unknown_provider"

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        available: Iterable[str] = (),
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.provider = provider
        self.available: list[str] = list(available)


class GuardrailError(LocusError, ValueError):
    """A guardrail hook blocked the prompt or a tool call, and the run stopped.

    Raised by :class:`~locus.hooks.builtin.guardrails.GuardrailsHook` and
    :class:`~locus.hooks.builtin.guardrails.ContentFilterHook` when a rule
    whose action is to block matches: a prompt that is too long or carries
    blocked content, a tool on the block list or off the allow list, tool
    arguments that carry blocked content. Nothing after the block runs; the
    blocked tool body is never called.

    It is also a :class:`ValueError`, which is what both hooks raised before
    this class existed, so ``except ValueError`` handlers keep working.

    Attributes:
        rule: The rule that blocked (``"blocked_tool"``, ``"tool_not_allowed"``,
            ``"max_prompt_length"``, ``"blocked_<pattern name>"``,
            ``"pii_<pattern name>"``, ``"blocked_content"``); ``None`` when the
            hook names none.
        location: Where the rule matched: ``"input"`` or ``"tool_args"``.
        tool_name: The tool whose call was blocked; ``None`` for a blocked prompt.
    """

    kind = "guardrail_blocked"

    def __init__(
        self,
        message: str,
        *,
        rule: str | None = None,
        location: str | None = None,
        tool_name: str | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.rule = rule
        self.location = location
        self.tool_name = tool_name


class GSARValidationError(LocusError):
    """A GSAR judgment did not clear the bar, and the caller asked to stop.

    Raised only when ``GSARConfig.fail_on_low_score`` is set. The default is
    off: a judgment is information, and most callers want to inspect it and
    decide. Turning it on is for a pipeline that must not ship an un-grounded
    summary at all — where returning the answer alongside a warning is the
    failure mode, because something downstream will use the answer.

    The decision and score that caused it are attached, so a handler does not
    have to re-derive why it stopped.
    """

    kind = "gsar_validation_error"

    def __init__(
        self,
        message: str,
        *,
        decision: str | None = None,
        score: float | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.decision = decision
        self.score = score


__all__ = [
    "CheckpointError",
    "CheckpointNotFoundError",
    "CheckpointSerializationError",
    "ConfigError",
    "EmbeddingError",
    "GSARValidationError",
    "GuardrailError",
    "LocusError",
    "ModelAuthError",
    "ModelError",
    "ModelResponseError",
    "ModelThrottledError",
    "RAGError",
    "ToolError",
    "ToolExecutionError",
    "ToolNotFoundError",
    "ToolValidationError",
    "UnknownProviderError",
    "ValidationError",
    "VectorStoreError",
]


# =============================================================================
# Human-in-the-loop
# =============================================================================


class ApprovalPendingError(LocusError):
    """``Agent.resume()`` was called before the held action was decided.

    Raised when ``resume(..., perform_dangling=True)`` re-invokes a gated call
    and the gate interrupts again — the approval is still pending. The
    first gate request after a hook approval replaces the hook pause in
    the checkpoint. Retrying the same pending gate leaves it untouched,
    so a later ``resume`` (once the decision is
    recorded) performs the action normally.

    Attributes:
        thread_id: The thread that is still paused (``None`` for a run that
            was started without one).
        interrupt_id: The id of the held tool call.
        question: The question the gate is still asking.
        metadata: The gate's interrupt metadata (``approval_id`` and friends),
            identical in shape to ``InterruptEvent.metadata``.
    """

    kind = "approval_pending"

    def __init__(
        self,
        message: str,
        *,
        thread_id: str | None = None,
        interrupt_id: str = "",
        question: str = "",
        metadata: dict[str, Any] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message, cause=cause)
        self.thread_id = thread_id
        self.interrupt_id = interrupt_id
        self.question = question
        self.metadata: dict[str, Any] = dict(metadata or {})
