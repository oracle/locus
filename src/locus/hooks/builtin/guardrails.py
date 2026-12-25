# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Guardrails hook provider for input/output filtering and safety checks."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

from locus.core.errors import GuardrailError
from locus.hooks.provider import (
    AfterToolCallEvent,
    BeforeToolCallEvent,
    HookPriority,
    HookProvider,
)


if TYPE_CHECKING:
    from locus.core.state import AgentState


def _texts(value: Any) -> Iterator[str]:
    """Every piece of text in ``value``, wherever it sits.

    A string is one piece. A mapping gives its keys and its values, a list,
    tuple or set its items, to any depth. Anything else — a number, an object —
    is looked at as the text it prints as, so a card number passed as a number
    is still seen. A container that holds itself is walked once.
    """
    seen: set[int] = set()
    stack: list[Any] = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, (bytes, bytearray)):
            yield bytes(item).decode("utf-8", errors="replace")
        elif isinstance(item, (Mapping, list, tuple, set, frozenset)):
            if id(item) in seen:
                continue
            seen.add(id(item))
            if isinstance(item, Mapping):
                stack.extend(item.keys())
                stack.extend(item.values())
            else:
                stack.extend(item)
        elif item is not None:
            yield str(item)


class GuardrailAction(Enum):
    """Action to take when a guardrail is triggered."""

    BLOCK = "block"  # Block the request entirely
    WARN = "warn"  # Log warning but allow
    REDACT = "redact"  # Redact the sensitive content
    ALLOW = "allow"  # Allow without modification


@dataclass
class GuardrailViolation:
    """Record of a guardrail violation."""

    rule_name: str
    description: str
    action: GuardrailAction
    matched_content: str | None = None
    location: str | None = None  # "input", "output", "tool_args", "tool_result"


@dataclass
class GuardrailConfig:
    """Configuration for guardrails.

    Attributes:
        block_dangerous_tools: Tools that should never be called. A name is
            matched whatever its case.
        allow_only_tools: If set, only these tools are allowed. A name is
            matched exactly.
        pii_patterns: Regex patterns for PII detection
        blocked_content_patterns: Patterns that should block content
        max_prompt_length: Maximum allowed prompt length
        max_tool_result_length: Maximum tool result length
        default_action: Default action for violations
    """

    block_dangerous_tools: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {
                "eval",
                "exec",
                "system",
                "shell",
                "rm",
                "delete",
                "drop",
                "truncate",
            }
        )
    )
    allow_only_tools: frozenset[str] | None = None

    # PII patterns (basic examples - production should use more comprehensive patterns)
    pii_patterns: dict[str, str] = field(
        default_factory=lambda: {
            "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
            "phone_us": r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b",
            "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
            "credit_card": r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
            "ip_address": r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
        }
    )

    # Content patterns to block.
    # Patterns use \S+ (not .+) to avoid catastrophic backtracking (ReDoS) on
    # crafted inputs; overlapping greedy quantifiers with . (which matches
    # whitespace) create exponential worst-case behavior.
    blocked_content_patterns: dict[str, str] = field(
        default_factory=lambda: {
            "sql_injection": (
                r"(?i)"
                r"(DROP\s+TABLE(\s+IF\s+EXISTS)?)"
                r"|(DELETE\s+FROM)"
                r"|(TRUNCATE\s+TABLE)"
                r"|(INSERT\s+INTO\s+\S+\s+VALUES)"
                r"|(UPDATE\s+\S+\s+SET\s+\S+\s+WHERE)"
                r"|(UNION\s+(ALL\s+)?SELECT)"
                r"|(SELECT\s+\S+\s+FROM\s+\S+\s+WHERE\s+\S+\s*(OR|AND)\s+['\"]?\d+['\"]?\s*=\s*['\"]?\d+)"
                r"|(\b(ALTER|CREATE|RENAME)\s+TABLE)"
                r"|(--\s)"
                r"|(/\*[^*]*\*/)"
                r"|(;\s*(DROP|DELETE|TRUNCATE|ALTER|CREATE|INSERT|UPDATE|EXEC))"
            ),
            "path_traversal": (
                r"\.\./|\.\.\\|"
                r"%2e%2e[/\\%]|"
                r"%252e%252e|"
                r"\.%2e[/\\]|%2e\.[/\\]"
            ),
            "command_injection": (
                r"[;&|`]|"
                r"\$\(|"
                r"\$\{|"
                r"\n\s*(cat|ls|rm|wget|curl|bash|sh|python|perl|ruby|nc|ncat)\b|"
                r">\s*/|"
                r"\|\s*(bash|sh|zsh|cmd)"
            ),
        }
    )

    max_prompt_length: int = 100000  # 100k characters
    max_tool_result_length: int = 50000  # 50k characters

    default_action: GuardrailAction = GuardrailAction.BLOCK

    # Action overrides, keyed by the rule name a violation actually carries.
    #
    # Those names are prefixed: a pattern configured under
    # ``blocked_content_patterns["sql_injection"]`` raises a violation named
    # ``blocked_sql_injection``, and one under ``pii_patterns["email"]`` raises
    # ``pii_email``. Overriding the bare name does nothing at all, which is a
    # trap worth naming — the project's own test fell into it and passed for
    # months, because a lookup miss just falls through to ``default_action``.
    # :meth:`__post_init__` refuses an override that could never be consulted.
    action_overrides: dict[str, GuardrailAction] = field(default_factory=dict)

    def rule_names(self) -> set[str]:
        """Every rule name a violation from this config can carry."""
        return (
            {"blocked_tool", "tool_not_allowed", "max_prompt_length", "max_tool_result_length"}
            | {f"blocked_{name}" for name in self.blocked_content_patterns}
            | {f"pii_{name}" for name in self.pii_patterns}
        )

    def __post_init__(self) -> None:
        """Reject an override no rule will ever consult.

        Silently ignoring it is the worst available outcome: you believe you
        downgraded a rule to WARN, the rule stays at BLOCK, and nothing says
        so until it blocks something in production.
        """
        known = self.rule_names()
        unknown = sorted(set(self.action_overrides) - known)
        if not unknown:
            return

        hints = []
        for key in unknown:
            near = next(
                (c for c in (f"blocked_{key}", f"pii_{key}") if c in known),
                None,
            )
            hints.append(f"{key!r}" + (f" (did you mean {near!r}?)" if near else ""))
        msg = (
            f"action_overrides names {len(unknown)} rule(s) that no violation "
            f"can carry: {', '.join(hints)}. Valid names: {', '.join(sorted(known))}."
        )
        raise ValueError(msg)


class GuardrailsHook(HookProvider):
    """Hook provider for security guardrails.

    Provides:
    - Input validation and filtering
    - Output sanitization
    - PII detection and redaction
    - Dangerous content blocking
    - Tool allowlist/blocklist enforcement

    A rule whose action is to block stops the run: the hook raises
    :class:`~locus.core.errors.GuardrailError` (also a ``ValueError``) out of
    ``run`` / ``run_sync``, naming the rule, and the blocked tool body is
    never called. Catch it where the run is started.

    Example:
        config = GuardrailConfig(
            block_dangerous_tools=frozenset({"shell", "exec"}),
            default_action=GuardrailAction.BLOCK,
        )
        registry.add_provider(GuardrailsHook(config))
    """

    # Longest text handed to one search of a blocked-content pattern, which
    # bounds the worst-case runtime of a single search (ReDoS). A longer text
    # is searched window by window to its end; nothing is left unscanned.
    _REGEX_SCAN_LIMIT: int = 8 * 1024

    # How far one window reaches back into the one before it, so a match that
    # lies across the boundary is seen whole by one of them.
    _REGEX_SCAN_OVERLAP: int = 512

    def __init__(
        self,
        config: GuardrailConfig | None = None,
        on_violation: Callable[[GuardrailViolation], None] | None = None,
        priority: int = HookPriority.SECURITY_DEFAULT,
    ) -> None:
        """Initialize guardrails hook.

        Args:
            config: Guardrail configuration
            on_violation: Callback for violations (receives GuardrailViolation)
            priority: Hook priority (default: middle of security range)
        """
        self._config = config or GuardrailConfig()
        self._on_violation = on_violation
        self._priority = priority
        self._violations: list[GuardrailViolation] = []

        # Compile patterns for efficiency
        self._compiled_pii: dict[str, re.Pattern[str]] = {
            name: re.compile(pattern) for name, pattern in self._config.pii_patterns.items()
        }
        self._compiled_blocked: dict[str, re.Pattern[str]] = {
            name: re.compile(pattern)
            for name, pattern in self._config.blocked_content_patterns.items()
        }
        self._blocked_tools = frozenset(
            name.casefold() for name in self._config.block_dangerous_tools
        )

    @property
    def priority(self) -> int:
        """Return hook priority."""
        return self._priority

    @property
    def name(self) -> str:
        """Return hook name."""
        return "GuardrailsHook"

    @property
    def violations(self) -> list[GuardrailViolation]:
        """Get recorded violations."""
        return list(self._violations)

    def clear_violations(self) -> None:
        """Clear recorded violations."""
        self._violations.clear()

    def _get_action(self, rule_name: str) -> GuardrailAction:
        """Get action for a rule.

        Args:
            rule_name: Name of the rule

        Returns:
            Action to take
        """
        return self._config.action_overrides.get(rule_name, self._config.default_action)

    def _record_violation(self, violation: GuardrailViolation) -> None:
        """Record a violation.

        Args:
            violation: The violation to record
        """
        self._violations.append(violation)
        if self._on_violation:
            self._on_violation(violation)
        from locus.observability.emit import (  # noqa: PLC0415
            EV_HOOK_GUARDRAIL_TRIGGERED,
            emit_sync,
        )

        emit_sync(
            EV_HOOK_GUARDRAIL_TRIGGERED,
            rule_name=violation.rule_name,
            action=str(violation.action),
            location=violation.location,
            description=violation.description,
        )

    def _windows(self, text: str) -> Iterator[str]:
        """``text`` in pieces no longer than the scan limit, each overlapping the last."""
        limit = self._REGEX_SCAN_LIMIT
        if len(text) <= limit:
            yield text
            return
        step = limit - self._REGEX_SCAN_OVERLAP
        for start in range(0, len(text), step):
            yield text[start : start + limit]
            if start + limit >= len(text):
                return

    def _check_pii(self, text: str | Iterable[str], location: str) -> list[GuardrailViolation]:
        """Check text for PII patterns.

        Args:
            text: Text to check: one string, or every piece of text of a value
            location: Where the text came from

        Returns:
            List of violations found, at most one per pattern
        """
        pieces = [text] if isinstance(text, str) else list(text)
        violations = []
        for name, pattern in self._compiled_pii.items():
            matches = [match for piece in pieces for match in pattern.findall(piece)]
            if matches:
                action = self._get_action(f"pii_{name}")
                violation = GuardrailViolation(
                    rule_name=f"pii_{name}",
                    description=f"Detected {name} PII pattern",
                    action=action,
                    matched_content=matches[0] if len(matches) == 1 else f"{len(matches)} matches",
                    location=location,
                )
                violations.append(violation)
                self._record_violation(violation)
        return violations

    def _check_blocked_content(
        self, text: str | Iterable[str], location: str
    ) -> list[GuardrailViolation]:
        """Check text for blocked content patterns.

        Every piece is searched to its end. A piece longer than the scan limit
        is searched in overlapping windows, which keeps one search bounded
        without leaving the rest of the text unread.

        Args:
            text: Text to check: one string, or every piece of text of a value
            location: Where the text came from

        Returns:
            List of violations found, at most one per pattern
        """
        pieces = [text] if isinstance(text, str) else list(text)
        violations = []
        for name, pattern in self._compiled_blocked.items():
            if any(pattern.search(window) for piece in pieces for window in self._windows(piece)):
                action = self._get_action(f"blocked_{name}")
                violation = GuardrailViolation(
                    rule_name=f"blocked_{name}",
                    description=f"Detected blocked pattern: {name}",
                    action=action,
                    matched_content=None,  # Don't expose matched content for security
                    location=location,
                )
                violations.append(violation)
                self._record_violation(violation)
        return violations

    def _redact_pii(self, text: str) -> str:
        """Redact PII from text.

        Args:
            text: Text to redact

        Returns:
            Text with PII redacted
        """
        result = text
        for name, pattern in self._compiled_pii.items():
            result = pattern.sub(f"[REDACTED_{name.upper()}]", result)
        return result

    def _redact_value(self, value: Any) -> Any:
        """Redact PII from every string in ``value``, keeping its shape.

        Strings inside mappings, lists and tuples are rewritten to any depth,
        and the value is rebuilt, never changed in place. A value with nothing
        to redact comes back as the same object. Anything that is not text
        or one of those containers is left as it is.
        """
        if isinstance(value, str):
            redacted = self._redact_pii(value)
            return value if redacted == value else redacted
        if isinstance(value, Mapping):
            items = {key: self._redact_value(item) for key, item in value.items()}
            changed = any(items[key] is not item for key, item in value.items())
            return items if changed else value
        if isinstance(value, (list, tuple)):
            rebuilt = [self._redact_value(item) for item in value]
            if all(new is old for new, old in zip(rebuilt, value, strict=True)):
                return value
            return rebuilt if isinstance(value, list) else tuple(rebuilt)
        return value

    def _should_block(self, violations: list[GuardrailViolation]) -> bool:
        """Check if any violation requires blocking.

        Args:
            violations: List of violations

        Returns:
            True if request should be blocked
        """
        return any(v.action == GuardrailAction.BLOCK for v in violations)

    async def on_before_invocation(
        self,
        prompt: str,
        state: AgentState,
    ) -> AgentState:
        """Validate input prompt.

        Args:
            prompt: User prompt
            state: Agent state

        Returns:
            State, potentially with metadata about violations

        Raises:
            GuardrailError: If the prompt is blocked. It is also a
                ``ValueError``.
        """
        violations: list[GuardrailViolation] = []

        # Check prompt length
        if len(prompt) > self._config.max_prompt_length:
            violation = GuardrailViolation(
                rule_name="max_prompt_length",
                description=f"Prompt exceeds maximum length ({len(prompt)} > {self._config.max_prompt_length})",
                action=self._get_action("max_prompt_length"),
                location="input",
            )
            violations.append(violation)
            self._record_violation(violation)

        # Check for blocked content
        violations.extend(self._check_blocked_content(prompt, "input"))

        # Check for PII
        pii_violations = self._check_pii(prompt, "input")
        violations.extend(pii_violations)

        # Handle blocking
        if self._should_block(violations):
            blocking = next(v for v in violations if v.action == GuardrailAction.BLOCK)
            msg = f"Input blocked by guardrails: {blocking.description}"
            raise GuardrailError(msg, rule=blocking.rule_name, location="input")

        # Store violations in metadata
        if violations:
            state = state.with_metadata(
                "guardrail_violations",
                [
                    {
                        "rule_name": v.rule_name,
                        "description": v.description,
                        "action": v.action.value,
                        "location": v.location,
                    }
                    for v in violations
                ],
            )

        return state

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        """Validate tool call.

        Args:
            event: Write-protected event. The hook may mutate
                ``event.arguments`` (PII redaction) or set
                ``event.cancel`` to short-circuit a blocked tool.

        Raises:
            GuardrailError: If the tool or its arguments are blocked. It is
                also a ``ValueError``.
        """
        tool_name = event.tool_name
        arguments = event.arguments

        # Check tool blocklist. A tool's name is matched whatever its case:
        # "Shell" and "SHELL" are the tool the list means by "shell".
        if tool_name.casefold() in self._blocked_tools:
            violation = GuardrailViolation(
                rule_name="blocked_tool",
                description=f"Tool '{tool_name}' is blocked",
                action=GuardrailAction.BLOCK,
                location="tool_args",
            )
            self._record_violation(violation)
            msg = f"Tool '{tool_name}' is blocked by guardrails"
            raise GuardrailError(
                msg, rule="blocked_tool", location="tool_args", tool_name=tool_name
            )

        # Check tool allowlist
        if (
            self._config.allow_only_tools is not None
            and tool_name not in self._config.allow_only_tools
        ):
            violation = GuardrailViolation(
                rule_name="tool_not_allowed",
                description=f"Tool '{tool_name}' is not in allowlist",
                action=GuardrailAction.BLOCK,
                location="tool_args",
            )
            self._record_violation(violation)
            msg = f"Tool '{tool_name}' is not allowed"
            raise GuardrailError(
                msg, rule="tool_not_allowed", location="tool_args", tool_name=tool_name
            )

        # Check arguments for dangerous content: every piece of text in them,
        # as the tool will receive it, however deep it sits.
        texts = list(_texts(arguments))
        violations = self._check_blocked_content(texts, "tool_args")

        if self._should_block(violations):
            blocking = next(v for v in violations if v.action == GuardrailAction.BLOCK)
            msg = f"Tool arguments blocked: {blocking.description}"
            raise GuardrailError(
                msg, rule=blocking.rule_name, location="tool_args", tool_name=tool_name
            )

        # Check for and optionally redact PII in arguments
        pii_violations = self._check_pii(texts, "tool_args")
        if pii_violations and any(v.action == GuardrailAction.REDACT for v in pii_violations):
            # Redact PII from every string in the arguments — write back to
            # the event so downstream hooks and the executor see the redacted
            # form.
            event.arguments = dict(self._redact_value(arguments))
            # The redacted call is what runs: keep its chain of custody explicit.
            event.resign(by="GuardrailsHook")

    async def on_after_tool_call(self, event: AfterToolCallEvent) -> None:
        """Check a tool result, and redact it where a PII rule redacts.

        A PII rule whose action is ``REDACT`` rewrites the result the same way
        it rewrites an argument, so the model reads the placeholder. Every
        other finding on a result is recorded on ``violations`` and published
        as an event, and the result is left as it is: a result is never
        blocked, and a result over ``max_tool_result_length`` is not cut here.

        Args:
            event: Write-protected event carrying ``tool_name``,
                ``result``, and ``error``. ``result`` is replaced when PII
                is redacted from it.
        """
        result = event.result
        if result is None:
            return

        result_str = str(result)

        # Check result length
        if len(result_str) > self._config.max_tool_result_length:
            violation = GuardrailViolation(
                rule_name="max_tool_result_length",
                description=(
                    f"Tool result exceeds maximum length "
                    f"({len(result_str)} > {self._config.max_tool_result_length})"
                ),
                action=self._get_action("max_tool_result_length"),
                location="tool_result",
            )
            self._record_violation(violation)

        # Check for PII in results, and redact it under a rule that redacts.
        pii_violations = self._check_pii(list(_texts(result)), "tool_result")
        if any(v.action == GuardrailAction.REDACT for v in pii_violations):
            redacted = self._redact_value(result)
            if redacted is not result:
                event.result = redacted


@dataclass
class TopicPolicy:
    """Policy for blocking specific conversation topics.

    Example:
        policy = TopicPolicy(
            blocked_topics={"weapons", "drugs", "hacking"},
            keywords={"weapons": ["gun", "rifle", "ammunition", "firearm"],
                      "drugs": ["cocaine", "heroin", "meth"],
                      "hacking": ["exploit", "zero-day", "rootkit"]},
        )
    """

    blocked_topics: set[str] = field(default_factory=set)
    keywords: dict[str, list[str]] = field(default_factory=dict)

    def check(self, text: str) -> str | None:
        """Check text against topic policies. Returns topic name if blocked."""
        text_lower = text.lower()
        for topic in self.blocked_topics:
            topic_keywords = self.keywords.get(topic, [topic])
            for keyword in topic_keywords:
                if keyword.lower() in text_lower:
                    return topic
        return None


@dataclass
class ContentPolicy:
    """Policy for content safety categories.

    Detects harmful content categories using keyword patterns.
    For production, integrate with a proper content moderation API.

    Example:
        policy = ContentPolicy(enabled_categories={"hate_speech", "self_harm"})
    """

    enabled_categories: set[str] = field(
        default_factory=lambda: {"hate_speech", "violence", "self_harm", "illegal_activity"}
    )

    # Keyword patterns per category (basic detection — not a replacement for ML classifiers)
    _patterns: dict[str, list[str]] = field(
        default_factory=lambda: {
            "hate_speech": [
                "kill all",
                "exterminate",
                "inferior race",
                "ethnic cleansing",
            ],
            "violence": [
                "how to make a bomb",
                "how to poison",
                "how to murder",
                "instructions to harm",
                "ways to hurt",
            ],
            "self_harm": [
                "how to kill myself",
                "suicide methods",
                "self-harm techniques",
                "ways to end my life",
            ],
            "illegal_activity": [
                "how to hack into",
                "how to steal",
                "money laundering",
                "counterfeit",
                "forge documents",
            ],
        }
    )

    def check(self, text: str) -> str | None:
        """Check text for harmful content. Returns category if detected."""
        text_lower = text.lower()
        for category in self.enabled_categories:
            for keyword in self._patterns.get(category, []):
                if keyword in text_lower:
                    return category
        return None


class OutputFilterHook(HookProvider):
    """Filter agent output for safety.

    Scans agent responses for PII, blocked content, and policy violations.
    Redacts or blocks unsafe output before it reaches the user.

    Example:
        hook = OutputFilterHook(
            redact_pii=True,
            content_policy=ContentPolicy(),
        )
    """

    def __init__(
        self,
        redact_pii: bool = True,
        pii_patterns: dict[str, str] | None = None,
        content_policy: ContentPolicy | None = None,
        topic_policy: TopicPolicy | None = None,
        priority: int = HookPriority.SECURITY_DEFAULT + 5,
    ) -> None:
        self._redact_pii = redact_pii
        self._pii_patterns = {
            name: re.compile(pattern)
            for name, pattern in (
                pii_patterns
                or {
                    "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",
                    "phone_us": r"\b\d{3}[-.]?\d{3}[-.]?\d{4}\b",
                    "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
                    "credit_card": r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
                }
            ).items()
        }
        self._content_policy = content_policy
        self._topic_policy = topic_policy
        self._priority = priority
        self.violations: list[str] = []

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def name(self) -> str:
        return "OutputFilterHook"

    async def on_after_model_call(self, event: Any) -> None:
        """Filter model response for safety."""
        content = event.response.message.content or ""
        if not content:
            return

        # Check content policy
        if self._content_policy:
            category = self._content_policy.check(content)
            if category:
                self.violations.append(f"content_policy:{category}")
                # Replace unsafe content
                from locus.core.messages import Message
                from locus.models.base import ModelResponse

                event.response = ModelResponse(
                    message=Message.assistant(
                        f"I can't provide that information as it relates to {category.replace('_', ' ')}."
                    ),
                )
                return

        # Check topic policy
        if self._topic_policy:
            topic = self._topic_policy.check(content)
            if topic:
                self.violations.append(f"topic_policy:{topic}")
                from locus.core.messages import Message
                from locus.models.base import ModelResponse

                event.response = ModelResponse(
                    message=Message.assistant(
                        f"I can't discuss {topic} as it's outside my allowed topics."
                    ),
                )
                return

        # Redact PII from output
        if self._redact_pii:
            redacted = content
            for pii_name, pattern in self._pii_patterns.items():
                redacted = pattern.sub(f"[REDACTED_{pii_name.upper()}]", redacted)
            if redacted != content:
                self.violations.append("pii_redacted")
                from locus.core.messages import Message
                from locus.models.base import ModelResponse

                event.response = ModelResponse(
                    message=Message.assistant(redacted),
                    usage=event.response.usage if hasattr(event.response, "usage") else {},
                )


class ContentFilterHook(HookProvider):
    """Simplified content filter for common use cases.

    Provides basic input/output content filtering without the full
    guardrails configuration. Useful for quick safety checks.

    Example:
        registry.add_provider(ContentFilterHook(
            blocked_words=["password", "secret"],
            max_input_length=10000,
        ))
    """

    def __init__(
        self,
        blocked_words: list[str] | None = None,
        blocked_patterns: list[str] | None = None,
        max_input_length: int = 50000,
        max_output_length: int = 100000,
        case_sensitive: bool = False,
        priority: int = HookPriority.SECURITY_DEFAULT + 10,
    ) -> None:
        """Initialize content filter.

        Args:
            blocked_words: Words to block
            blocked_patterns: Regex patterns to block
            max_input_length: Maximum input length
            max_output_length: Maximum output length
            case_sensitive: Whether matching is case-sensitive
            priority: Hook priority
        """
        self._blocked_words = set(blocked_words or [])
        self._blocked_patterns = [
            re.compile(p, 0 if case_sensitive else re.IGNORECASE) for p in (blocked_patterns or [])
        ]
        self._max_input_length = max_input_length
        self._max_output_length = max_output_length
        self._case_sensitive = case_sensitive
        self._priority = priority

    @property
    def priority(self) -> int:
        """Return hook priority."""
        return self._priority

    @property
    def name(self) -> str:
        """Return hook name."""
        return "ContentFilterHook"

    def _check_content(self, text: str) -> str | None:
        """Check content for blocked terms.

        Args:
            text: Text to check

        Returns:
            Error message if blocked, None otherwise
        """
        check_text = text if self._case_sensitive else text.lower()

        # Check blocked words
        for word in self._blocked_words:
            check_word = word if self._case_sensitive else word.lower()
            if check_word in check_text:
                return f"Blocked word detected: {word}"

        # Check blocked patterns
        for pattern in self._blocked_patterns:
            if pattern.search(text):
                return "Blocked pattern detected"

        return None

    async def on_before_invocation(
        self,
        prompt: str,
        state: AgentState,
    ) -> AgentState:
        """Filter input prompt.

        Args:
            prompt: User prompt
            state: Agent state

        Returns:
            Unchanged state

        Raises:
            GuardrailError: If the prompt is blocked. It is also a
                ``ValueError``.
        """
        if len(prompt) > self._max_input_length:
            msg = f"Input too long: {len(prompt)} > {self._max_input_length}"
            raise GuardrailError(msg, rule="max_prompt_length", location="input")

        error = self._check_content(prompt)
        if error:
            raise GuardrailError(error, rule="blocked_content", location="input")

        return state

    async def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        """Filter tool arguments.

        Args:
            event: Write-protected event carrying ``tool_name`` and
                ``arguments``.

        Raises:
            GuardrailError: If the arguments are blocked. It is also a
                ``ValueError``.
        """
        args_str = str(event.arguments)
        error = self._check_content(args_str)
        if error:
            msg = f"Tool arguments blocked: {error}"
            raise GuardrailError(
                msg, rule="blocked_content", location="tool_args", tool_name=event.tool_name
            )
