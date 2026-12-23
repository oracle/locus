---
title: Coming from LangGraph
description: "Moving a LangGraph app to the Locus SDK: StateGraph, Send, the Functional API, checkpointers and interrupts map across, plus an admission gate."
---

# Coming from LangGraph

If you have built with LangGraph, the Locus SDK's
[StateGraph](../concepts/multi-agent/graph.md) will look familiar: the same
builder methods, `START` and `END`, conditional edges, checkpointed state,
interrupts for human-in-the-loop and `Send` for scatter-gather. This page maps
the concepts, shows one graph written both ways and lists what differs.

The SDK has no dependency on LangChain or LangGraph.

{{ locus_diagram graph }}

## Concept map

| LangGraph | Locus SDK | Difference |
|---|---|---|
| `StateGraph(State)` with a `TypedDict` | [`StateGraph()`](../concepts/multi-agent/graph.md), optional `state_schema=` Pydantic model | Schema is optional; reducers are declared on the model |
| `add_node`, `add_edge`, `add_conditional_edges`, `START`, `END` | Same names, from `locus.multiagent` | |
| `builder.compile().invoke(state)` | `await graph.execute(state)` returns a `GraphResult`; `compile()` then `invoke` or `run_sync` give the final state | Async-first |
| `Send(node, arg)` from `langgraph.types` | `Send(node, payload, metadata)` from `locus.core.send` ([example 20](../notebooks/notebook_20_map_reduce_support_triage.md)) | Extra `metadata` field |
| `@entrypoint`, `@task` from `langgraph.func` | `@entrypoint`, `@task` from `locus.multiagent.functional` ([Functional API](../concepts/multi-agent/functional.md)) | A task wraps a coroutine that calls an `Agent` |
| Checkpointers with a `thread_id` | [Checkpointers](../concepts/checkpointers.md) with a `thread_id` ([persist conversations](persist-conversations.md)) | Oracle Database 26ai, OCI Object Storage, Postgres and others |
| `interrupt()` from `langgraph.types` | [Interrupts](../concepts/interrupts.md) ([example 15](../notebooks/notebook_15_human_in_the_loop.md)) | |
| `langgraph-oracledb` store and saver | Native Oracle store and checkpointer | Async method names match `langgraph-oracledb` |
| `create_react_agent` | [`Agent`](../concepts/agent.md) | One class; a graph is one of eight multi-agent shapes |

## One graph, both ways

An alert with high anomaly confidence pages on-call; anything else is
auto-resolved.

=== "Locus SDK"

    ```python
    import asyncio

    from locus.multiagent import END, START, StateGraph


    async def check(state):
        return {"needs_human": state["confidence"] >= 80}


    async def escalate(state):
        return {"disposition": "paged on-call"}


    async def auto_close(state):
        return {"disposition": "auto-resolved"}


    graph = StateGraph()
    graph.add_node("check", check)
    graph.add_node("escalate", escalate)
    graph.add_node("auto_close", auto_close)
    graph.add_edge(START, "check")
    graph.add_conditional_edges(
        "check",
        lambda state: "escalate" if state["needs_human"] else "auto_close",
    )
    graph.add_edge("escalate", END)
    graph.add_edge("auto_close", END)

    result = asyncio.run(graph.execute({"confidence": 95}))
    print(result.final_state["disposition"])  # paged on-call
    ```

=== "LangGraph"

    ```python
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph


    class State(TypedDict, total=False):
        confidence: int
        needs_human: bool
        disposition: str


    def check(state: State):
        return {"needs_human": state["confidence"] >= 80}


    def escalate(state: State):
        return {"disposition": "paged on-call"}


    def auto_close(state: State):
        return {"disposition": "auto-resolved"}


    builder = StateGraph(State)
    builder.add_node("check", check)
    builder.add_node("escalate", escalate)
    builder.add_node("auto_close", auto_close)
    builder.add_edge(START, "check")
    builder.add_conditional_edges(
        "check",
        lambda state: "escalate" if state["needs_human"] else "auto_close",
    )
    builder.add_edge("escalate", END)
    builder.add_edge("auto_close", END)

    graph = builder.compile()
    print(graph.invoke({"confidence": 95})["disposition"])  # paged on-call
    ```

The node functions and the wiring carry over line for line. What changes is
the import, the optional state schema and that Locus runs the graph with
`await graph.execute(...)`.

## What the SDK adds

- **An admission gate.** A consequential action routed through `admit()` runs
  only after your policy allows it, can be held for a person, and is recorded.
  See [guarantees and boundaries](../why-locus.md) for exactly what that
  covers and where it stops.
- **Eight multi-agent shapes behind one `Agent`**: pipelines, graphs,
  orchestrator, swarm, handoff, debate, A2A and DeepAgent. See
  [multi-agent shapes](../concepts/multi-agent.md).
- **OCI Generative AI and Oracle Database 26ai first-class**, with OpenAI,
  Anthropic and OpenAI-compatible endpoints from the same model string.

## Where to go next

- [Quickstart](quickstart.md)
- [StateGraph](../concepts/multi-agent/graph.md)
- [Examples](../notebooks/index.md)
- [Coming from the OpenAI Agents SDK](coming-from-openai-agents.md)
- [Coming from CrewAI](coming-from-crewai.md)
