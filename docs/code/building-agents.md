---
description: "Locus Code builds agents on the Locus SDK: it reads the SDK's guide and source for the installed version, writes the agent, asks before each change and runs it."
---

# Building agents on the SDK

Locus Code is built on the Locus SDK, and it knows the SDK it runs on. Ask
for an agent and it writes one on the SDK, then runs it.

## One request, one agent

In an empty project whose Python environment has `locus-sdk`:

```text
> Build a Locus agent in agent.py with an order-status lookup tool on
  oci:openai.gpt-5.5, then run it: where is order A-1042?
```

Locus Code loads the SDK's guide, checks the installed version, reads the
reference on agents and tools, and writes the file. It asks before the file
is created and before each command. This is the file it wrote:

```python
from __future__ import annotations

import sys

from locus import Agent, tool


ORDERS = {
    "A-1042": {
        "order_id": "A-1042",
        "status": "out_for_delivery",
        "location": "local delivery truck 18",
        "eta": "today by 6:00 PM",
    },
    "A-1039": {
        "order_id": "A-1039",
        "status": "delivered",
        "location": "front porch",
        "eta": "delivered yesterday at 2:14 PM",
    },
    "B-2044": {
        "order_id": "B-2044",
        "status": "processing",
        "location": "fulfillment center",
        "eta": "ships tomorrow",
    },
}


@tool(read_only=True)
def lookup_order(order_id: str) -> dict:
    """Return the current shipping status and location for an order."""
    normalized = order_id.strip().upper()
    return ORDERS.get(
        normalized,
        {
            "order_id": normalized,
            "status": "not_found",
            "location": None,
            "eta": None,
        },
    )


agent = Agent(
    model="oci:openai.gpt-5.5",
    tools=[lookup_order],
    system_prompt="Answer customer order-status questions using lookup_order.",
)


if __name__ == "__main__":
    prompt = " ".join(sys.argv[1:]) or "Where is order A-1042?"
    result = agent.run_sync(prompt)
    print(result.message)
```

Then it ran it:

```bash
python agent.py "Where is order A-1042?"
```

```text
Order A-1042 is out for delivery on local delivery truck 18. ETA: today by 6:00 PM.
```

A model writes the file, so the code differs from one run to the next. What
stays the same is where it comes from: the SDK's own guide and source.

## What it reads

The agent does not answer questions about Locus from memory. It reads three
sources, all read-only:

| Source | What it is | Works offline |
|---|---|---|
| The guide | the `locus` skill the installed `locus-sdk` ships, with its reference files | yes |
| The source | the installed SDK's own code, the final word on a signature | yes |
| The documentation | this site: guides, how-tos, notebooks, the API reference | no |

- The guide is in force without being asked for in a turn that names Locus,
  and in every turn of a project that depends on `locus-sdk`.
- The guide and the source are those of the installed SDK, so what the agent
  writes matches the version the project runs on.
- The documentation index is downloaded once a day and searched on the
  machine: a query is not sent anywhere.

[Knowledge of Locus](tools.md#knowledge-of-locus) has the settings.

## What to ask for

The SDK's parts are the vocabulary. Name the part and Locus Code builds on it:

| Ask for | It builds on |
|---|---|
| a tool that changes something, held for a person above a limit | the [admission gate](../concepts/control-layer.md) |
| a pipeline, an orchestrator with specialists, a swarm, a graph | the [multi-agent shapes](../concepts/multi-agent.md) |
| answers from your documents | [RAG](../concepts/rag.md) on Oracle Database 26ai |
| a conversation that survives a restart | [checkpointers](../concepts/checkpointers.md) |
| tests that run without a model | the SDK's [model doubles](../concepts/testing.md) |
| a service | the [agent server](../concepts/server.md) |

Say which model the agent should run on, as `provider:model`. Without one,
Locus Code looks at what the project and the environment offer before it
chooses.

## Where next

- [Working with the agent](working.md): subagents, saved workflows, loops,
  goals.
- [Permissions](permissions.md): what is asked, what runs, what is refused.
- [The Agent](../concepts/agent.md): the class every example on this site
  builds on.
