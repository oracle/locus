---
title: Structured output from AI agents
description: "Get typed, validated objects from a Python AI agent: a Pydantic output_schema, automatic repair when validation fails, on OpenAI, OCI and Anthropic."
---

# Structured output from AI agents

An agent's answer usually goes somewhere: a database row, an API call, the
next step of a workflow. Free text has to be parsed and can't be trusted;
a typed object can. Give the agent a Pydantic model and it returns an
instance of it, validated, with the repair loop handled for you.

{{ locus_diagram structured-output-flow }}

## A typed answer in one argument

```python
from pydantic import BaseModel, Field

from locus.agent import Agent


class Refund(BaseModel):
    order_id: str
    amount_usd: float = Field(gt=0)
    approve: bool


agent = Agent(model="openai:gpt-5.5", tools=[lookup_order], output_schema=Refund)
result = agent.run_sync("Decide the refund for ord-4821.")
refund = result.parsed_as(Refund)   # a Refund, typed for your editor and mypy
print(refund.amount_usd, refund.approve)
```

The schema can be anything Pydantic validates: nested models, lists,
optionals, discriminated unions and your own field and model validators.
The agent can still call tools first; the schema shapes only its final
answer.

## When the model gets it wrong

If the answer doesn't validate, a negative amount for example, the SDK asks
the model again with Pydantic's error message in the prompt, up to
`output_schema_retries` times (two by default). The repair call offers no
tools and carries the full JSON schema, so the model has one job: fix the
answer. Its tokens count toward the run, but it isn't added to the
conversation.

If every attempt fails, `result.parsed` is `None` and `result.parse_error`
holds the last validation error, so your code decides what to do instead of
receiving a half-valid object.

## Which providers enforce it

| Provider | How the schema is enforced |
|---|---|
| `openai:` | Native strict structured output |
| `oci:` (most models) | Native strict structured output, through OCI's OpenAI-compatible transport |
| `oci:` Cohere models and dedicated clusters | The schema in the prompt, plus the repair loop |
| `anthropic:` | The schema in the prompt; the repair call uses a forced tool whose input is your schema |

Every provider gets the schema in the system prompt and the repair loop, so
the same code works on all of them. Set `output_schema_strict=False` for an
endpoint that rejects strict mode.

## Stream it as it forms

For a UI that shows the object filling in, stream partial objects as the
model writes them; see
[streaming partial objects](../concepts/structured-output.md#streaming-partial-objects).

## Go further

- [Structured output](../concepts/structured-output.md): every option,
  provider detail and the partial-object stream
- [Multi-agent workflows](multi-agent-workflows.md): typed results passed
  between agents, such as a judge's verdict
- [Testing AI agents](testing-ai-agents.md): assert on the parsed object
  offline
