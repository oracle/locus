---
title: Coming from the OpenAI Agents SDK
description: "Moving an OpenAI Agents SDK app to the Locus SDK: Agent, tools, handoffs, guardrails, sessions and tracing map across, on any model provider."
---

# Coming from the OpenAI Agents SDK

If you have built with the OpenAI Agents SDK, most of what you wrote carries
over: an agent with instructions and tools, a decorator that turns a function
into a tool, handoffs, guardrails, sessions and tracing. This page maps each
concept, shows one agent written both ways and lists what differs.

The SDK has no dependency on the OpenAI Agents SDK, and its model string
reaches OpenAI, OCI Generative AI, Anthropic and any OpenAI-compatible server,
including Ollama and vLLM.

{{ locus_diagram agent-loop }}

## Concept map

| OpenAI Agents SDK | Locus SDK | Difference |
|---|---|---|
| `Agent(name=, instructions=, tools=, model=)` | [`Agent(model=, system_prompt=, tools=)`](../concepts/agent.md) | The model string picks the provider: `openai:`, `oci:`, `anthropic:`, `ollama:` and more |
| `@function_tool` | [`@tool`](../concepts/tools.md) from `locus.tools` | |
| `Runner.run_sync(agent, input).final_output` | `agent.run_sync(prompt).text` | `async for event in agent.run(...)` streams every step |
| `max_turns=` | `max_iterations=`, plus `token_budget`, `max_cost_usd` and `time_budget_seconds` | See [cost control](../use-cases/agent-cost-control.md) |
| `output_type=` | `output_schema=` | [Structured output](../concepts/structured-output.md) |
| `handoffs=[...]` | [Handoff](../concepts/multi-agent/handoff.md), one of eight [multi-agent shapes](../concepts/multi-agent.md) | Also pipelines, graphs, an orchestrator, swarms, debate, A2A and DeepAgent |
| `input_guardrails`, `output_guardrails` | `GuardrailsHook`, `OutputFilterHook` | See [guardrails](../use-cases/guardrails-for-ai-agents.md) |
| `needs_approval=` on a tool | [`gate_tool`](../concepts/control-layer.md) with a policy and an approval store | A policy decides allow, hold or deny; approvals are durable, decisions are audited, and a deny can't be approved |
| `session=`, `SQLiteSession` | A [checkpointer](../concepts/checkpointers.md) with a `thread_id` | Oracle Database 26ai, PostgreSQL, Redis, S3 and others |
| `trace()`, built-in tracing | `TelemetryHook` | OpenTelemetry with the GenAI conventions, to any backend; see [observability](../use-cases/agent-observability-opentelemetry.md) |
| `mcp_servers=` | [MCP tools](../use-cases/mcp-tools-for-agents.md) | Also publishes your tools as an MCP server |

## One agent, both ways

=== "Locus SDK"

    ```python
    from locus.agent import Agent
    from locus.tools import tool


    @tool
    def lookup_order(order_id: str) -> str:
        """Look up an order."""
        return f"{order_id}: delivered"


    agent = Agent(model="openai:gpt-5.5", system_prompt="You help with orders.", tools=[lookup_order])
    print(agent.run_sync("Where is ord-4821?").text)
    ```

=== "OpenAI Agents SDK"

    ```python
    from agents import Agent, Runner, function_tool


    @function_tool
    def lookup_order(order_id: str) -> str:
        """Look up an order."""
        return f"{order_id}: delivered"


    agent = Agent(name="support", instructions="You help with orders.", tools=[lookup_order])
    print(Runner.run_sync(agent, "Where is ord-4821?").final_output)
    ```

The tool function is the same; the decorator and the run call change. To run
the same agent on OCI Generative AI or a local model, change only the model
string, for example `oci:openai.gpt-oss-120b` or `ollama:qwen3`.

## What the SDK adds

- **A policy in front of consequential actions.** Both SDKs can pause a tool
  call for approval. In Locus, your policy decides which calls run, which wait
  for a person and which are refused, from what each call does and what it
  costs. Approvals survive restarts, every decision lands on an audit trail,
  and a deny can't be approved past. See
  [human-in-the-loop agents](../use-cases/human-in-the-loop-agents.md).
- **Any provider from one model string**, with OCI Generative AI and Oracle
  Database 26ai first-class.
- **Testing without a model.** Scripted and compromised model doubles for
  offline tests; see [testing AI agents](../use-cases/testing-ai-agents.md).

## Where to go next

- [Quickstart](quickstart.md)
- [Use cases](../use-cases/index.md)
- [Coming from LangGraph](coming-from-langgraph.md)
- [Coming from CrewAI](coming-from-crewai.md)
