---
title: Durable agents that survive restarts
description: "Durable AI agents in Python: save state after every step, resume in a new process with the same thread_id, and avoid running a tool twice after a crash."
---

# Durable agents that survive restarts

A real case outlives a process. A refund opens on Friday, the service
redeploys over the weekend, and Monday's run has to pick up the same
conversation, with every lookup and approval carried forward. Without saved
state, the agent starts over. With a checkpointer, the same `thread_id`
round-trips through crashes, redeploys and new containers.

{{ locus_diagram durable-resume }}

The checkpointer saves the agent's state as the run goes. When a new process
runs the agent with the same `thread_id`, the newest checkpoint is loaded
before the first model call, and the run carries on where it stopped.

## One argument

```python
from locus.agent import Agent
from locus.memory.backends.file import FileCheckpointer

agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[lookup_ticket],
    checkpointer=FileCheckpointer(base_dir="./threads"),
)

# 02:00: the case is worked, then the runner restarts
agent.run_sync("Work ticket T-4821 and record what you did.", thread_id="case-4821")

# 08:00: next shift, a different process, the same thread_id
agent.run_sync("What did we do on this ticket, and why?", thread_id="case-4821")
```

`FileCheckpointer` keeps one directory per thread, which is handy locally.
In production, keep threads in Oracle Database 26ai with
`oracle_checkpointer()`, next to the data the agent acts on, or in Postgres,
MySQL, Redis or OCI Object Storage.

## Don't run a tool twice after a crash

A process can die after a tool returned but before the next save. On resume,
the agent would call that tool again, which matters for a refund or a page.
Two settings close the gap:

- `durability` decides how the per-iteration saves are made: `"sync"`, the
  default, writes each one before the next model call.
- The tool-effect ledger records every executed call as it returns. A crashed
  turn continued with `agent.resume(invocation_id=..., thread_id=...)`
  replays the recorded results instead of running the tools again.

```python
agent = Agent(model="oci:openai.gpt-oss-120b", tools=[...], checkpointer=cp, durability="async")

agent.run_sync("Work ticket T-4821.", thread_id="case-4821", invocation_id="job-77")
# ... the process dies mid-run; a new one continues the same turn:
async for event in agent.resume(invocation_id="job-77", thread_id="case-4821"):
    ...
```

A checkpoint gives you durability, not a tamper-evident record. For a record
of decisions that can be verified, use the control layer's audit trail.

## Go further

- [Checkpointers](../concepts/checkpointers.md): every backend, durability
  modes, time travel, TTL and encryption
- [Idempotency](../concepts/idempotency.md): `idempotent=True` and the
  tool-effect ledger in detail
- [Human-in-the-loop agents](human-in-the-loop-agents.md): a run that pauses
  for days waiting for a person uses the same checkpoints
