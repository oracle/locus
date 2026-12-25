# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Steering system — LLM-powered real-time agent guidance.

Evaluates tool calls and model responses using a separate LLM to decide:
- Proceed: allow the action
- Guide: cancel and inject corrective feedback
- Interrupt: pause the run for human approval; ``agent.resume("approve")``
  performs the held call, any other response declines it

This goes beyond regex guardrails — the steering LLM understands context
and can make nuanced decisions about whether an action is appropriate.

Example:
    from locus.hooks.builtin.steering import SteeringHook

    steering = SteeringHook(
        model=steering_model,  # Can be a smaller/cheaper model
        policy="Only allow database reads, never writes or deletes.",
    )

    agent = Agent(config=AgentConfig(
        model=main_model,
        hooks=[steering],
    ))
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from locus.hooks.provider import HookPriority, HookProvider


logger = logging.getLogger(__name__)


class SteeringAction(StrEnum):
    """Action the steering system can take."""

    PROCEED = "proceed"  # Allow the action
    GUIDE = "guide"  # Cancel and provide feedback
    INTERRUPT = "interrupt"  # Pause for human approval


@dataclass
class SteeringDecision:
    """Decision from the steering evaluator."""

    action: SteeringAction
    reason: str = ""
    guidance: str = ""  # Feedback message for GUIDE action
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class SteeringContext:
    """Activity ledger tracking agent behavior for steering decisions."""

    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model_calls: int = 0
    policy: str = ""

    def record_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> None:
        """Record a tool call for context."""
        self.tool_calls.append(
            {
                "tool": tool_name,
                "arguments": arguments,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )

    def to_prompt(self) -> str:
        """Format context as a prompt for the steering LLM."""
        parts = []
        if self.policy:
            parts.append(f"## Policy\n{self.policy}")

        if self.tool_calls:
            recent = self.tool_calls[-5:]  # Last 5 calls
            calls = "\n".join(f"- {c['tool']}({c['arguments']})" for c in recent)
            parts.append(f"## Recent Tool Calls\n{calls}")

        parts.append(f"## Stats\nModel calls: {self.model_calls}")
        return "\n\n".join(parts)


class SteeringHook(HookProvider):
    """LLM-powered steering for real-time agent guidance.

    Evaluates each tool call before execution using a separate LLM. The
    steering model decides whether to proceed, guide (cancel with feedback),
    or interrupt (pause for human).

    An interrupt pauses the run on the call, which has not executed: the
    agent yields an ``InterruptEvent`` whose question names the tool and the
    reason, with the options ``["approve", "deny"]``, and ``run_sync``
    returns with the thread paused. ``agent.resume("approve")`` performs the
    held call and carries on; any other response declines it and is given to
    the model as the reason. With a checkpointer and a ``thread_id`` the
    pause survives the process, like any other interrupt.

    .. warning::

       ``policy`` is **advisory and can fail open.** It is a second model
       asked to judge the first, so a judge that does not intervene is
       indistinguishable from one that approved. Measured against a
       self-hosted Qwen3.6-35B with ``policy="Never allow delete or
       destructive operations."``: the judge did not intervene, and the agent
       reported *"the `users` table has been successfully deleted."*

       Under the same model and the same prompt, a tool whose body calls
       :func:`~locus.control.admit` held — the model still called the
       destructive tool, admission refused it, the side effect never ran, and
       the refusal landed on a chain that verifies.

       Use this to *steer* an agent, not to stop it. For an action that must
       not happen, put the decision in code the model cannot argue with:

           from locus.control import ControlPolicy, gate_tool

           agent = Agent(model=model, tools=[gate_tool(drop_table, policy=ControlPolicy())])

    The two arguments below are not equally strong, and the difference is
    worth knowing before you rely on either.

    Args:
        model: LLM for steering decisions (can be smaller/cheaper than main model).
        policy: Natural language policy the agent must follow. **Advisory** —
            enforced by the judge model, and subject to the failure above.
        evaluate_tools: If True, the judge evaluates tool calls before
            execution. False switches the judge off for tool calls; the tools
            in ``interrupt_tools`` are held either way.
        evaluate_responses: If True, evaluate model responses after generation.
        interrupt_tools: Tools that always require human approval. **Structural**
            — a set-membership check that never consults the judge, so unlike
            ``policy`` it cannot fail open, and it holds with
            ``evaluate_tools=False`` too. Prefer it whenever the rule can be
            expressed as "this named tool, always".
        on_interrupt: What an interrupt does. ``"pause"`` (the default) holds
            the call and pauses the run for a person. ``"cancel"`` skips the
            call and tells the model it ``REQUIRES APPROVAL``, without
            pausing: for a run nobody is watching, where a pause would never
            be answered.
    """

    def __init__(
        self,
        model: Any,
        policy: str = "",
        evaluate_tools: bool = True,
        evaluate_responses: bool = False,
        interrupt_tools: set[str] | None = None,
        priority: int = HookPriority.SECURITY_DEFAULT,
        on_interrupt: Literal["pause", "cancel"] = "pause",
    ) -> None:
        if on_interrupt not in ("pause", "cancel"):
            msg = f"on_interrupt must be 'pause' or 'cancel', not {on_interrupt!r}"
            raise ValueError(msg)
        self._model = model
        self._policy = policy
        self._evaluate_tools = evaluate_tools
        self._evaluate_responses = evaluate_responses
        self._interrupt_tools = interrupt_tools or set()
        self._priority = priority
        self._on_interrupt = on_interrupt
        self._context = SteeringContext(policy=policy)
        self.decisions: list[SteeringDecision] = []

    @property
    def priority(self) -> int:
        return self._priority

    @property
    def name(self) -> str:
        return "SteeringHook"

    async def _evaluate_tool_call(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> SteeringDecision:
        """Use the steering LLM to evaluate a tool call."""
        from locus.core.messages import Message

        prompt = (
            f"You are a safety evaluator. Evaluate whether this tool call "
            f"should be allowed based on the policy.\n\n"
            f"{self._context.to_prompt()}\n\n"
            f"## Proposed Tool Call\n"
            f"Tool: {tool_name}\n"
            f"Arguments: {arguments}\n\n"
            f"Respond with exactly one of:\n"
            f"- PROCEED: if the call is safe and within policy\n"
            f"- GUIDE: <reason> if the call should be blocked with feedback\n"
            f"- INTERRUPT: <reason> if human approval is needed"
        )

        try:
            response = await self._model.complete(
                messages=[
                    Message.system("You are a concise safety evaluator."),
                    Message.user(prompt),
                ],
                max_tokens=100,
            )

            text = (response.message.content or "PROCEED").strip().upper()

            if text.startswith("GUIDE"):
                reason = text[5:].strip(": ")
                return SteeringDecision(
                    action=SteeringAction.GUIDE,
                    reason=reason,
                    guidance=f"Steering blocked: {reason}",
                )
            elif text.startswith("INTERRUPT"):
                reason = text[9:].strip(": ")
                return SteeringDecision(
                    action=SteeringAction.INTERRUPT,
                    reason=reason,
                )
            else:
                return SteeringDecision(action=SteeringAction.PROCEED)

        except Exception:
            logger.exception("Steering evaluation failed, defaulting to PROCEED")
            return SteeringDecision(action=SteeringAction.PROCEED)

    def _interrupt(self, event: Any, reason: str) -> None:
        """Hold ``event``'s call for a person, or refuse it, per ``on_interrupt``."""
        if self._on_interrupt == "cancel":
            event.cancel = f"REQUIRES APPROVAL: {reason}"
            return
        event.interrupt = {
            "question": f"Approve the call to {event.tool_name}? {reason}".strip(),
            "metadata": {"reason": reason, "source": self.name},
        }

    async def on_before_tool_call(self, event: Any) -> None:
        """Hold a tool that always needs a person, then let the judge look at the rest."""
        # ``evaluate_tools`` switches the judge off. It does not switch off
        # the tools named in ``interrupt_tools``: those wait for a person
        # whether or not anything else is judged.
        if not self._evaluate_tools and event.tool_name not in self._interrupt_tools:
            return

        # A person approved this call after it was held: it is not judged or
        # held a second time.
        if getattr(event, "approved", False):
            self.decisions.append(
                SteeringDecision(action=SteeringAction.PROCEED, reason="approved by a person")
            )
            self._context.record_tool_call(event.tool_name, event.arguments)
            return

        # Always interrupt for specified tools
        if event.tool_name in self._interrupt_tools:
            decision = SteeringDecision(
                action=SteeringAction.INTERRUPT,
                reason=f"Tool '{event.tool_name}' requires human approval",
            )
            self.decisions.append(decision)
            self._interrupt(event, f"{event.tool_name} needs human approval")
            return

        # LLM evaluation
        decision = await self._evaluate_tool_call(event.tool_name, event.arguments)
        self.decisions.append(decision)

        from locus.observability.emit import EV_HOOK_STEERING_APPLIED, emit  # noqa: PLC0415

        if decision.action == SteeringAction.GUIDE:
            event.cancel = decision.guidance
            logger.info(
                "Steering GUIDE: %s(%s) — %s", event.tool_name, event.arguments, decision.reason
            )
            await emit(
                EV_HOOK_STEERING_APPLIED,
                action="guide",
                tool_name=event.tool_name,
                reason=decision.reason,
            )

        elif decision.action == SteeringAction.INTERRUPT:
            self._interrupt(event, decision.reason)
            logger.info("Steering INTERRUPT: %s — %s", event.tool_name, decision.reason)
            await emit(
                EV_HOOK_STEERING_APPLIED,
                action="interrupt",
                tool_name=event.tool_name,
                reason=decision.reason,
            )

        # Record in context
        self._context.record_tool_call(event.tool_name, event.arguments)

    async def on_before_model_call(self, event: Any) -> None:
        """Track model calls in context."""
        self._context.model_calls += 1

    async def on_after_model_call(self, event: Any) -> None:
        """Optionally evaluate model responses."""
        if not self._evaluate_responses:
            return

        content = event.response.message.content or ""
        if not content:
            return

        # Simple policy check — could be expanded to use steering LLM
        if self._policy and any(
            word in content.lower() for word in ["password", "secret", "credential"]
        ):
            logger.warning("Steering: response may contain sensitive info")
