---
title: Multi-agent workflows in Python
description: "Build multi-agent workflows in Python: pipelines, graphs, an orchestrator, swarms, handoffs and A2A, all on one Agent class with one event stream."
---

# Multi-agent workflows in Python

Some work is too big or too varied for one agent: a research step, a data
step and a review step each want their own prompt, tools and model. The SDK
gives you eight ways to put agents together, from a fixed pipeline to agents
that pick the next step themselves. Every one is built on the same `Agent`
class, emits events to the same stream and runs under the same admission
gate, so changing the shape later does not mean rewriting the agents.

{{ locus_diagram multi-agent-patterns }}

## Pick the shape from the work

| The work looks like | Use | Key class |
|---|---|---|
| Do A, then B, then C, or ask several agents the same question | [Composition](../concepts/multi-agent/composition.md) | `SequentialPipeline`, `ParallelPipeline`, `LoopAgent` |
| Branches, cycles, retries, a pause for a person | [StateGraph](../concepts/multi-agent/graph.md) | `StateGraph` |
| One coordinator hands sub-tasks to experts | [Orchestrator](../concepts/multi-agent/orchestrator.md) | `create_orchestrator`, `Specialist` |
| Peers pick up tasks from a shared context | [Swarm](../concepts/multi-agent/swarm.md) | `Swarm` |
| One agent passes the conversation to another, with a summary | [Handoff](../concepts/multi-agent/handoff.md) | `create_handoff_manager` |
| Agents in other processes, services or teams | [A2A](a2a-agents.md) | `A2AServer`, `A2AClient` |
| Long research with planning, subagents and grounding | [DeepAgent](../concepts/deepagent.md) | `create_deepagent` |

Three questions settle it almost every time: do the agents run in different
processes (A2A), does the flow have cycles or conditions (StateGraph), and
should one agent coordinate or should peers collaborate (orchestrator or
swarm). The [multi-agent overview](../concepts/multi-agent.md#pick-a-shape)
walks through the decision tree.

## A pipeline in a few lines

When the flow is a straight chain, a pipeline is enough. Each agent's output
feeds the next one:

```python
from locus.agent.composition import SequentialPipeline

pipeline = SequentialPipeline(agents=[research, draft, review])
result = await pipeline.run("Why did checkout conversion drop last week?")
print(result.final_output)
```

`ParallelPipeline` sends one input to several agents at once and merges the
answers. `LoopAgent` reruns one agent until a condition holds, such as a
reviewer approving the draft.

## A coordinator over specialists

When the agents should decide who does what, give a coordinator a set of
specialists. Each has its own description, prompt and tools:

```python
from locus.models import get_model
from locus.multiagent import Specialist, create_orchestrator

research = Specialist(
    name="research",
    specialist_type="research",
    description="Searches sources. Collects evidence. Summarises what it found.",
    system_prompt="You are the Research specialist.",
    tools=[web_search, fetch_page],
)
data = Specialist(
    name="data",
    specialist_type="data",
    description="Queries the warehouse. Reconstructs timelines. Quantifies impact.",
    system_prompt="You are the Data specialist.",
    tools=[query_metrics, query_warehouse],
)

orchestrator = create_orchestrator(
    name="coordinator",
    specialists=[research, data],
).with_model(get_model("oci:openai.gpt-oss-120b"))
```

## Graphs for control flow you can read

A `StateGraph` is the shape for flows with branches and loops: route a
critical incident to a person, loop a draft back to its author until the
reviewer approves, or fan out to many workers with `Send` and collect their
results. Nodes can call `interrupt()` to pause for a person, and the graph
resumes from a [checkpoint](../concepts/checkpointers.md) when they answer.

## What every shape shares

- **The admission gate.** A consequential tool call is checked against your
  policy whichever agent makes it, so adding a specialist does not add an
  unguarded path. See [human-in-the-loop agents](human-in-the-loop-agents.md).
- **One event stream.** Every agent's model calls and tool calls go to the
  same stream, and on to
  [OpenTelemetry](agent-observability-opentelemetry.md) when you turn it on.
- **Any model per agent.** A cheap model can triage while a frontier model
  writes the report, on [OCI Generative AI](oci-generative-ai-agents.md),
  OpenAI, Anthropic or a [local model](local-model-agents.md).

## Run the examples without an account

The multi-agent examples in the repository run on the bundled mock model,
so you can watch the shapes work before connecting a provider:

```bash
pip install locus-sdk
git clone https://github.com/oracle/locus && cd locus
python examples/notebook_19_composition.py
python examples/notebook_22_orchestrator_pattern.py
python examples/notebook_24_swarm_multiagent.py
```

## Go further

- [Multi-agent overview](../concepts/multi-agent.md): all eight shapes and
  the workflow primitives (`Send`, `interrupt()`, `Command`)
- [Incident response runbook](../notebooks/notebook_77_incident_response.md):
  triage, parallel investigators, a severity gate and a typed postmortem
- [Debate with a judge](../notebooks/notebook_26_debate_with_judge.md): two
  agents argue, a third returns a typed verdict
- [Durable agents](durable-agents.md): resume a long workflow after a crash
