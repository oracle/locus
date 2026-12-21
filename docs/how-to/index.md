---
title: How-to guides
description: Task-by-task guides for the Locus agent SDK — install, connect a model provider, build tools, persist conversations, evaluate in CI and deploy to OCI.
---

# How-to guides

Each guide does one job end to end. For what the pieces are and how they fit, read the [concepts](../concepts/index.md); for runnable programs, browse the [examples](../notebooks/index.md).

## Get started

- **[Quickstart](quickstart.md)**: install the SDK, run one complete agent and check the result.
- **[First controlled action](first-controlled-action.md)**: a credential-free refund example showing all three admission outcomes and its audit record.
- **[Install extras](install-extras.md)**: which pip extra enables which providers, stores and features.
- **[The locus command](command-line.md)**: every subcommand, with its actions and exit codes.
- **[Build it with Codex](codex.md)**: let OpenAI Codex build on the SDK with a skill and a sandbox.

## Models and configuration

- **[Configure a model provider](configure-providers.md)**: credentials and endpoints for OCI Generative AI, OpenAI, Anthropic, self-hosted servers and any OpenAI-compatible endpoint.
- **[Environment variables](environment-variables.md)**: the variables the SDK reads and their fallbacks.
- **[OCI Generative AI models](oci-models.md)**: the three transports to OCI Generative AI and which one a model uses.
- **[Dedicated AI Clusters](oci-dac.md)**: call models hosted on an OCI Dedicated AI Cluster.
- **[LiteLLM gateway](litellm-gateway.md)**: route through a LiteLLM proxy in front of many providers.

## Build

- **[Build a custom tool](custom-tools.md)**: turn a Python function into a tool the model can call.
- **[Persist conversations](persist-conversations.md)**: resume a conversation across runs with a checkpointer.
- **[Add a checkpointer backend](custom-checkpointer.md)**: implement the checkpointer contract for your own store.

## Test and ship

- **[Evaluate an agent in CI](evaluate-in-ci.md)**: fail the build when the agent gets worse.
- **[Benchmark the router](router-benchmark.md)**: measure how the router picks a multi-agent shape.
- **[Deploy](deploy.md)**: serve an agent with AgentServer anywhere FastAPI runs.
- **[Deploy to OCI](deploy-oci.md)**: put an AgentServer on Oracle Cloud Infrastructure from one values file.
- **[The box runner](../runner.md)**: run one agent's loop inside an NVIDIA OpenShell sandbox.

## Coming from another framework

- **[Coming from LangGraph](coming-from-langgraph.md)**: StateGraph, `Send`, the Functional API, checkpointers and interrupts, mapped across.
- **[Coming from the OpenAI Agents SDK](coming-from-openai-agents.md)**: agents, tools, handoffs, guardrails, sessions and tracing, mapped across.
- **[Coming from CrewAI](coming-from-crewai.md)**: agents, tasks, crews, Flows, tools, memory and human input, mapped across.

## Use cases

- **[AI agent use cases](../use-cases/index.md)**: pages that start from a problem, such as an approval by a person, RAG on Oracle Database 26ai or a sandbox for a coding agent, and show the shortest code that solves it.
