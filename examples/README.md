# locus examples — build agents with Locus

Every runnable file in this directory is a self-contained agent you can run.
They span the domains where agents act — support, payments, infrastructure,
and data. The snippets below are the smallest possible shapes; the numbered
`notebook_*.py` files build them out.

**A note on the numbers.** The series runs `01-81`, ordered by topic: start here, the multi-agent shapes, Oracle Cloud and Database 26ai, the harness, observability and serving, the control layer, real-world workflows, then benchmarks. Numbers are never reused. The gate notebooks (71-75) need no credentials at all; the [documentation](https://locusagents.ai/notebooks/) lists every notebook in this order.

## Start here

[`hello.py`](hello.py) is the API and nothing else — a model, a tool, one
call, twelve lines:

```bash
export OPENAI_API_KEY=...        # or point LOCUS_MODEL at any provider
python examples/hello.py
```

The numbered notebooks below each teach one idea against a worked scenario,
which makes them longer than the API they demonstrate. That is deliberate, and
it is the wrong first thing to read.

[`war_room.py`](war_room.py) is the pipeline the documentation opens on: three
agents, one after the other, on OCI Generative AI, over four stand-in tools:

```bash
export OCI_PROFILE=DEFAULT OCI_REGION=us-chicago-1
python examples/war_room.py
```

## How to run

Every numbered notebook runs **offline by default** — with no API key set,
`config.py` hands the agents a bundled mock model, so you can run the whole
suite credential-free:

```bash
pip install "locus-sdk[openai,anthropic]"   # or: pip install -e . from the repo root
python examples/notebook_02_basic_agent.py     # runs on the mock model, no keys needed
```

To run against a real provider, set the provider and its key:

```bash
export LOCUS_MODEL_PROVIDER=openai   ; export OPENAI_API_KEY=sk-...
# or
export LOCUS_MODEL_PROVIDER=anthropic; export ANTHROPIC_API_KEY=sk-ant-...
export LOCUS_MODEL_ID=gpt-4o         # optional — provider-specific model id
```

The `locus.control` gate notebooks (71-75) are fully offline by design and
need no provider at all.

## Quick Start

```python
from locus.agent import Agent
from locus.models import get_model

model = get_model("openai:gpt-4o")  # or "anthropic:claude-sonnet-5-5"

agent = Agent(
    model=model,
    system_prompt="You are a concise assistant. Cite the evidence behind every answer.",
)

# Synchronous
result = agent.run_sync("Summarize the trade-offs of moving checkout to a queue.")
print(result.text)  # a one-paragraph answer with the evidence that backs it
```

A model is just a string: the prefix before the colon (`openai:`,
`anthropic:`) selects the provider; the rest is the model id.
See [the models guide](https://locusagents.ai/concepts/models/) for the full
provider story, including any OpenAI-compatible endpoint via `base_url`.

## With Tools

```python
from locus.tools import tool


@tool
def lookup_order(order_id: str) -> str:
    """Return status, items, and payment state for an order."""
    return f"{order_id}: delivered 2026-07-12, 1 item ($49.00), payment settled"


@tool
def issue_refund(order_id: str, amount: float) -> str:
    """Refund an order — a consequential action worth gating in production."""
    return f"refund of ${amount:.2f} queued for {order_id}"


agent = Agent(
    model=model,
    tools=[lookup_order, issue_refund],
    system_prompt="You are a support agent. Look the order up first, then cite what you found.",
)

result = agent.run_sync("Customer says ord-4821 arrived broken — are they owed a refund?")
```

For tools where a duplicate call would hurt — issuing a refund, paging an
on-call, filing a ticket — declare `@tool(idempotent=True)`: the loop
keys every invocation on `(name, args)` and refuses to fire the same one
twice, even across retries.

## Streaming

```python
import asyncio


async def main():
    async for event in agent.run("Work out why order ord-4821 was charged twice."):
        if event.event_type == "think":
            print(event.reasoning)
        elif event.event_type == "tool_complete":
            print(f"Tool {event.tool_name}: {event.result}")


asyncio.run(main())
```

## Multi-Agent (Swarm)

```python
import asyncio

from locus.multiagent import create_swarm, create_swarm_agent

analyst = create_swarm_agent(
    name="Analyst",
    capabilities=["lookup", "correlate"],
    system_prompt="You pull order, payment, and shipping records and correlate them.",
)

reporter = create_swarm_agent(
    name="Reporter",
    capabilities=["write", "summarize"],
    system_prompt="You write clear, evidence-backed case summaries.",
)

swarm = create_swarm(agents=[analyst, reporter], model=model)


async def main():
    result = await swarm.execute(
        "Work out why order ord-4821 was charged twice and write the case summary."
    )
    print(result.summary)


asyncio.run(main())
```

## With Hooks

```python
from locus.hooks.builtin import LoggingHook, GuardrailsHook

agent = Agent(
    model=model,
    hooks=[
        LoggingHook(),
        GuardrailsHook(),
    ],  # audit trail + content guardrails (PII redaction, secret-egress blocks)
)
```
