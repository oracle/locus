---
title: AI agent use cases
description: "What to build with the Locus agent SDK: human-in-the-loop, multi-agent, A2A, OCI GenAI, local models, 26ai RAG, MCP, guardrails and tracing."
---

# AI agent use cases

Each page starts from a problem, not from the SDK. It explains the problem in
a paragraph, draws how the pieces fit, shows the shortest code that solves it,
and links to the pages that go deeper.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph control }} **[Human-in-the-loop agents](human-in-the-loop-agents.md)**

    ---
    For refunds, deploys and access grants that should wait for a person.
    Your policy holds the call, the run parks, someone approves hours later,
    and the run resumes, even in a new process. No one can approve past a
    deny, and every decision is recorded.

- {{ locus_glyph pipelines }} **[Multi-agent workflows in Python](multi-agent-workflows.md)**

    ---
    For work that needs more than one agent. Chain them, fan out, route
    through a graph, put a coordinator over specialists, or let peers share
    the work, all on one Agent class, one event stream and one gate.

- {{ locus_glyph structured }} **[Structured output from AI agents](structured-output-agents.md)**

    ---
    For answers your code consumes. A Pydantic model in, a validated object
    out, with the model asked to fix any answer that fails validation.

- {{ locus_glyph local-models }} **[Agents on local models](local-model-agents.md)**

    ---
    For data that should stay on your machines, or no API bill. One model
    string, such as `ollama:qwen3`, points an agent at Ollama, vLLM, LM Studio
    or llama.cpp. Tools, memory, the multi-agent shapes and the admission gate
    work unchanged.

- {{ locus_glyph oci-genai }} **[Agents on OCI Generative AI](oci-generative-ai-agents.md)**

    ---
    For GPT, Claude, Llama, Gemini, Grok and Cohere without a key per vendor.
    One OCI profile on a laptop, workload identity in production, billing
    through your tenancy, and new models as soon as OCI lists them.

- {{ locus_glyph oracle-rag }} **[RAG agents on Oracle Database 26ai](rag-agents-oracle-26ai.md)**

    ---
    For agents that answer from your own documents. 26ai keeps vectors next
    to your relational data. The agent gets one search tool, with hybrid
    search, in-database embeddings and optional reranking, and no separate
    vector database.

- {{ locus_glyph tools-mcp }} **[MCP tools for Python agents](mcp-tools-for-agents.md)**

    ---
    For tools someone else already built, or tools you want to share. Use any
    Model Context Protocol server's tools in an agent, or publish your agent's
    tools to Claude Desktop, Cline and other clients with one command.

- {{ locus_glyph a2a }} **[A2A agents across services](a2a-agents.md)**

    ---
    For agents owned by different teams or running on different stacks.
    Serve an agent over A2A v1.0 with an Agent Card, call any A2A peer, and
    carry approvals across the wire.

- {{ locus_glyph coding-harness }} **[A sandbox for AI coding agents](coding-agent-sandbox.md)**

    ---
    For agents that write code and run commands. Read, write, edit, search and
    shell tools run in an OCI GenAI Sandbox, a container or an SSH host.
    Every shell line is classified before it runs, so a policy can hold
    anything destructive for a person.

- {{ locus_glyph guardrails }} **[Guardrails for AI agents](guardrails-for-ai-agents.md)**

    ---
    For agents that face the public or handle personal data. Block dangerous
    tools, redact emails and card numbers, filter answers, and know which
    layer only advises and which one decides in code.

- {{ locus_glyph cost }} **[Control AI agent costs](agent-cost-control.md)**

    ---
    For agents with a bill attached. Token, cost and time budgets that stop
    a run, cost on every result, and a daily spend limit on refunds and
    other paid actions.

- {{ locus_glyph observability }} **[Agent observability with OpenTelemetry](agent-observability-opentelemetry.md)**

    ---
    For finding out what an agent actually did. One trace per run, with a
    span for every model and tool call that your existing dashboards
    understand, and token cost on every result.

- {{ locus_glyph oracle-memory }} **[AI agents with long-term memory](agent-memory.md)**

    ---
    For agents that should know who they're talking to. Threads that survive
    restarts, preferences recalled in the next conversation and scoped per
    user, all in one database.

- {{ locus_glyph oracle-checkpoints }} **[Durable agents that survive restarts](durable-agents.md)**

    ---
    For cases that outlive a process. State is saved as the run goes, a new
    process picks it up with the same `thread_id`, and a crashed turn can
    be continued without running its tools again.

- {{ locus_glyph skills-eval }} **[Testing AI agents](testing-ai-agents.md)**

    ---
    For agents you change every week. Script the model for offline unit
    tests, attack your gates with a compromised model, and fail the build
    when evals regress.

- {{ locus_glyph agent-loop }} **[Benchmark an AI agent framework](benchmark-agent-frameworks.md)**

    ---
    For choosing a framework on numbers you can check. Overhead of eight
    frameworks with the model held still, then time, tokens, cost and
    correctness on six tasks you can port to any of them.

- {{ locus_glyph web-ui }} **[Connect an agent to a web UI](agent-web-ui.md)**

    ---
    For agents people use in a browser. Stream into Vercel AI SDK `useChat`
    or AG-UI components, resume a dropped stream, and show approvals in the
    page.

- {{ locus_glyph server }} **[Deploy AI agents to production](deploy-ai-agents.md)**

    ---
    For agents other people call. One server with streaming and threads,
    then a container, Kubernetes, serverless, or OCI generated from one file.

</div>

## Try it first, with no account

```bash
pip install locus-sdk && python -m locus.rogue
```

It runs offline. You play an attacker who already controls the model and
try to make it do damage; the admission gate stops each attempt and writes it
to a tamper-evident audit trail.
