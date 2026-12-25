---
title: How-to guides
description: Task-by-task guides for the Locus agent SDK — install, connect a model provider, build tools, persist conversations, evaluate in CI and deploy to OCI.
hide:
  - toc
section_groups:
  Get started: "Install the SDK, run a first agent and see an action allowed, held and denied."
  Models and configuration: "Connect a model provider and set what the SDK reads from the environment."
  Build: "Give an agent tools of your own and a conversation that outlasts one run."
  Test and ship: "Measure an agent in your build, then serve it."
  Coming from another framework: "What you already know, mapped to this SDK name by name."
  Use cases: "Pages that start from a problem and show the shortest code that solves it."
section_cards:
  how-to/quickstart.md: "Install the SDK, run one complete agent and check the result."
  how-to/first-controlled-action.md: "A credential-free refund example showing all three admission outcomes and its audit record."
  how-to/install-extras.md: "Which pip extra enables which providers, stores and features."
  how-to/command-line.md: "Every subcommand, with its actions and exit codes."
  how-to/codex.md: "Let OpenAI Codex build on the SDK with a skill and a sandbox."
  how-to/configure-providers.md: "Credentials and endpoints for OCI Generative AI, OpenAI, Anthropic and any OpenAI-compatible server."
  how-to/environment-variables.md: "The variables the SDK reads and their fallbacks."
  how-to/oci-models.md: "The three transports to OCI Generative AI and which one a model uses."
  how-to/oci-dac.md: "Call models hosted on an OCI Dedicated AI Cluster."
  how-to/litellm-gateway.md: "Route through a LiteLLM proxy in front of many providers."
  how-to/custom-tools.md: "Turn a Python function into a tool the model can call."
  how-to/persist-conversations.md: "Resume a conversation across runs with a checkpointer."
  how-to/custom-checkpointer.md: "Implement the checkpointer contract for your own store."
  how-to/evaluate-in-ci.md: "Fail the build when the agent gets worse."
  how-to/router-benchmark.md: "Measure how the router picks a multi-agent shape."
  how-to/deploy.md: "Serve an agent with AgentServer anywhere FastAPI runs."
  how-to/deploy-oci.md: "Put an AgentServer on Oracle Cloud Infrastructure from one values file."
  runner.md: "Run one agent's loop inside an NVIDIA OpenShell sandbox."
  how-to/coming-from-langgraph.md: "StateGraph, Send, the Functional API, checkpointers and interrupts, mapped across."
  how-to/coming-from-openai-agents.md: "Agents, tools, handoffs, guardrails, sessions and tracing, mapped across."
  how-to/coming-from-crewai.md: "Agents, tasks, crews, Flows, tools, memory and human input, mapped across."
  use-cases/index.md: "An approval by a person, RAG on Oracle Database 26ai, a sandbox for a coding agent and more."
---

# How-to guides

Each guide does one job end to end. For what the pieces are and how they fit, read the [concepts](../concepts/index.md); for runnable programs, browse the [examples](../notebooks/index.md).

Start here
{ .locus-eyebrow }

<div class="locus-feat" markdown>

- [Quickstart](quickstart.md)

    Install the SDK, run one complete agent and check the result.

- [Configure a model provider](configure-providers.md)

    Point the agent at OCI Generative AI, OpenAI, Anthropic or a server of your own.

- [Build a custom tool](custom-tools.md)

    Turn a Python function into a tool the model can call.

</div>

{{ locus_section }}

<div class="locus-onward" markdown>

What is an agent loop, a checkpointer, the control layer?
{ .locus-onward__ask }

[Open the concepts](../concepts/index.md){ .md-button }

</div>
