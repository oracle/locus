---
title: AI agents with long-term memory
description: "Give Python AI agents memory: threads that survive restarts, long-term facts recalled across conversations, scoped per user, kept in Oracle Database 26ai."
---

# AI agents with long-term memory

A support agent that asks Alice for her currency every time she writes in
feels broken. One that remembers it, and never mixes her preferences up with
Bob's, feels like a colleague. Memory for agents comes in layers, and each
one answers a different question:

{{ locus_diagram memory-layers }}

| Layer | Remembers | For how long |
|---|---|---|
| Working memory | the current run: prompt, tool calls, results | one run |
| The thread | one whole conversation, so it can resume anywhere | the conversation |
| Long-term memory | facts that outlive a conversation: preferences, standing rules | until you delete them |
| Knowledge | documents the agent looks up instead of remembering | your corpus |

## Remember across conversations

A memory manager runs around every run. Before the first model call it
retrieves relevant memories into the prompt; after the run it extracts the
facts worth keeping and stores them.

```python
from locus.agent import Agent
from locus.memory import LLMMemoryManager
from locus.memory.store import InMemoryStore

store = InMemoryStore()  # use OracleStore or PgMemory in production
agent = Agent(
    model="oci:openai.gpt-oss-120b",
    memory_manager=LLMMemoryManager(store=store, namespace_prefix=("acme", "users", "alice")),
)

agent.run_sync("I'm Alice. I always want quotes in EUR, never in USD.", thread_id="case-100")

# A new conversation, days later: the rule is already in the prompt.
agent.run_sync("Which currency do I want my quotes in?", thread_id="case-200")
```

`namespace_prefix` scopes the memories. Put the tenant first and the user
after it, and one user's facts never reach another user's prompt. By default
the manager extracts with a small heuristic that catches standing rules ("always
… never …"), who the user is and project context. For production, pass
`extract_fn` and let a small model decide what is worth keeping.

## Keep a conversation through restarts

The thread is short-term memory. A checkpointer saves the agent's state under
a `thread_id`, and any process can pick the conversation up:

```python
import os

from locus.agent import Agent
from locus.memory.backends import oracle_checkpointer

cp = oracle_checkpointer(
    dsn=os.environ["ORACLE_DSN"],
    user=os.environ["ORACLE_USER"],
    password=os.environ["ORACLE_PASSWORD"],
    table_name="support_threads",
)
agent = Agent(model="oci:openai.gpt-oss-120b", checkpointer=cp)
agent.run_sync("My name is Alice.", thread_id="case-100")
# another process, same thread
agent.run_sync("What is my name?", thread_id="case-100")
```

Checkpointers take the settings a shared store needs: a time-to-live per
thread, AES-256-GCM encryption at rest, and a scope that keeps applications
and users apart. Oracle Database, PostgreSQL, MySQL, Redis, S3, OCI Object
Storage, OpenSearch and file backends are included; see
[durable agents](durable-agents.md).

## Fit long runs in the context window

Working memory is the context window, and a long run eventually overflows
it. A conversation manager decides what to drop: keep the last few messages,
summarise older turns, or move large tool results out of the conversation
and leave a reference. Tiered compaction runs these in order as the window
fills, and `pin()` keeps a message through all of them. See
[conversation management](../concepts/conversation-management.md).

## One database for all of it

Threads, long-term memories and the vectors behind
[RAG](rag-agents-oracle-26ai.md) can each live in a different system. On
Oracle Database 26ai they live in one, next to the business data the agent
works on: one set of credentials, one backup and retention policy, and one
place to audit what the agent knew when it acted. `OracleStore` holds
long-term memories, and `OracleAgentMemoryManager` uses Oracle's own agent
memory, with extraction and retrieval scoped by user, agent and thread inside
the database. If you prefer a managed memory layer, `Mem0MemoryManager`
connects mem0.

## Go further

- [Memory](../concepts/memory.md): the layers and how each one is kept
- [Long-term memory manager](../concepts/memory-manager.md): memory types,
  extraction functions, scoping and every backend
- [Checkpointers](../concepts/checkpointers.md): backends and production
  settings
- Examples: [agent memory](../notebooks/notebook_05_agent_memory.md),
  [Oracle store](../notebooks/notebook_37_oracle_store.md)
