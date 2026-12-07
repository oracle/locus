---
title: AI agent use cases
description: "What to build with the Locus agent SDK: human-in-the-loop approvals, agents on local models, RAG on Oracle Database 26ai, MCP tools and sandboxed coding agents."
---

# AI agent use cases

Each page starts from a problem rather than from the SDK. It shows the
shortest working code, then links to the pages that go deeper.

- **[Human-in-the-loop agents](human-in-the-loop-agents.md)**: pause a run for
  a person's approval and resume it later, even in a new process, with an audit
  record.
- **[Agents on local models](local-model-agents.md)**: run the same agents on
  Ollama, vLLM, LM Studio or llama.cpp, with no API key.
- **[RAG agents on Oracle Database 26ai](rag-agents-oracle-26ai.md)**: give an
  agent a retriever tool over 26ai vector search, with hybrid search and
  in-database embeddings.
- **[MCP tools for Python agents](mcp-tools-for-agents.md)**: use any MCP
  server's tools in an agent, and publish your own tools to desktop clients.
- **[A sandbox for AI coding agents](coding-agent-sandbox.md)**: read, write
  and shell tools that run in an OCI GenAI Sandbox, a container or an SSH host,
  with risky commands held for a person.

To try something first, with no account, run
`pip install locus-sdk && python -m locus.rogue`. It runs offline, and shows
the admission gate stop a model that tries to do something dangerous.
