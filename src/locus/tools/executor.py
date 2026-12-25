# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Tool execution strategies - 100% Pydantic."""

from __future__ import annotations

import asyncio
import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field, PrivateAttr

from locus.core import sources
from locus.core.messages import ToolCall, ToolResult
from locus.memory.ledger import RunLedger
from locus.tools.context import ToolContext, bind_tool_context
from locus.tools.integrity import ToolCallSigner
from locus.tools.output import ToolOutput


def find_matching_execution(state: Any, tool_name: str, arguments: dict[str, Any]) -> Any | None:
    """Return a prior ``ToolExecution`` on ``state`` matching this call, or None.

    Backs ``idempotent=True``: a tool that declares itself idempotent is not
    run twice for the same arguments within a run. Argument equality is a
    structural dict comparison, so a model legitimately re-calling a tool with
    different arguments — a new date, a different order id — misses the cache
    and runs, which is the behaviour you want.
    """
    for prior in reversed(state.tool_executions):
        if prior.tool_name != tool_name:
            continue
        try:
            if dict(prior.arguments) == arguments:
                return prior
        except (TypeError, ValueError):
            # Arguments that will not compare structurally cannot be shown
            # equal, so this is a miss rather than an error.
            continue
    return None


# Patterns that may leak sensitive info in error messages.
# Full-replacement patterns: the match is replaced entirely with "[REDACTED]".
_SENSITIVE_PATTERNS = [
    # Connection strings to a database, cache or message broker: the whole
    # address goes, host included. Either spelling of a scheme is covered
    # (``postgres`` and ``postgresql``, ``redis`` and ``rediss``), with or
    # without a driver or variant after a plus sign (``postgresql+psycopg2``,
    # ``mongodb+srv``).
    re.compile(
        r"(?<![A-Za-z0-9+.-])"
        r"(?:postgres(?:ql)?|mysql|mariadb|oracle|mssql|sqlserver|cockroachdb"
        r"|mongodb|rediss?|amqps?|clickhouse|snowflake)"
        r"(?:\+[A-Za-z0-9_]{1,32})?://\S+",
        re.IGNORECASE,
    ),
    re.compile(r"host=['\"]?[^\s&#'\"]+['\"]?", re.IGNORECASE),
    re.compile(r"password=['\"]?[^\s&#'\"]+['\"]?", re.IGNORECASE),
    re.compile(r"api[_-]?key=['\"]?[^\s&#'\"]+['\"]?", re.IGNORECASE),
    re.compile(r"token=['\"]?[^\s&#'\"]+['\"]?", re.IGNORECASE),
    re.compile(r"/home/\S+"),  # Home directory paths
    re.compile(r"/Users/\S+"),
    re.compile(r"C:\\Users\\\S+"),
]

# Vendor API-key prefixes. Each alternative is linear (bounded character
# classes, no nested quantifiers) to avoid catastrophic backtracking.
# Lookarounds require a non-token boundary so we don't match inside other
# identifiers (e.g. a longer random string that happens to contain "sk-").
_VENDOR_PREFIX_RE = re.compile(
    r"(?<![A-Za-z0-9_-])("
    r"sk-ant-[A-Za-z0-9_-]{10,}"  # Anthropic
    r"|sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}"  # OpenAI project, service and admin keys
    r"|sk-or-v1-[A-Za-z0-9]{32,}"  # OpenRouter
    r"|sk-[A-Za-z0-9]{32,}"  # OpenAI classic
    r"|(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}"  # Stripe
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"  # AWS access key id, long-lived and temporary
    r"|AIza[0-9A-Za-z_-]{35}"  # Google API key
    r"|gh[pousr]_[A-Za-z0-9]{20,}"  # GitHub tokens: personal, OAuth, user, server, refresh
    r"|github_pat_[A-Za-z0-9_]{20,}"  # GitHub PAT (fine-grained)
    r"|glpat-[A-Za-z0-9_-]{20,}"  # GitLab personal access token
    r"|xox[abeprs]-[A-Za-z0-9-]{10,}"  # Slack bot, user and app-level tokens
    r"|xapp-[A-Za-z0-9-]{10,}"
    r"|hf_[A-Za-z0-9]{20,}"  # Hugging Face
    r"|gsk_[A-Za-z0-9]{20,}"  # Groq
    r"|xai-[A-Za-z0-9]{20,}"  # xAI
    r"|nvapi-[A-Za-z0-9_-]{20,}"  # NVIDIA
    r"|npm_[A-Za-z0-9]{36,}"  # npm
    r"|pypi-[A-Za-z0-9_-]{20,}"  # PyPI
    r")(?![A-Za-z0-9_-])"
)

# JWTs always begin with "eyJ" (base64 for "{"). Bounded repetition keeps
# matching linear.
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}(?:\.[A-Za-z0-9_=-]{4,}){0,2}")

# HTTP Authorization: Bearer ... — redact only the token value.
_BEARER_RE = re.compile(
    r"(Authorization:\s*Bearer\s+)(\S+)",
    re.IGNORECASE,
)

# URL query-string parameters whose values are opaque tokens. Catches
# cases the vendor-prefix patterns miss (OAuth codes, pre-signed URL
# signatures, short refresh tokens). Value-only redaction preserves the
# URL and path so the diagnostic stays readable.
#
# Any scheme is covered: a sign-in redirect to an application's own scheme
# carries a code as surely as an https one. The scheme has to start a word and
# is bounded in length, which keeps the search linear on a long run of
# letters with no URL in it.
_URL_SCHEME = r"(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]{0,31})://"
_URL_WITH_QUERY_RE = re.compile(
    _URL_SCHEME  # scheme
    + r"([^\s/?#]+)"  # authority
    r"([^\s?#]*)"  # path
    r"\?([^\s#]+)"  # query (required)
    r"(#\S*)?"  # optional fragment
)
# The sign-in part of a URL of any scheme, ``user:password@``. The address
# after it is kept, so the message still says where the request was going.
_URL_USERINFO_RE = re.compile(_URL_SCHEME + r"[^\s/?#@:]*:[^\s/?#@]*@")

_SENSITIVE_QUERY_PARAMS = frozenset(
    {
        "access_token",
        "refresh_token",
        "id_token",
        "token",
        "api_key",
        "apikey",
        "client_secret",
        "password",
        "auth",
        "jwt",
        "session",
        "secret",
        "key",
        "code",
        "signature",
        "x-amz-signature",
    }
)


def _mask_token(token: str) -> str:
    """Mask a token. Long tokens keep a short prefix/suffix for debuggability."""
    if len(token) < 18:
        return "[REDACTED]"
    return f"{token[:6]}...{token[-4:]}"


def _redact_query_string(query: str) -> str:
    """Redact sensitive parameter values in a URL query string.

    Preserves parameter order, names, and non-sensitive values. Malformed
    pairs (no ``=``) are passed through unchanged.
    """
    parts: list[str] = []
    for pair in query.split("&"):
        if "=" not in pair:
            parts.append(pair)
            continue
        key, _, _ = pair.partition("=")
        if key.lower() in _SENSITIVE_QUERY_PARAMS:
            parts.append(f"{key}=[REDACTED]")
        else:
            parts.append(pair)
    return "&".join(parts)


def _redact_url_query_params(text: str) -> str:
    """Scan for URLs with query strings and redact known-sensitive params."""

    def _sub(m: re.Match[str]) -> str:
        scheme, authority, path = m.group(1), m.group(2), m.group(3)
        query = _redact_query_string(m.group(4))
        fragment = m.group(5) or ""
        return f"{scheme}://{authority}{path}?{query}{fragment}"

    return _URL_WITH_QUERY_RE.sub(_sub, text)


def redact_sensitive_text(text: str) -> str:
    """Apply all known secret-redaction patterns to ``text``.

    Safe to call on any string — non-matching text passes through unchanged.
    Unlike :func:`_sanitize_error` this does not truncate to the first line,
    so it can be used on multi-line log output or tool results.
    """
    if not text:
        return text
    # URL-aware redaction runs first so the bare-assignment patterns
    # (``token=X``, ``password=Y``, …) don't eat past ``&`` / ``#``.
    text = _redact_url_query_params(text)
    for pattern in _SENSITIVE_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    text = _URL_USERINFO_RE.sub(lambda m: f"{m.group(1)}://[REDACTED]@", text)
    text = _VENDOR_PREFIX_RE.sub(lambda m: _mask_token(m.group(1)), text)
    text = _JWT_RE.sub(lambda m: _mask_token(m.group(0)), text)
    text = _BEARER_RE.sub(lambda m: f"{m.group(1)}{_mask_token(m.group(2))}", text)
    return text


def _sanitize_error(error: str) -> str:
    """Remove sensitive information from error messages (first line only)."""
    first_line = error.split("\n", maxsplit=1)[0]
    return redact_sensitive_text(first_line)


def tool_result_from_output(tool_call: ToolCall, output: Any, duration_ms: float) -> ToolResult:
    """Build the :class:`ToolResult` for a value a tool returned.

    A :class:`~locus.tools.output.ToolOutput` keeps its structured content and
    content blocks; one flagged ``is_error`` becomes the call's error, so the
    model is told the call failed (``Message.tool`` renders ``Error: …``) and
    ``ToolCompleteEvent.error`` is set — a tool that *returns* a failure is
    reported exactly like one that raises.
    """
    if isinstance(output, ToolOutput):
        text = output.text
        if output.is_error:
            return ToolResult(
                tool_call_id=tool_call.id,
                name=tool_call.name,
                content="",
                error=text or "The tool reported an error without a message.",
                duration_ms=duration_ms,
                structured_content=output.structured_content,
                content_blocks=output.content_blocks,
            )
        return ToolResult(
            tool_call_id=tool_call.id,
            name=tool_call.name,
            content=text,
            duration_ms=duration_ms,
            structured_content=output.structured_content,
            content_blocks=output.content_blocks,
        )
    return ToolResult(
        tool_call_id=tool_call.id,
        name=tool_call.name,
        content=output,
        duration_ms=duration_ms,
    )


def _malformed_arguments_result(tool_call: ToolCall) -> ToolResult:
    """Tell the model its arguments were not JSON, so it sends them again."""
    raw = (tool_call.malformed_arguments or "")[:300]
    return ToolResult(
        tool_call_id=tool_call.id,
        name=tool_call.name,
        content="",
        error=(
            f"The arguments for {tool_call.name} were not valid JSON: {raw!r}. "
            "The tool did not run. Call it again with the same arguments as a valid JSON object."
        ),
    )


def _bound_context(
    tool_call: ToolCall, ctx_factory: ToolContextFactory | None
) -> tuple[ToolContext | None, ToolContext]:
    """The ``ctx`` to inject (None without a factory) and the one to bind."""
    if ctx_factory:
        ctx = ctx_factory.create(tool_call, tool_call.name)
        return ctx, ctx
    return None, ToolContext(
        tool_call_id=tool_call.id, tool_name=tool_call.name, run_id="", iteration=0
    )


async def _integrity_refusal(
    tool_call: ToolCall, ctx_factory: ToolContextFactory | None
) -> ToolResult | None:
    """The refusal for a call that fails the run's integrity check, else ``None``.

    Only when the factory carries the run's :class:`ToolCallSigner`
    (``tool_call_integrity`` on the agent). A call the signer never signed is
    not refused — see :mod:`locus.tools.integrity`.
    """
    signer = ctx_factory.integrity if ctx_factory is not None else None
    if signer is None:
        return None
    return await signer.enforce(tool_call)


def _ledger_call(tool_call: ToolCall, ctx_factory: ToolContextFactory | None) -> ToolCall:
    """``tool_call`` as the tool-effect ledger files it: with the arguments the run records.

    A hook's ``secret_arguments`` reach the tool on the invocation and are
    kept nowhere. The ledger is storage, so it files the call without them,
    and a replay whose hook mints a new secret still finds the record.
    """
    recorded = ctx_factory.recorded_arguments.get(tool_call.id) if ctx_factory is not None else None
    return tool_call if recorded is None else tool_call.model_copy(update={"arguments": recorded})


async def _ledger_replay(
    tool_call: ToolCall, ctx_factory: ToolContextFactory | None, registry: ToolRegistry
) -> ToolResult | None:
    """The result the run's tool-effect ledger recorded for this call, else ``None``.

    Only when the factory carries the run's :class:`~locus.memory.ledger.RunLedger`
    and the run is replaying (it continues a turn). The recorded result is
    returned in the tool's place: the body does not run. The tool's
    ``idempotent`` flag goes along so the ledger can apply
    ``rerun_idempotent_on_replay``.
    """
    ledger = ctx_factory.ledger if ctx_factory is not None else None
    if ledger is None:
        return None
    tool = registry.get(tool_call.name)
    return await ledger.replay(
        _ledger_call(tool_call, ctx_factory),
        step=ctx_factory.iteration if ctx_factory is not None else 0,
        idempotent=bool(getattr(tool, "idempotent", False)),
    )


async def _ledger_record(
    tool_call: ToolCall, result: ToolResult, ctx_factory: ToolContextFactory | None
) -> ToolResult:
    """Record ``result`` in the run's tool-effect ledger, when it has one; return ``result``.

    Written the moment the call returns, before the result is folded into
    state or seen by a hook, so a process that dies right after the call
    leaves its record behind.
    """
    ledger = ctx_factory.ledger if ctx_factory is not None else None
    if ledger is not None:
        await ledger.record(
            _ledger_call(tool_call, ctx_factory),
            result,
            step=ctx_factory.iteration if ctx_factory else 0,
        )
    return result


if TYPE_CHECKING:
    from locus.tools.registry import ToolRegistry


# Sentinel posted by ``ConcurrentExecutor.execute_streaming`` workers in
# their ``finally`` clause so the consumer can count completions
# (including cancellations) without ambiguity. Object identity, not
# value equality, is what the consumer checks against.
_STOP: object = object()


def _on_running_loop(tasks: list[asyncio.Task[None]]) -> bool:
    """Whether the caller runs on the event loop that owns ``tasks``."""
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        return False
    return all(task.get_loop() is running for task in tasks)


class ToolContextFactory(BaseModel):
    """Factory for creating ToolContext instances."""

    model_config = {"arbitrary_types_allowed": True}

    run_id: str
    agent_id: str | None = None
    iteration: int = 0
    state: Any = None
    invocation_metadata: dict[str, Any] = Field(default_factory=dict)
    ephemeral_metadata: dict[str, Any] = Field(default_factory=dict, exclude=True, repr=False)
    #: The run's tool-call signer (``AgentConfig.tool_call_integrity``). When
    #: set, every call is verified against it before it runs.
    integrity: ToolCallSigner | None = Field(default=None, exclude=True, repr=False)
    #: The run's tool-effect ledger (:mod:`locus.memory.ledger`). When set,
    #: every executed call is recorded as it returns, and a replaying run is
    #: served the record instead of running the call again.
    ledger: RunLedger | None = Field(default=None, exclude=True, repr=False)
    #: By call id, the arguments the run records for a call that is invoked
    #: with more: a hook's ``secret_arguments``. The ledger files the call
    #: under these, so what must not be kept is not written to it.
    recorded_arguments: dict[str, dict[str, Any]] = Field(
        default_factory=dict, exclude=True, repr=False
    )
    #: Results of calls that had finished when the consumer stopped reading
    #: the batch (an interrupt) and so were never yielded, as
    #: ``(input_index, result)``. A concurrent executor leaves them here
    #: rather than dropping them: those calls ran, and a caller that treated
    #: them as cancelled would run them a second time.
    undelivered: list[tuple[int, ToolResult]] = Field(
        default_factory=list, exclude=True, repr=False
    )

    def create(self, tool_call: ToolCall, tool_name: str) -> ToolContext:
        """Create a context for a tool call."""
        return ToolContext(
            tool_call_id=tool_call.id,
            tool_name=tool_name,
            agent_id=self.agent_id,
            run_id=self.run_id,
            iteration=self.iteration,
            state=self.state,
            invocation_metadata=self.invocation_metadata,
            ephemeral_metadata=self.ephemeral_metadata,
        )


class ToolExecutor(BaseModel, ABC):
    """
    Base class for tool execution strategies.

    Subclasses implement different execution patterns
    (sequential, concurrent, rate-limited, etc.)
    """

    model_config = {"arbitrary_types_allowed": True}

    @abstractmethod
    async def execute(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> list[ToolResult]:
        """
        Execute a batch of tool calls.

        Args:
            tool_calls: Tool calls to execute
            registry: Tool registry to look up tools
            ctx_factory: Optional factory for creating tool contexts

        Returns:
            List of tool results
        """
        ...

    async def execute_streaming(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> AsyncIterator[tuple[int, ToolResult]]:
        """Yield ``(input_index, result)`` as each tool call completes.

        The default implementation falls back to :meth:`execute` and yields
        in input order — fine for executors with no useful streaming
        semantics (sequential, single-shot rate-limited). Concurrent
        executors override this to stream results in completion order.

        Breaking out of the consumer ``async for`` (or raising inside its
        body) must cancel any tasks the executor has in flight. Concrete
        implementations are responsible for that guarantee — the runtime
        loop relies on it for interrupt-driven sibling cancellation.

        Args:
            tool_calls: Tool calls to execute. ``input_index`` is the
                position in this list.
            registry: Tool registry to look up tools.
            ctx_factory: Optional factory for creating tool contexts.

        Yields:
            Tuples of ``(input_index, ToolResult)``, in completion order
            for concurrent executors, input order for sequential ones.
        """
        results = await self.execute(tool_calls, registry, ctx_factory)
        for i, r in enumerate(results):
            yield i, r


class SequentialExecutor(ToolExecutor):
    """Execute tools one at a time."""

    async def execute(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> list[ToolResult]:
        """Execute tools sequentially."""
        results: list[ToolResult] = []

        for tc in tool_calls:
            result = await self._execute_one(tc, registry, ctx_factory)
            results.append(result)

        return results

    async def execute_streaming(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> AsyncIterator[tuple[int, ToolResult]]:
        """Yield ``(input_index, result)`` per call as it finishes.

        Sequential execution means input order == completion order; this
        impl exists so the runtime loop can treat both executors through
        the same streaming interface. Breaking from the consumer simply
        stops further calls — there are no siblings to cancel.
        """
        for i, tc in enumerate(tool_calls):
            result = await self._execute_one(tc, registry, ctx_factory)
            yield i, result

    async def _execute_one(
        self,
        tool_call: ToolCall,
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None,
    ) -> ToolResult:
        """Execute a single tool call."""
        start = sources.monotonic()
        if tool_call.malformed_arguments is not None:
            return _malformed_arguments_result(tool_call)
        refusal = await _integrity_refusal(tool_call, ctx_factory)
        if refusal is not None:
            return refusal
        replayed = await _ledger_replay(tool_call, ctx_factory, registry)
        if replayed is not None:
            return replayed

        try:
            tool = registry.get(tool_call.name)
            if tool is None:
                return ToolResult(
                    tool_call_id=tool_call.id,
                    name=tool_call.name,
                    content="",
                    error=f"Unknown tool: {tool_call.name}",
                )

            # Create context if factory provided; bind it either way so code
            # the tool calls (an MCP client) can see which call it serves.
            ctx, bound = _bound_context(tool_call, ctx_factory)

            # Execute
            with bind_tool_context(bound):
                result = await tool.execute(ctx=ctx, **tool_call.arguments)

            duration = (sources.monotonic() - start) * 1000

            return await _ledger_record(
                tool_call, tool_result_from_output(tool_call, result, duration), ctx_factory
            )

        except Exception as e:  # noqa: BLE001
            duration = (sources.monotonic() - start) * 1000
            error_type = type(e).__name__
            error_msg = _sanitize_error(str(e))
            return await _ledger_record(
                tool_call,
                ToolResult(
                    tool_call_id=tool_call.id,
                    name=tool_call.name,
                    content="",
                    error=f"{error_type}: {error_msg}",
                    duration_ms=duration,
                ),
                ctx_factory,
            )


class ConcurrentExecutor(ToolExecutor):
    """Execute tools concurrently with optional concurrency limit."""

    max_concurrency: int = Field(default=10, ge=1)

    async def execute(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> list[ToolResult]:
        """Execute tools concurrently."""
        semaphore = asyncio.Semaphore(self.max_concurrency)

        async def execute_with_limit(tc: ToolCall) -> ToolResult:
            async with semaphore:
                return await self._execute_one(tc, registry, ctx_factory)

        tasks = [execute_with_limit(tc) for tc in tool_calls]
        results = await asyncio.gather(*tasks)

        return list(results)

    async def execute_streaming(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> AsyncIterator[tuple[int, ToolResult]]:
        """Yield ``(input_index, result)`` in completion order.

        Fan out one ``asyncio.Task`` per tool call (bounded by
        ``max_concurrency`` via a shared semaphore). Results land on a
        queue as they finish; the consumer iterates the queue and sees
        events in completion order. If the consumer breaks early or
        raises inside the ``async for`` body, the ``finally`` cancels
        every still-in-flight task — that's how the runtime loop
        propagates an interrupt to siblings.

        We deliberately use ``create_task`` + a stop-marker pattern
        instead of ``asyncio.TaskGroup``: TaskGroup blocks ``__aexit__``
        on every task finishing, which deadlocks the streaming consumer
        when a producer is cancelled (the cancelled task never puts on
        the queue, so the consumer's ``queue.get()`` blocks forever).
        The per-task ``finally`` here unconditionally posts a
        stop-marker so the consumer always learns when each task is
        done, even on cancellation.
        """
        if not tool_calls:
            return

        semaphore = asyncio.Semaphore(self.max_concurrency)
        # Items: ``(input_index, ToolResult)`` for completed work,
        # ``(input_index, _STOP)`` to signal that a producer finished
        # (normally or via cancellation). Using a sentinel rather than
        # a typed wrapper keeps the per-iteration overhead minimal.
        queue: asyncio.Queue[tuple[int, Any]] = asyncio.Queue()

        async def run_one(input_idx: int, tc: ToolCall) -> None:
            try:
                async with semaphore:
                    result = await self._execute_one(tc, registry, ctx_factory)
                queue.put_nowait((input_idx, result))
            finally:
                # Posted on success, exception, AND cancellation —
                # the consumer relies on exactly one stop-marker per
                # task to know when the batch has drained.
                queue.put_nowait((input_idx, _STOP))

        tasks = [
            asyncio.create_task(run_one(i, tc), name=f"tool-{tc.name}-{i}")
            for i, tc in enumerate(tool_calls)
        ]

        try:
            remaining = len(tasks)
            while remaining > 0:
                input_idx, item = await queue.get()
                if item is _STOP:
                    remaining -= 1
                    continue
                yield input_idx, item
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            # Wait for the cancelled tasks only when this generator is being
            # closed on the loop they run on. A generator that is finalized
            # by the garbage collector instead (a host loop without
            # async-generator hooks abandoned the run, as a Temporal workflow
            # evicted mid-call does) cannot await: Python reports "async
            # generator ignored GeneratorExit". The tasks are cancelled
            # either way.
            if _on_running_loop(tasks):
                # ``return_exceptions=True`` swallows the CancelledError
                # bubbles so cleanup never raises into the caller.
                await asyncio.gather(*tasks, return_exceptions=True)
            # A call that had already finished when the consumer stopped is
            # not a cancelled call: it ran. Its result is handed over instead
            # of being dropped with the queue.
            if ctx_factory is not None:
                while not queue.empty():
                    input_idx, item = queue.get_nowait()
                    if item is not _STOP:
                        ctx_factory.undelivered.append((input_idx, item))

    async def _execute_one(
        self,
        tool_call: ToolCall,
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None,
    ) -> ToolResult:
        """Execute a single tool call."""
        start = sources.monotonic()
        if tool_call.malformed_arguments is not None:
            return _malformed_arguments_result(tool_call)
        refusal = await _integrity_refusal(tool_call, ctx_factory)
        if refusal is not None:
            return refusal
        replayed = await _ledger_replay(tool_call, ctx_factory, registry)
        if replayed is not None:
            return replayed

        try:
            tool = registry.get(tool_call.name)
            if tool is None:
                return ToolResult(
                    tool_call_id=tool_call.id,
                    name=tool_call.name,
                    content="",
                    error=f"Unknown tool: {tool_call.name}",
                )

            ctx, bound = _bound_context(tool_call, ctx_factory)

            with bind_tool_context(bound):
                result = await tool.execute(ctx=ctx, **tool_call.arguments)

            duration = (sources.monotonic() - start) * 1000

            return await _ledger_record(
                tool_call, tool_result_from_output(tool_call, result, duration), ctx_factory
            )

        except Exception as e:  # noqa: BLE001
            duration = (sources.monotonic() - start) * 1000
            error_type = type(e).__name__
            error_msg = _sanitize_error(str(e))
            return await _ledger_record(
                tool_call,
                ToolResult(
                    tool_call_id=tool_call.id,
                    name=tool_call.name,
                    content="",
                    error=f"{error_type}: {error_msg}",
                    duration_ms=duration,
                ),
                ctx_factory,
            )


class CircuitBreakerExecutor(ToolExecutor):
    """
    Executor with circuit breaker pattern.

    Stops calling a tool after consecutive failures.
    """

    delegate: ToolExecutor = Field(default_factory=ConcurrentExecutor)
    failure_threshold: int = Field(default=3, ge=1)
    _failure_counts: dict[str, int] = PrivateAttr(default_factory=dict)
    _open_circuits: set[str] = PrivateAttr(default_factory=set)
    _lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)

    model_config = {"arbitrary_types_allowed": True}

    async def execute(
        self,
        tool_calls: list[ToolCall],
        registry: ToolRegistry,
        ctx_factory: ToolContextFactory | None = None,
    ) -> list[ToolResult]:
        """Execute with circuit breaker protection."""
        results: list[ToolResult] = []

        for tc in tool_calls:
            async with self._lock:
                if tc.name in self._open_circuits:
                    results.append(
                        ToolResult(
                            tool_call_id=tc.id,
                            name=tc.name,
                            content="",
                            error=f"Circuit breaker open for tool: {tc.name}",
                        )
                    )
                    continue

            # Execute via delegate (outside lock to avoid holding during I/O)
            [result] = await self.delegate.execute([tc], registry, ctx_factory)

            # Update failure tracking under lock
            async with self._lock:
                if result.error:
                    count = self._failure_counts.get(tc.name, 0) + 1
                    self._failure_counts[tc.name] = count
                    if count >= self.failure_threshold:
                        self._open_circuits.add(tc.name)
                else:
                    self._failure_counts[tc.name] = 0

            results.append(result)

        return results

    def reset(self, tool_name: str | None = None) -> None:
        """Reset circuit breaker state."""
        if tool_name:
            self._failure_counts.pop(tool_name, None)
            self._open_circuits.discard(tool_name)
        else:
            self._failure_counts.clear()
            self._open_circuits.clear()
