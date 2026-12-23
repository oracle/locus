---
title: Coming from CrewAI
description: "Moving a CrewAI app to the Locus SDK: agents, tasks, sequential and hierarchical crews, Flows, tools, memory and human input map across."
---

# Coming from CrewAI

If you have built with CrewAI, the ideas carry over: agents with a role and
tools, work split into steps, a crew that runs them in order or under a
manager, Flows for event-driven control, memory and human input. This page
maps each concept, shows one crew written both ways and lists what differs.

The SDK has no dependency on CrewAI.

{{ locus_diagram composition }}

## Concept map

| CrewAI | Locus SDK | Difference |
|---|---|---|
| `Agent(role=, goal=, backstory=, tools=, llm=)` | [`Agent(model=, system_prompt=, tools=)`](../concepts/agent.md) | Role, goal and backstory become the system prompt |
| `Task(description=, expected_output=, agent=)` | The prompt each agent receives | `output_schema=` on the agent for a typed result |
| `Task(output_pydantic=)` | `output_schema=` | [Structured output](../concepts/structured-output.md) |
| `Crew(process=Process.sequential).kickoff()` | [`SequentialPipeline`](../concepts/multi-agent/composition.md) and `await pipeline.run(...)` | Each agent's output feeds the next |
| `Process.hierarchical` with `manager_llm=` | [Orchestrator with specialists](../concepts/multi-agent/orchestrator.md) | A coordinator assigns sub-tasks to experts |
| Flows (`@start`, `@listen`) | [StateGraph](../concepts/multi-agent/graph.md) or the [Functional API](../concepts/multi-agent/functional.md) | Branches, cycles and checkpointed state |
| `@tool` from `crewai.tools` | [`@tool`](../concepts/tools.md) from `locus.tools` | |
| `Task(human_input=True)` | `ask_user`, or [`gate_tool`](../concepts/control-layer.md) with a policy | The gate holds a call because your policy says so, not because the model asks |
| `memory=True` | A [memory manager](../use-cases/agent-memory.md) and a checkpointer | Long-term memory scoped per user, threads that survive restarts |
| `knowledge_sources=` | A [RAG retriever](../concepts/rag.md) as a tool | Including Oracle Database 26ai vector search |
| `max_iter=` | `max_iterations=`, plus token, cost and time budgets | See [cost control](../use-cases/agent-cost-control.md) |

## One crew, both ways

A researcher finds the likely causes, and a writer turns them into a paragraph
for the team.

=== "Locus SDK"

    ```python
    import asyncio

    from locus.agent import Agent
    from locus.agent.composition import SequentialPipeline

    researcher = Agent(model="openai:gpt-5.5", system_prompt="You are a researcher. Find the likely causes.")
    writer = Agent(model="openai:gpt-5.5", system_prompt="You are a writer. Explain the findings in one paragraph.")

    pipeline = SequentialPipeline(agents=[researcher, writer])
    result = asyncio.run(pipeline.run("Why did checkout conversion drop last week?"))
    print(result.final_output)
    ```

=== "CrewAI"

    ```python
    from crewai import Agent, Crew, Process, Task

    researcher = Agent(role="Researcher", goal="Find why checkout conversion dropped", backstory="You dig through data.")
    writer = Agent(role="Writer", goal="Explain findings to the team", backstory="You write clearly.")

    research = Task(description="Find why checkout conversion dropped last week.", expected_output="Three likely causes", agent=researcher)
    report = Task(description="Write a short summary for the team.", expected_output="One paragraph", agent=writer)

    crew = Crew(agents=[researcher, writer], tasks=[research, report], process=Process.sequential)
    print(crew.kickoff())
    ```

In Locus the steps are agents in a pipeline, and the first prompt is the
task. When the flow needs branches or a loop, move the same agents into a
[StateGraph](../concepts/multi-agent/graph.md) node by node.

## What the SDK adds

- **A policy in front of consequential actions.** Any agent in the crew that
  calls a gated tool goes through your policy: allow, hold for a person, or
  deny. Approvals survive restarts and every decision is audited. See
  [human-in-the-loop agents](../use-cases/human-in-the-loop-agents.md).
- **Eight multi-agent shapes behind one `Agent`**, from pipelines to A2A
  across services. See [multi-agent workflows](../use-cases/multi-agent-workflows.md).
- **OCI Generative AI and Oracle Database 26ai first-class**, with OpenAI,
  Anthropic and OpenAI-compatible servers from the same model string.

## Where to go next

- [Quickstart](quickstart.md)
- [Multi-agent workflows](../use-cases/multi-agent-workflows.md)
- [Coming from LangGraph](coming-from-langgraph.md) ·
  [Coming from the OpenAI Agents SDK](coming-from-openai-agents.md)
