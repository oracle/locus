---
title: Concepts
description: How the Locus agent SDK works — the Agent and its loop, the eight multi-agent shapes, tools, memory and RAG, reasoning, the control layer and model providers.
---

# Concepts

What each part of the SDK is, what it guarantees and how the parts fit together. To get something running first, follow the [quickstart](../how-to/quickstart.md); for task-by-task steps, see the [how-to guides](../how-to/index.md).

## Start here

- [The Agent](agent.md) and its [agent loop](agent-loop.md)
- [Multi-agent shapes](multi-agent.md): the eight ways to combine agents
- [Tools](tools.md) and [model providers](models.md)
- [Capabilities](../capabilities.md): everything the SDK does, in one table

## Multi-agent shapes

[Composition (pipelines)](multi-agent/composition.md) ·
[StateGraph](multi-agent/graph.md) ·
[Functional API](multi-agent/functional.md) ·
[Graph streaming](graph-streaming.md) ·
[Orchestrator](multi-agent/orchestrator.md) ·
[Swarm](multi-agent/swarm.md) ·
[Handoff](multi-agent/handoff.md) ·
[A2A protocol](multi-agent/a2a.md) ·
[DeepAgent](deepagent.md) ·
[Production-readiness](multi-agent/production.md)

## Building agents

[State](state.md) ·
[Prompts](prompts.md) ·
[Conversation management](conversation-management.md) ·
[Structured output](structured-output.md) ·
[Termination](termination.md) ·
[Interrupts](interrupts.md) ·
[Hooks](hooks.md) ·
[Retry strategies](retry.md) ·
[Errors](errors.md)

## Tools and the coding harness

[Idempotency](idempotency.md) ·
[Executors](executors.md) ·
[MCP](mcp.md) ·
[Multi-modal providers](multi-modal-providers.md) ·
[The coding harness](../harness.md) ·
[OCI GenAI Sandboxes](../harness/oci-sandbox.md)

## Memory, RAG and Oracle Database 26ai

[Memory](memory.md) ·
[Checkpointers & Store](checkpointers.md) ·
[Long-term memory manager](memory-manager.md) ·
[RAG](rag.md) ·
[PgCheckpointer](../pg-checkpointer.md) ·
[Oracle Database 26ai](oracle-26ai.md)

## Reasoning

[Reasoning patterns](reasoning.md) ·
[GSAR (typed grounding)](gsar.md) ·
[Typed decisions](../decision.md)

## Control layer

[Control-layer architecture](control-layer.md) ·
[Writing a policy that holds](policy-authoring.md) ·
[Guardrails](safety.md) ·
[Guarantees & boundaries](../why-locus.md)

## Observability and serving

[Observability](observability.md) ·
[Events](events.md) ·
[Streaming](streaming.md) ·
[SSE event catalogue](sse-events.md) ·
[Agent server](server.md) ·
[Testing](testing.md) ·
[Evaluation](evaluation.md) ·
[Skills](skills.md) ·
[Playbooks](playbooks.md)

## Model providers

[OCI Generative AI](providers/oci.md) ·
[OCI Responses API](oci-responses.md) ·
[OpenAI](providers/openai.md) ·
[Anthropic](providers/anthropic.md) ·
[OpenAI-compatible endpoints](providers/openai-compatible.md) ·
[Resilience](providers/resilience.md)
