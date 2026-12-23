---
title: Control AI agent costs
description: "Cap what a Python AI agent spends: token, cost and time budgets on the model, cost on every result, and a spend limit on actions such as refunds."
---

# Control AI agent costs

An agent spends money in two places. Every model call costs tokens, and a
loop that keeps searching can run up a bill nobody planned for. And some
tools spend money themselves: a refund, a purchase, a cloud resource. The SDK
puts a limit on both, in code, so neither depends on the model behaving.

{{ locus_diagram cost-controls }}

## Budgets on the model

Give the agent a budget and the run stops when it's spent:

```python
from locus.agent import Agent

agent = Agent(
    model="openai:gpt-5.5",
    tools=[search, fetch_page],
    token_budget=50_000,        # total tokens for the run
    max_cost_usd=0.50,          # dollars for the run
    time_budget_seconds=120,    # wall-clock seconds
)
result = agent.run_sync("Research our top three competitors' pricing.")
print(result.stop_reason)        # "cost_budget" if the money ran out first
print(result.metrics.total_tokens, result.metrics.cost_usd)
```

The cost budget is checked before each model call against the worst case of
that call, and again after it, so a single expensive call can't jump far past
the limit. At 80% of any budget the agent gets one note asking it to wrap up,
which usually turns a hard stop into a finished answer; `budget_nudge_at`
moves or disables it.

A cost budget needs the model's price. The SDK knows list prices for some
models; for anything else, including every OCI model and any negotiated rate,
register what you're billed before you build the agent. Without a price,
`max_cost_usd` is refused when the agent is built, rather than silently never
firing:

```python
from decimal import Decimal

from locus.models.metadata import ModelMetadata, register_metadata

register_metadata(ModelMetadata(
    model_id="oci:openai.gpt-oss-120b",
    family="openai",
    context_length=131_072,
    max_output_tokens=131_072,
    input_price_per_mtok=Decimal("1.25"),   # your billed rate, per million tokens
    output_price_per_mtok=Decimal("10.00"),
))
```

## Cost on every result

Without any budget, every result still carries its usage:

```python
result = agent.run_sync("Resolve the duplicate charge on ord-4821.")
print(result.metrics.prompt_tokens, result.metrics.completion_tokens, result.metrics.cost_usd)
```

On a resumed `thread_id`, the totals are the whole conversation's so far.
`cost_usd` is `None` for a model with no known price, never zero, so an
unpriced model never looks free in a report. With
[OpenTelemetry](agent-observability-opentelemetry.md) on, the same numbers go
to your dashboards.

## A spend limit on actions

Model budgets don't cover what the agent's tools spend. For that, give the
[admission gate](human-in-the-loop-agents.md) a spend ledger. Each call's cost
comes from its arguments, and the policy weighs it against the running total
for a scope, such as a day:

```python
from datetime import date

from locus.control import Action, ControlPolicy, FileSpendLedger, gate_tool

refund = gate_tool(
    issue_refund,                      # a @tool that takes order_id and amount_usd
    policy=ControlPolicy(
        require_verification_score=0,
        require_human_for=frozenset(),  # the stock policy holds every production call
        require_human_over_usd=100,     # one refund over $100 waits for a person
        spend_limit_usd=500,            # the day's refunds never pass $500
    ),
    action=lambda name, args: Action(
        name=name,
        asset=args["order_id"],
        kind="payment",
        environment="production",
        cost_usd=args["amount_usd"],
    ),
    ledger=FileSpendLedger("spend.json"),
    spend_scope=lambda name, args: f"refunds:{date.today()}",
)
```

Refunds under $100 run. A single refund over $100 is held for a person to
approve. A refund that would take the day past $500 is denied, and no approval
overrides that deny. `FileSpendLedger` keeps the totals across restarts;
`InMemorySpendLedger` is for tests.

## Go further

- [Agent](../concepts/agent.md): every budget and stop reason
- [Observability](../concepts/observability.md#token-cost-already-on-every-result):
  how prices are looked up and registered
- [Writing a policy that holds](../concepts/policy-authoring.md): spend
  limits, thresholds and scopes
- [Testing AI agents](testing-ai-agents.md): cap tokens and cost per eval
  case
