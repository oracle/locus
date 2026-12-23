---
title: Concepts
description: How the Locus agent SDK works — the Agent and its loop, the eight multi-agent shapes, tools, memory and RAG, reasoning, the control layer and model providers.
---

# Concepts

What each part of the SDK is, what it guarantees and how the parts fit
together. To get something running first, follow the
[quickstart](../how-to/quickstart.md); for task-by-task steps, see the
[how-to guides](../how-to/index.md).

## Start here: the agent loop

Every agent, alone or inside a multi-agent shape, runs the same loop:

{{ locus_diagram agent-loop }}

Each turn starts with the termination checks. The model thinks; if it asked
for tools, they run and the loop goes round again. When it answers without a
tool call, the answer can be checked against the evidence gathered before
the run ends. Read [the Agent](agent.md) and [the agent loop](agent-loop.md)
for each step, [Capabilities](../capabilities.md) for everything the SDK does
in one table.

## By topic

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph orchestrator }} **[Multi-agent shapes](multi-agent.md)**

    ---
    Eight ways to combine agents, from a fixed pipeline to a swarm of peers,
    in one process or across services.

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

- {{ locus_glyph agent-loop }} **[Building agents](agent.md)**

    ---
    What one agent carries through a run, and how you steer it: state,
    prompts, when it stops, pauses for a person, hooks and retries.

    [State](state.md) ·
    [Prompts](prompts.md) ·
    [Conversation management](conversation-management.md) ·
    [Structured output](structured-output.md) ·
    [Termination](termination.md) ·
    [Interrupts](interrupts.md) ·
    [Hooks](hooks.md) ·
    [Retry strategies](retry.md) ·
    [Errors](errors.md)

- {{ locus_glyph coding-harness }} **[Tools and the coding harness](tools.md)**

    ---
    A Python function becomes a tool the model can call. MCP brings in tools
    from other servers, and the coding harness runs file and shell tools in a
    sandbox. Skills are instruction bundles the agent loads on demand;
    playbooks are ordered steps with the tools each one expects.

    [Idempotency](idempotency.md) ·
    [Executors](executors.md) ·
    [MCP](mcp.md) ·
    [OCI tools](oci-tools.md) ·
    [Multi-modal providers](multi-modal-providers.md) ·
    [The coding harness](../harness.md) ·
    [Sandbox backends](../harness/backends.md) ·
    [OCI GenAI Sandboxes](../harness/oci-sandbox.md) ·
    [NVIDIA OpenShell](../harness/openshell.md) ·
    [Skills](skills.md) ·
    [Playbooks](playbooks.md)

- {{ locus_glyph memory-rag }} **[Memory, RAG and Oracle Database 26ai](memory.md)**

    ---
    Working, thread and long-term memory, retrieval over your documents, and
    Oracle Database 26ai behind the parts that persist.

    [Memory](memory.md) ·
    [Checkpointers & Store](checkpointers.md) ·
    [Long-term memory manager](memory-manager.md) ·
    [RAG](rag.md) ·
    [PgCheckpointer](../pg-checkpointer.md) ·
    [Oracle Database 26ai](oracle-26ai.md)

- {{ locus_glyph debate }} **[Reasoning](reasoning.md)**

    ---
    Add-ons that catch mistakes before the next tool call: reflexion for
    wrong premises, grounding for unsupported claims, causal chains for
    contradictions.

    [Reasoning patterns](reasoning.md) ·
    [GSAR (typed grounding)](gsar.md) ·
    [Typed decisions](../decision.md)

- {{ locus_glyph observability }} **[Observability and serving](observability.md)**

    ---
    See every step as it happens, with events, streaming and OpenTelemetry,
    then serve the agent over HTTP and test and evaluate it.

    [Observability](observability.md) ·
    [Events](events.md) ·
    [Streaming](streaming.md) ·
    [SSE event catalogue](sse-events.md) ·
    [Agent server](server.md) ·
    [Testing](testing.md) ·
    [Evaluation](evaluation.md)

- {{ locus_glyph control }} **[Control layer](control-layer.md)**

    ---
    The admission gate in front of the actions you route through it: your
    policy allows each call, holds it for a person or denies it, and every
    decision is recorded.

    [Control-layer architecture](control-layer.md) ·
    [Writing a policy that holds](policy-authoring.md) ·
    [Guardrails](safety.md) ·
    [Guarantees & boundaries](../why-locus.md)

- {{ locus_glyph oci-genai }} **[Model providers](models.md)**

    ---
    One model string picks the provider: OCI Generative AI, OpenAI, Anthropic
    or any OpenAI-compatible server, switched without code changes.

    [OCI Generative AI](providers/oci.md) ·
    [Multi-tenancy on OCI](tenancy.md) ·
    [OCI Responses API](oci-responses.md) ·
    [OpenAI](providers/openai.md) ·
    [Anthropic](providers/anthropic.md) ·
    [OpenAI-compatible endpoints](providers/openai-compatible.md) ·
    [Resilience](providers/resilience.md)

</div>

## Research and the project

- **[Research](../research/index.md)**: findings from building the control layer, with public, runnable methods and scoring code.
- **[Policy blindness](../research/policy-blindness.md)**: a measured study of the blind spots in admission policies and action classifiers.
- **[Guarantees & boundaries](../why-locus.md)**: what the SDK enforces, what you configure, and what stays model-dependent.
- **[Compatibility & releases](../compatibility.md)**: supported Python versions, API stability, deprecations and integration status.
- **[Release notes](../release-notes.md)**: what changed in each release, newest first.
- **[About & maintainers](../about.md)**: who maintains the SDK, and how releases, security reports and contributions are managed.
