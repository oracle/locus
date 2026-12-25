<p align="center">
  <img src="https://raw.githubusercontent.com/oracle/locus/main/docs/img/og-card.png" alt="Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK · pip install locus-sdk · Built inside Oracle · github.com/oracle/locus" width="720">
</p>

<p align="center">
  <strong>Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK</strong> · the <code>locus-sdk</code> package<br>
  <em>Oracle Generative AI – Multi-Agent Locus SDK · Built inside Oracle · Open source (UPL-1.0)</em>
</p>

<h1 align="center">Multi-agent workflows built for production.</h1>

<p align="center">
  One <code>Agent</code> class, eight ways to combine agents, Oracle Cloud underneath.<br>
  Around the model, the agentic harness; around the code an agent writes, an OCI GenAI Sandbox in your tenancy.
</p>

<p align="center">
  <a href="https://pypi.org/project/locus-sdk/"><img src="https://img.shields.io/pypi/v/locus-sdk.svg?label=PyPI&color=blue" alt="PyPI version"></a>
  <a href="https://pypistats.org/packages/locus-sdk"><img src="https://img.shields.io/pypi/dm/locus-sdk.svg?label=downloads&color=blue" alt="Monthly downloads"></a>
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.14-blue.svg" alt="Python 3.11–3.14">
  <img src="https://img.shields.io/badge/License-UPL--1.0-green.svg" alt="License: UPL-1.0">
  <a href="https://github.com/oracle/locus/actions/workflows/ci.yml"><img src="https://github.com/oracle/locus/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

<p align="center">
  <a href="https://locusagents.ai/">Documentation</a> ·
  <a href="https://locusagents.ai/how-to/quickstart/">Quickstart</a> ·
  <a href="https://locusagents.ai/concepts/multi-agent/">Multi-agent shapes</a> ·
  <a href="https://locusagents.ai/how-to/oci-models/">OCI GenAI models</a> ·
  <a href="https://locusagents.ai/notebooks/">Notebooks</a> ·
  <a href="https://locusagents.ai/code/">Locus Code</a>
</p>

---

## Install

```bash
pip install "locus-sdk[oci,oracledb]"
export OCI_PROFILE=DEFAULT   # a profile in ~/.oci/config with Generative AI access
```

The SDK runs on Python 3.11 to 3.14. `[oci,oracledb]` is the Oracle stack; every other backend is an
extra of its own, listed on [Install extras](https://locusagents.ai/how-to/install-extras/).

## A first agent

```python
from locus import Agent, tool

ORDERS = {"ORD-7842": "delivered", "ORD-7843": "awaiting payment"}


@tool
def lookup_order(order_id: str) -> str:
    """Return the current status of an order."""
    return ORDERS.get(order_id, "no such order")


agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[lookup_order],
    system_prompt="Answer support questions using the order lookup.",
)
print(agent.run_sync("What happened to order ORD-7842?").text)
```

The model chooses the typed Python tool, the SDK runs it, and the answer says the order was
delivered. To run on another provider, change the model string to `openai:…`, `anthropic:…`,
`gemini:…` or `ollama:…`; the rest of the code stays the same.

No account yet? `python -m locus.rogue` runs with no API key and no server: an interactive
challenge in which a compromised model reaches for a dangerous tool, and the SDK refuses the call.

→ [Quickstart](https://locusagents.ai/how-to/quickstart/) ·
[Notebook 02 — Basic agent](https://locusagents.ai/notebooks/notebook_02_basic_agent/) ·
[Notebook 03 — Agent with tools](https://locusagents.ai/notebooks/notebook_03_agent_with_tools/)

---

## What it does

- **[The agentic harness](https://locusagents.ai/concepts/control-layer/).** Tools, memory, RAG,
  observability, guardrails. `admit()` in front of every consequential action, on a hash-chained
  audit trail.
- **[The coding harness, sandboxed](https://locusagents.ai/harness/).** Read, write, edit, search, a
  shell, on the host or inside an OCI GenAI Sandbox. Every call gated, every command recorded.
- **[Eight multi-agent shapes](https://locusagents.ai/concepts/multi-agent/).** Pipelines, fan-out,
  orchestrator, swarm, handoff, graphs, debate, A2A, each running the same `Agent`.
- **[Oracle Cloud, native](https://locusagents.ai/concepts/providers/oci/).** OCI Generative AI on
  day 0, Dedicated AI Clusters, Oracle Database 26ai for vectors, threads, memory.

---

## One `Agent`, every shape

Every shape runs the same `Agent`, emits the same events, and checkpoints to the same backends.
Pick the shape; the agents do not change.

```python
import asyncio

from locus.agent import Agent
from locus.agent.composition import SequentialPipeline

model = "oci:openai.gpt-oss-120b"
# query_metrics, search_logs, scale_up and rollback are @tool functions of yours.
diagnose = Agent(model=model, tools=[query_metrics, search_logs], system_prompt="Find what changed.")
mitigate = Agent(model=model, tools=[scale_up, rollback], system_prompt="Fix it, smallest step.")
brief = Agent(model=model, system_prompt="Report it in two sentences.")

war_room = SequentialPipeline(agents=[diagnose, mitigate, brief])
result = asyncio.run(war_room.run("checkout p99 hit 4.2s: fix and brief"))
print(result.final_output)
```

The whole program, with four stand-in tools, is
[`examples/war_room.py`](https://github.com/oracle/locus/blob/main/examples/war_room.py).

| Shape | What it is | Read |
|---|---|---|
| **Pipelines** | `SequentialPipeline`, `ParallelPipeline`, `LoopAgent`: chain, fan out, or revise until a reviewer clears | [Composition](https://locusagents.ai/concepts/multi-agent/composition/) |
| **Orchestrator and specialists** | One coordinator delegates to typed specialists with their own tools, and merges what comes back | [Orchestrator](https://locusagents.ai/concepts/multi-agent/orchestrator/) |
| **Swarm** | Peers with no supervisor claim tasks from a shared queue and write to a shared context, with a hard stop | [Swarm](https://locusagents.ai/concepts/multi-agent/swarm/) |
| **Handoff** | Tiered escalation with typed context: L1 to L2 to L3, nothing lost in between | [Handoff](https://locusagents.ai/concepts/multi-agent/handoff/) |
| **StateGraph and functional API** | Nodes, edges, reducers, `Send` fan-out, interrupts for a person, checkpointed state | [StateGraph](https://locusagents.ai/concepts/multi-agent/graph/) |
| **Debate and critic loops** | Two debaters and a judge, or a skeptical reviewer that rejects unproven claims before they ship | [Notebook 26](https://locusagents.ai/notebooks/notebook_26_debate_with_judge/) |
| **Cognitive router** | The router extracts a typed `GoalFrame` from the task, picks one of eight protocols and compiles it onto real agents | [Notebook 29](https://locusagents.ai/notebooks/notebook_29_cognitive_router/) |
| **Agent-to-agent (A2A)** | Agents in other processes as spec-compliant peers: expose yours, call theirs | [A2A](https://locusagents.ai/concepts/multi-agent/a2a/) |
| **DeepAgent** | Plan, explore, validate and report, with grounding | [DeepAgent](https://locusagents.ai/concepts/deepagent/) |

→ [Multi-agent overview](https://locusagents.ai/concepts/multi-agent/) ·
[Notebook 19 — Composition](https://locusagents.ai/notebooks/notebook_19_composition/) ·
[Notebook 22 — Orchestrator](https://locusagents.ai/notebooks/notebook_22_orchestrator_pattern/)

---

## Locus Code: describe the workflow, it builds the agents

Write the agents yourself with the SDK, or describe them to Locus Code, the coding agent built on
the SDK, in your terminal. Either way the result is the same: agents in your repository, on the
harness this page describes.

<p align="center">
  <picture>
    <source srcset="https://raw.githubusercontent.com/oracle/locus/main/docs/code/img/locus-code-animated.avif" type="image/avif">
    <img src="https://raw.githubusercontent.com/oracle/locus/main/docs/img/locus-code.gif" width="680" alt="A terminal session of Locus Code on a model in Oracle Cloud. It is asked to build an incident war room on the SDK in war_room.py: three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person. It reads the SDK, writes the file, asks before each command and each edit, and runs it. Its answer gives the root cause, the evidence of each specialist, and the rollback held for a person.">
  </picture>
</p>

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
cd your-project && locus
```

One command installs it on macOS and Linux; the download brings its own Python and Node.js. On
Windows the command is for PowerShell:

```powershell
irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
```

- **It codes with you.** It reads a codebase, edits files, runs commands, and asks before it
  changes anything: a file change shows its diff, a command shows its line.
- **It knows the SDK it runs on.** The SDK's guide and source are at hand, matched to the installed
  version. Ask for an agent and it builds one on the harness, then runs it.
- **It runs on your models.** OCI Generative AI with an Oracle Cloud profile, a hosted provider
  with a key, or an endpoint of your own, side by side.

→ [Locus Code](https://locusagents.ai/code/) · [Quickstart](https://locusagents.ai/code/quickstart/) ·
[Install](https://locusagents.ai/code/install/) ·
[Building agents on the SDK](https://locusagents.ai/code/building-agents/) ·
[Commands](https://locusagents.ai/code/commands/) ·
[Its README](https://github.com/oracle/locus/blob/main/locus-code/README.md)

---

## What are you building?

Each guide starts from the problem, draws how the pieces fit, and shows the shortest code that
solves it.

| You need | Guide |
|---|---|
| A person to approve refunds, deploys or access grants before they run | [Human-in-the-loop agents](https://locusagents.ai/use-cases/human-in-the-loop-agents/) |
| Several agents working together: pipelines, graphs, a coordinator, swarms | [Multi-agent workflows in Python](https://locusagents.ai/use-cases/multi-agent-workflows/) |
| Typed, validated objects from an agent instead of free text | [Structured output from AI agents](https://locusagents.ai/use-cases/structured-output-agents/) |
| Agents on Ollama, vLLM, LM Studio or llama.cpp, with no API key | [Agents on local models](https://locusagents.ai/use-cases/local-model-agents/) |
| Models from OpenAI, Google, xAI, Meta and Cohere through one OCI profile, no per-vendor keys | [AI agents on OCI Generative AI](https://locusagents.ai/use-cases/oci-generative-ai-agents/) |
| Answers from your own documents, on Oracle Database 26ai vector search | [RAG agents on Oracle Database 26ai](https://locusagents.ai/use-cases/rag-agents-oracle-26ai/) |
| Tools from MCP servers, or your tools published to other MCP clients | [MCP tools for Python agents](https://locusagents.ai/use-cases/mcp-tools-for-agents/) |
| Agents in other services or teams, called over the A2A protocol | [A2A agents in Python](https://locusagents.ai/use-cases/a2a-agents/) |
| A coding agent whose shell runs in a sandbox, with risky commands held | [A sandbox for AI coding agents](https://locusagents.ai/use-cases/coding-agent-sandbox/) |
| To block dangerous tools, redact PII and filter answers | [Guardrails for AI agents](https://locusagents.ai/use-cases/guardrails-for-ai-agents/) |
| Budgets that stop a run, and a spend limit on refunds and purchases | [Control AI agent costs](https://locusagents.ai/use-cases/agent-cost-control/) |
| Traces of every model and tool call in the dashboards you already run | [Agent observability with OpenTelemetry](https://locusagents.ai/use-cases/agent-observability-opentelemetry/) |
| An agent that remembers each user across conversations | [AI agents with long-term memory](https://locusagents.ai/use-cases/agent-memory/) |
| Runs that survive a crash or a redeploy and pick up where they stopped | [Durable agents](https://locusagents.ai/use-cases/durable-agents/) |
| Offline unit tests, attacks on your gates, and evals that fail the build | [Testing AI agents](https://locusagents.ai/use-cases/testing-ai-agents/) |
| A chat UI on the Vercel AI SDK or AG-UI, streaming from a Python agent | [Connect an agent to a web UI](https://locusagents.ai/use-cases/agent-web-ui/) |
| An agent served over HTTP, on Kubernetes, serverless or OCI | [Deploy AI agents to production](https://locusagents.ai/use-cases/deploy-ai-agents/) |

---

## Oracle Cloud, native

OCI Generative AI and Oracle Database are part of the runtime: the same `Agent`, the same events,
the same code on each. The model string says where a model runs:

| Model string | Runs on |
|---|---|
| `oci:openai.gpt-oss-120b` | OCI Generative AI, through its OpenAI-compatible endpoint |
| `oci:google.gemini-2.5-pro` | The same endpoint, another model family |
| `oci:cohere.command-a-03-2025` | OCI Generative AI through the OCI SDK; the id picks the transport |
| `oci:ocid1.generativeaiendpoint.oc1…` | Your own Dedicated AI Cluster endpoint |
| `openai:…` · `anthropic:…` · `gemini:…` · `ollama:…` | The provider the prefix names, with its own key or a local server |

A model OCI adds is a new string, with no SDK release needed (day 0). Authentication comes from an
OCI profile, a session token, or instance and resource principals. The Responses transport is
opt-in through `OCIResponsesModel`.

| In your tenancy | What the SDK gives you |
|---|---|
| **Oracle Database 26ai, for RAG** | `OracleVectorStore` on native `VECTOR` columns with HNSW and IVF indexes and hybrid search; `OracleInDBChunker` and `OracleInDBEmbeddings`, so text never leaves the database |
| **Oracle Database 26ai, for state** | `oracle_checkpointer` for durable threads, `OracleCheckpointSaver` for versioned history and time travel, `OracleStore` and Oracle agent memory for memory across threads |
| **OCI GenAI Sandboxes** | `OCISandboxBackend` runs the coding harness in an isolated, expiring Linux workspace: an agent's commands and file edits never touch the host |
| **OCI Object Storage** | `OCIBucketBackend` keeps checkpoints in a bucket |
| **OCI tools** | `use_oci()` and `describe_oci()` put the OCI control plane behind tools, so an agent can list and inspect your tenancy; `create_use_oci_tool()` names the operations it may also run |

An agent that answers from your own documents, on Oracle Database 26ai vector search:

```python
import os

from locus.agent import Agent
from locus.rag import OCIEmbeddings, OracleVectorStore, RAGRetriever

EMBEDDING_MODEL = "cohere.embed-v4.0"
EMBEDDING_DIMENSION = 1536

retriever = RAGRetriever(
    embedder=OCIEmbeddings(model_id=EMBEDDING_MODEL),
    store=OracleVectorStore(
        table_name="runbooks",
        dimension=EMBEDDING_DIMENSION,
        dsn=os.environ["ORACLE_DSN"],
        user=os.environ["ORACLE_USER"],
        password=os.environ["ORACLE_PASSWORD"],
        wallet_location=os.environ["ORACLE_WALLET"],
    ),
)
agent = Agent(model="oci:openai.gpt-oss-120b", tools=[retriever.as_tool()])
```

→ [OCI GenAI models](https://locusagents.ai/how-to/oci-models/) ·
[Dedicated AI Clusters](https://locusagents.ai/how-to/oci-dac/) ·
[Oracle Database 26ai](https://locusagents.ai/concepts/oracle-26ai/) ·
[OCI GenAI Sandboxes](https://locusagents.ai/harness/oci-sandbox/) ·
[Every provider](https://locusagents.ai/how-to/configure-providers/)

---

## The harness

What surrounds the model on every run:

- **[The coding harness](https://locusagents.ai/harness/).** The tools a coding agent works with
  (read, write, edit, grep, a shell), written once against a workspace protocol. They run unchanged
  on the host, in an [OCI GenAI Sandbox](https://locusagents.ai/harness/oci-sandbox/) or in
  [NVIDIA OpenShell](https://locusagents.ai/harness/openshell/); one `wrap` gates every call.
- **[Tools and MCP](https://locusagents.ai/concepts/tools/).** `@tool` on any function, with
  arguments coerced to the declared types. `MCPClient` consumes Model Context Protocol (MCP)
  servers; `LocusMCPServer` exposes your tools as one.
- **[Memory](https://locusagents.ai/concepts/memory/).** Checkpoints on Oracle Database 26ai, OCI
  Object Storage, PostgreSQL, MySQL, Redis, OpenSearch, S3-compatible stores, HTTP, a local file or
  in memory; long-term memory across threads.
- **[RAG](https://locusagents.ai/concepts/rag/).** Twelve vector stores, with one `hybrid=True`
  switch where the store blends vector and lexical relevance; embeddings, rerankers and
  `retriever.as_tool()`.
- **[Grounded reasoning](https://locusagents.ai/concepts/gsar/).** Every claim is checked against
  typed evidence as grounded, ungrounded, contradicted or complementary; below the threshold the
  agent regenerates, replans or abstains.
- **[Guardrails](https://locusagents.ai/concepts/safety/) and
  [the admission gate](https://locusagents.ai/concepts/control-layer/).** Input, output and
  tool-call guardrails, and `admit()`: allow, hold for a person, or deny, on a hash-chained audit
  trail.
- **[Observability and streaming](https://locusagents.ai/concepts/observability/).** Typed events
  from every layer through one `run_context()`, Server-Sent Events, token streaming and an
  OpenTelemetry hook.
- **[Server](https://locusagents.ai/concepts/server/) and
  [deploy](https://locusagents.ai/how-to/deploy/).** `locus serve` and `AgentServer` put an agent
  behind HTTP with bearer auth and threads; the repository ships a multi-stage `Dockerfile`.
- **[Skills](https://locusagents.ai/concepts/skills/),
  [playbooks](https://locusagents.ai/concepts/playbooks/),
  [evaluation](https://locusagents.ai/concepts/evaluation/) and
  [testing](https://locusagents.ai/concepts/testing/).** Skills disclosed step by step, enforced
  playbooks, regression suites, and model doubles for deterministic tests with no API key.
- **[Model providers](https://locusagents.ai/how-to/configure-providers/).** `oci:`, `openai:` and
  `anthropic:` are native; `gemini:`, `openrouter:`, `together:`, `groq:`, `ollama:`, `vllm:` and
  more are OpenAI-compatible routes, with failover chains and credential pooling.

A coding agent in an OCI GenAI Sandbox is one backend away from the same harness that runs on your
laptop. Here every shell command waits for a person, and file reads and writes go through:

```python
from locus.agent import Agent
from locus.control import ControlPolicy, gate_tool
from locus.harness import OCISandboxBackend, build_harness

PROJECT = "ocid1.generativeaiproject.oc1..."  # a project with sandboxes enabled

backend = OCISandboxBackend.create(PROJECT, expiration="PT1H")
policy = ControlPolicy(
    require_verification_score=0.0,
    require_human_for=frozenset({"workspace.exec"}),
)
harness = build_harness(
    backend,
    wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec),
)
agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=harness.tools,
    system_prompt=harness.prompt_fragment,
)
try:
    print(agent.run_sync("Add pytest tests for calc/ and run them.").text)
finally:
    backend.close()  # the sandbox is stopped and deleted
```

A prompt rule is advisory; the gate is structural. It wraps the tool, so a side-effecting call
runs only after it clears a `ControlPolicy` you wrote, whatever the model asks for.
`governed_agent` builds an agent with the guardrails and the audit trail already on:

```python
from locus.control import governed_agent

agent = governed_agent(model="oci:openai.gpt-oss-120b", tools=[lookup_order, refund_order])
print(agent.run_sync("Refund order ORD-7842 if the return was received.").text)
assert agent.audit_trail.verify()  # the hash chain is intact
```

→ [How the admission gate works](https://locusagents.ai/concepts/control-layer/) ·
[First controlled action](https://locusagents.ai/how-to/first-controlled-action/) ·
[Notebook 71 — Payment refund gate](https://locusagents.ai/notebooks/notebook_71_payment_refund_gate/)

---

## A thin runtime, measured

With the model replaced by a scripted double, what is left is the framework.
The same three operations in eight frameworks, each in its own environment:

| framework | version | cold import | one model turn | tool call + turn |
| --- | --- | ---: | ---: | ---: |
| **Locus** | 6.13.0 | **202 ms** | **0.27 ms** | 0.76 ms |
| Anthropic SDK tool runner | 2.25.0 | 1550 ms | 0.34 ms | **0.69 ms** |
| LangGraph | 1.3.6 | 535 ms | 0.86 ms | 2.34 ms |
| OpenAI Agents SDK | 0.30.0 | 517 ms | 0.98 ms | 2.45 ms |
| Google ADK | 2.17.1 | 384 ms | 1.27 ms | 2.55 ms |
| PydanticAI | 2.84.0 | 460 ms | 2.30 ms | 4.14 ms |
| CrewAI | 1.15.54 | 748 ms | 7.48 ms | 10.3 ms |
| Claude Agent SDK | 0.2.205 | 448 ms | 217 ms | 239 ms |

Measured on 25 December 2026: CPython 3.12.12, macOS arm64, the median of three runs.
The Claude Agent SDK runs its loop in a separate process that each run
starts; with a session kept open, a model turn takes 4.03 ms.

Measured by this project, so check it: `python benchmarks/compare/run.py`
reruns all eight on the newest release of each. The method and what the
table does not show are in
[`benchmarks/`](https://github.com/oracle/locus/blob/main/benchmarks/README.md#against-other-frameworks).

---

## Notebooks

Runnable examples in [`examples/`](https://github.com/oracle/locus/tree/main/examples), numbered in
reading order:

| Notebooks | Subject |
|---|---|
| 01–11 | Start here |
| 12–32 | Multi-agent shapes |
| 33–45 | Oracle Cloud and Database 26ai |
| 46–59 | The harness |
| 60–67 | Observability, streaming, serving |
| 68–76 | Control layer and security |
| 77–80 | Real-world workflows |
| 81 | Benchmarks |

They run against OCI Generative AI with an OCI profile, or the bundled mock model without one.

```bash
git clone https://github.com/oracle/locus.git
cd locus && pip install -e ".[oci,oracledb]"

python examples/notebook_02_basic_agent.py           # a first agent
python examples/notebook_19_composition.py           # pipelines
python examples/notebook_38_oracle_26ai_rag.py       # RAG on Oracle Database 26ai
```

To run them in the browser with nothing installed,
[open the repository in GitHub Codespaces](https://codespaces.new/oracle/locus): the container
defaults the examples to the mock model.

→ [Notebooks](https://locusagents.ai/notebooks/)

---

## Build it with Codex

[OpenAI Codex](https://developers.openai.com/codex) builds on the SDK. The repository ships a Codex
skill, [`.agents/skills/locus/`](https://github.com/oracle/locus/tree/main/.agents/skills/locus),
that teaches it the SDK, and `locus codex` puts the skill where Codex looks:

```bash
pip install "locus-sdk[oci]"
locus codex run "Build a support agent with an order lookup and a gated refund tool, with tests"
```

- **As a plugin, once for every project on the machine.** `codex plugin marketplace add oracle/locus`,
  then `codex plugin add locus-sdk@oracle-locus`. In a new Codex session, name the skill in the
  task with `$locus-sdk:locus`.
- **On Oracle Cloud.** [`examples/codex-on-oci/`](https://github.com/oracle/locus/tree/main/examples/codex-on-oci)
  is a loopback gateway that signs Codex's calls with your OCI profile, so neither Codex nor the
  agent it builds needs an account outside Oracle Cloud.
- **Tried before a release.** [`codex/scenarios/`](https://github.com/oracle/locus/tree/main/codex/scenarios)
  is a series of tasks Codex builds from the skill alone, each with an automatic check.

→ [Build it with Codex](https://locusagents.ai/how-to/codex/)

---

## Documentation

The site, [locusagents.ai](https://locusagents.ai/), is grouped the way this list is:

- **[Concepts](https://locusagents.ai/concepts/).** What each part of the SDK is and what it
  guarantees: [the agent loop](https://locusagents.ai/concepts/agent-loop/),
  [multi-agent shapes](https://locusagents.ai/concepts/multi-agent/),
  [Oracle Cloud](https://locusagents.ai/concepts/providers/oci/),
  [tools](https://locusagents.ai/concepts/tools/),
  [the coding harness](https://locusagents.ai/harness/),
  [memory](https://locusagents.ai/concepts/memory/) and [RAG](https://locusagents.ai/concepts/rag/),
  [the control layer](https://locusagents.ai/concepts/control-layer/)
- **[How-to](https://locusagents.ai/how-to/).** One task per guide:
  [quickstart](https://locusagents.ai/how-to/quickstart/),
  [OCI GenAI models](https://locusagents.ai/how-to/oci-models/),
  [configure a provider](https://locusagents.ai/how-to/configure-providers/),
  [install extras](https://locusagents.ai/how-to/install-extras/),
  [deploy](https://locusagents.ai/how-to/deploy/),
  [use cases](https://locusagents.ai/use-cases/)
- **[Notebooks](https://locusagents.ai/notebooks/).** Every example with a diagram, the key lines
  and the output
- **[API reference](https://locusagents.ai/api/).** Classes and functions, generated from the source
- **[Locus Code](https://locusagents.ai/code/).** The coding agent:
  [install](https://locusagents.ai/code/install/),
  [connect a model](https://locusagents.ai/code/connect/),
  [guides](https://locusagents.ai/code/guides/),
  [reference](https://locusagents.ai/code/reference/)

---

## Contributing

```bash
git clone https://github.com/oracle/locus.git
cd locus && pip install -e ".[dev,sdk]"
hatch run check        # ruff format-check, ruff lint, mypy, unit tests under the coverage gate
hatch run test         # unit tests on the active Python (CI runs them on 3.11–3.14)
pre-commit install
```

- **How to contribute.** [CONTRIBUTING.md](https://github.com/oracle/locus/blob/main/CONTRIBUTING.md).
  Contributions need the [Oracle Contributor Agreement](https://oca.opensource.oracle.com); every
  pull request runs format, lint, mypy, unit tests and the OCA check.
- **Questions and ideas.** [GitHub Discussions](https://github.com/oracle/locus/discussions).
- **Bugs.** [GitHub Issues](https://github.com/oracle/locus/issues). Issues labelled
  [`good first issue`](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
  each carry a brief for a first contribution.
- **What changed and what is next.** The [release notes](https://locusagents.ai/release-notes/)
  and the [`roadmap` label](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap)
  on the issue tracker.
- **Security.** Please consult the [security guide](https://github.com/oracle/locus/blob/main/SECURITY.md)
  for vulnerability disclosure.

<details>
<summary>Repository layout</summary>

```text
src/locus/
├── agent/          Agent runtime, config, Sequential / Parallel / Loop pipelines
├── multiagent/     Orchestrator, Swarm, Handoff, StateGraph, Functional
├── router/         Cognitive router — GoalFrame, ProtocolRegistry, PolicyGate, CognitiveCompiler
├── a2a/            Cross-process Agent-to-Agent protocol
├── deepagent/      create_deepagent + create_research_workflow + node primitives
├── core/           AgentState, Message, events, termination algebra, Send
├── models/         Provider registry + OCI GenAI (V1 / SDK / Responses), OpenAI, Anthropic
├── memory/         BaseCheckpointer + backends (Oracle 26ai, OCI Object Storage, …), stores, memory managers
├── rag/            Embeddings + 12 vector stores (Oracle 26ai, …) + rerankers + loaders + chunkers
├── tools/          @tool decorator, registry, builtins, executors, OCI tools
├── harness/        Coding harness: workspace tools over LocalBackend, OCISandboxBackend, OpenShellBackend; build_harness(wrap=…)
├── reasoning/      Reflexion, Grounding, Causal, GSAR
├── control/        Admission gate, policy, audit trail, grounded findings, verification
├── decision/       Typed decisions (choice, yes/no, score) with probabilities
├── hooks/          Logging, telemetry, retry, guardrails, steering
├── observability/  EventBus, run_context, agent yield bridge, EV_* constants
├── skills/         AgentSkills.io filesystem-first capability disclosure
├── playbooks/      Declarative step plans + PlaybookEnforcer
├── providers/      Multi-modal: web search, web fetch, image, speech
├── server/         FastAPI AgentServer with thread persistence
├── evaluation/     EvalCase + EvalRunner + EvalReport
├── integrations/   MCP (client + server)
├── durable/        Durable execution for agent runs (Temporal, DBOS)
├── streaming/      Stream handlers: console, SSE, structured
├── voice/          Realtime speech-to-speech sessions; tool calls go through the gate
├── runner/         Box runner (`python -m locus.runner`): one agent's loop in an NVIDIA OpenShell sandbox
├── cli.py          The `locus` command line: run, resume, approvals, audit verify, serve
├── testing.py      Model doubles (ScriptedModel, FunctionModel) and AgentTestClient
└── rogue/          The rogue-agent challenge (`python -m locus.rogue`)
```

[`locus-code/`](https://github.com/oracle/locus/tree/main/locus-code) holds Locus Code. The docs
site lives in [`docs/`](https://github.com/oracle/locus/tree/main/docs) (`mkdocs.yml`, theme in
`overrides/`, build hooks in `hooks/`) and publishes to [locusagents.ai](https://locusagents.ai/).

</details>

---

## GSAR reference

The SDK's GSAR layer is based on the method described in F. A. Kamelhar,
[GSAR: Typed Grounding for Hallucination Detection and Recovery in Multi-Agent LLMs](https://arxiv.org/abs/2604.23366)
([PDF](https://arxiv.org/pdf/2604.23366)), arXiv:2604.23366, 2026. The paper is separate from this
project; if you use the method, cite it directly:

```bibtex
@article{kamelhar2026gsar,
  author  = {Kamelhar, Federico A.},
  title   = {GSAR: Typed Grounding for Hallucination Detection and Recovery in Multi-Agent LLMs},
  journal = {arXiv preprint arXiv:2604.23366},
  year    = {2026},
  url     = {https://arxiv.org/abs/2604.23366},
}
```

---

## License

Copyright (c) 2025, 2026 Oracle and/or its affiliates.

Released under the **Universal Permissive License v1.0** — see [LICENSE](https://github.com/oracle/locus/blob/main/LICENSE) and
[THIRD_PARTY_LICENSES.txt](https://github.com/oracle/locus/blob/main/THIRD_PARTY_LICENSES.txt). Releases `1.0.0` – `2.28.0` were
published as `tulip-agents` under the Apache License 2.0 while the project was developed
outside Oracle; that distribution is retired. See
[PROVENANCE.md](https://github.com/oracle/locus/blob/main/PROVENANCE.md).
