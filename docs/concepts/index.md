---
title: Concepts
description: How the Locus agent SDK works — the Agent and its loop, the eight multi-agent shapes, tools, memory and RAG, reasoning, the control layer and model providers.
hide:
  - toc
section_skip:
  - Start here
section_groups:
  Multi-agent shapes: "Eight ways to combine agents, from a fixed pipeline to a swarm of peers, in one process or across services."
  Oracle Cloud: "Oracle Database 26ai behind search, threads and memory, and the same work run across OCI tenancies."
  Agents: "What one agent carries through a run and how you steer it: state, prompts, stops, pauses, hooks and retries."
  Tools: "How tool calls run and never act twice, tools from MCP servers, OCI's own APIs, and services beyond the model."
  The coding harness: "File, search and shell tools for coding agents, run unchanged in a local, OCI or OpenShell sandbox."
  Memory and RAG: "Working, thread and long-term memory, retrieval over your documents, and the stores that keep them."
  Reasoning: "Reflexion and grounding catch a mistake before the next tool call; a typed decision scores each answer."
  Skills and playbooks: "Instruction bundles the agent loads on demand, and ordered steps with the tools each one expects."
  Observability and serving: "See every step as it happens, serve the agent over HTTP, then test and evaluate it."
  Control layer: "Your policy allows a routed action, holds it for a person or denies it, and every decision is recorded."
  Model providers: "One model string picks the provider: OCI Generative AI, OpenAI, Anthropic or any OpenAI-compatible server."
  Research: "Findings from building the control layer, with public, runnable methods and scoring code."
  Project: "What the SDK guarantees, which versions it supports, what changed in each release and who maintains it."
---

# Concepts

What each part of the SDK is, what it guarantees and how the parts fit
together. To get something running first, follow the
[quickstart](../how-to/quickstart.md); for task-by-task steps, see the
[how-to guides](../how-to/index.md).

Every agent, alone or inside a multi-agent shape, runs the same loop:

{{ locus_diagram agent-loop }}

Each turn starts with the termination checks. The model thinks; if it asked
for tools, they run and the loop goes round again. When it answers without a
tool call, the answer can be checked against the evidence gathered before
the run ends.

Start here
{ .locus-eyebrow }

<div class="locus-feat" markdown>

- [Multi-agent shapes](multi-agent.md)

    Pipelines, graphs, an orchestrator, a swarm, handoffs, debate, A2A and DeepAgent.

- [The Agent](agent.md)

    Give it a model, tools and a system prompt, then add features as you need them.

- [Agent loop](agent-loop.md)

    Think, execute, reflect: what happens on every turn, and when the run stops.

- [Tools](tools.md)

    A Python function becomes a tool the model can call.

- [Model providers](models.md)

    One model string picks the provider, switched without code changes.

- [Capabilities](../capabilities.md)

    Everything the SDK does, in one table.

</div>

## By topic

{{ locus_section groups }}

<div class="locus-onward" markdown>

Ready to build something?
{ .locus-onward__ask }

[Open the how-to guides](../how-to/index.md){ .md-button }

</div>
