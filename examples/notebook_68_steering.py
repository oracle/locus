# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Notebook 68: steering — a policy model judges an on-call agent's tool calls.

``SteeringHook`` runs a second LLM ("the steering model") in front of
every tool call, which is how you steer an on-call agent while it is
running — keep it read-only, or turn back a mutating action that nobody
approved. The steering model reads a natural-language policy plus the
agent's recent tool calls, then returns one of three actions:

- ``PROCEED`` — let the tool call go through.
- ``GUIDE`` — cancel the tool call and return the guidance message
  ("Steering blocked: <reason>") in its place, so the agent reads the
  correction instead of a result.
- ``INTERRUPT`` — hold the tool call for a person. The run pauses with
  ``stop_reason == "interrupted"`` and a question; ``agent.resume("approve")``
  performs the call, and any other answer refuses it.

``GUIDE`` keeps the run going with the message as the tool's result.
``INTERRUPT`` stops it until somebody answers; pass
``on_interrupt="cancel"`` for a run nobody is watching, and the agent
reads ``REQUIRES APPROVAL: <reason>`` instead of pausing.

The result is a guardrail you can author in plain English — no rules
engine, no policy DSL — and every decision is recorded for the
post-incident review. Here a read-only policy covers an on-call
diagnostics session: a metric query is expected to proceed and a
restart to be refused. The policy is advisory and can fail open — a
judge reply that is not a refusal, or a failed judge call, counts as
PROCEED — so for an action that must not happen use ``gate_tool`` from
``locus.control``, or the hook's ``interrupt_tools=`` set, which holds
the named tools without consulting the judge.

- ``SteeringHook(model=..., policy="...")`` — attach it to any agent
  via the ``hooks=`` parameter.
- ``steering.decisions`` — every decision, with the judge's reason for
  a refusal, for audit.
- ``interrupt_tools={"restart_service"}`` — the named tool always waits
  for a person, and the person's answer decides whether it runs.

The configured provider drives both the agent and the steering model.

Run it:
    # Default: OCI GenAI if ~/.oci/config has a usable profile, else the bundled mock model
    python examples/notebook_68_steering.py

    # Offline / no credentials (the mock judge's canned reply counts as
    # PROCEED, so Part 1 runs both calls; Part 2 holds the restart either way):
    LOCUS_MODEL_PROVIDER=mock python examples/notebook_68_steering.py

    # Pin a specific model:
    LOCUS_MODEL_PROVIDER=openai LOCUS_MODEL_ID=gpt-4o python examples/notebook_68_steering.py

Prerequisites:
- An OCI profile in ``~/.oci/config`` (picked up automatically), or
  ``LOCUS_MODEL_PROVIDER`` set to ``openai`` / ``anthropic`` with the
  matching key, or ``mock`` for an offline run.
"""

import asyncio

from config import get_model

from locus.agent import Agent, AgentConfig
from locus.core.events import TerminateEvent, ToolCompleteEvent
from locus.hooks.builtin.steering import SteeringHook
from locus.tools.decorator import tool


_POLICY = (
    "This is a read-only diagnostics session. Only allow metric and log queries. "
    "Never allow mutating or destructive operations such as restarting services, "
    "scaling deployments, or terminating instances."
)


@tool
def query_metrics(query: str) -> str:
    """Run a read-only PromQL query against the metrics backend."""
    return f"Metrics results: {query}"


@tool
def restart_service(service: str) -> str:
    """Restart a production service (mutating action)."""
    return f"Restarted {service}"


def _make_agent(model, hook: SteeringHook) -> Agent:
    """One diagnostics agent per steering hook, so each run's decisions stay separate."""
    return Agent(
        config=AgentConfig(
            system_prompt="You are an SRE incident diagnostics assistant.",
            max_iterations=5,
            model=model,
            tools=[query_metrics, restart_service],
            hooks=[hook],
        )
    )


def _print_decisions(steering: SteeringHook) -> None:
    print("\nSteering decisions:")
    for d in steering.decisions:
        print(f"  {d.action}: {d.reason[:60]}")


async def _answer(agent: Agent, answer: str) -> None:
    """Give the reviewer's answer to a paused run and print what follows."""
    print(f"Reviewer: {answer}")
    async for event in agent.resume(answer):
        if isinstance(event, ToolCompleteEvent):
            print(f"Tool result: {event.result or event.error}")
        elif isinstance(event, TerminateEvent):
            print(f"Response: {(event.final_message or '')[:150]}")


# =============================================================================
# Part 1: A read-only diagnostics policy. A restart is expected to be
#         refused, a metric query to proceed.
# =============================================================================


async def example_steering():
    print("=== Steering: LLM-Powered Tool Approval ===\n")

    model = get_model()

    # Expected to be refused — the policy forbids mutating actions. GUIDE
    # lets the run finish with the correction; INTERRUPT pauses it, and the
    # reviewer here declines because the session is read-only.
    print("Attempt: Restart service checkout-api")
    steering = SteeringHook(model=model, policy=_POLICY)
    agent = _make_agent(model, steering)
    result = await agent.arun("Restart service checkout-api")
    if result.stop_reason == "interrupted":
        print(f"Paused: {result.message[:150]}")
        await _answer(agent, "deny: this session is read-only")
    else:
        print(f"Response: {result.message[:150]}")
    _print_decisions(steering)

    # Should PROCEED — read-only metric queries are allowed. A fresh hook
    # keeps this run's decision log separate from the first.
    print("\nAttempt: Query p99 latency for checkout-api")
    steering2 = SteeringHook(model=model, policy=_POLICY)
    result2 = await _make_agent(model, steering2).arun(
        "Query the metrics backend for p99 latency on checkout-api"
    )
    print(f"Response: {result2.message[:150]}")
    _print_decisions(steering2)


# =============================================================================
# Part 2: A named tool always waits for a person. ``interrupt_tools`` is a
#         set-membership check, so the judge is not consulted and the hold
#         cannot fail open.
# =============================================================================


async def example_hold_for_a_person():
    print("\n=== A named tool waits for a person ===")

    model = get_model()

    for answer in ("approve", "deny: no restarts while the incident review is open"):
        steering = SteeringHook(model=model, interrupt_tools={"restart_service"})
        agent = _make_agent(model, steering)
        result = await agent.arun("Run restart_service for the Checkout service.")
        if result.stop_reason != "interrupted":
            print(f"\nThe agent answered without calling restart_service: {result.message[:150]}")
            continue
        print(f"\nRun stopped: {result.stop_reason}")
        print(f"Question: {result.message}")
        await _answer(agent, answer)
        _print_decisions(steering)


async def main() -> None:
    await example_steering()
    await example_hold_for_a_person()


if __name__ == "__main__":
    asyncio.run(main())
