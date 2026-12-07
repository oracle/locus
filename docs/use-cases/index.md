---
title: AI agent use cases
description: "What to build with the Locus agent SDK: human-in-the-loop approvals, agents on local models, RAG on Oracle Database 26ai, MCP tools and sandboxed coding agents."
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

- {{ locus_glyph local-models }} **[Agents on local models](local-model-agents.md)**

    ---
    For data that should stay on your machines, or no API bill. One model
    string, such as `ollama:qwen3`, points an agent at Ollama, vLLM, LM Studio
    or llama.cpp. Tools, memory, the multi-agent shapes and the admission gate
    work unchanged.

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

- {{ locus_glyph coding-harness }} **[A sandbox for AI coding agents](coding-agent-sandbox.md)**

    ---
    For agents that write code and run commands. Read, write, edit, search and
    shell tools run in an OCI GenAI Sandbox, a container or an SSH host.
    Every shell line is classified before it runs, so a policy can hold
    anything destructive for a person.

</div>

## Try it first, with no account

```bash
pip install locus-sdk && python -m locus.rogue
```

It runs offline. You play an attacker who already controls the model and
try to make it do damage; the admission gate stops each attempt and writes it
to a tamper-evident audit trail.
