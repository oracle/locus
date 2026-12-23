---
description: "Every capability of the Locus agent SDK in one table: multi-agent shapes, tools, memory, RAG, guardrails, observability, providers and where each is documented."
---

# Capabilities

Everything the SDK ships, what it
does, and where to find it.

## Status at a glance

| Capability group | Status | Execution mode and requirements | Important limitation |
|---|---|---|---|
| Agent loop, tools, control policy, events | Supported | Core install; provider required only for model calls | Controls apply only where configured and wired |
| OCI Generative AI, OpenAI, Anthropic, OpenRouter, and Together.ai model access | Supported | Live; provider extra and credential required | OpenRouter and Together.ai use the OpenAI-compatible transport; model capabilities vary |
| Checkpointer and vector-store adapters | Supported interfaces | Live infrastructure for non-memory backends; matching extra/config required | Operate and test the backing service yourself |
| Published research and evaluation artifacts | Research-only | See each research page | Some source datasets and evaluated model artifacts are not publicly available |

<dl class="locus-facts" markdown="block">
<div markdown="block"><dt>This build</dt><dd markdown="span">`locus-sdk` {{ locus_sdk_version }}</dd></div>
<div markdown="block"><dt>Python</dt><dd>3.11–3.14</dd></div>
<div markdown="block"><dt>Status labels</dt><dd markdown="span">Defined in the [compatibility policy](compatibility.md), with upgrade guidance</dd></div>
</dl>

One chain carries a claim from a tool's output to the action it justifies. `ground_finding()` grounds the result with GSAR and
withholds a below-threshold one as an `Abstention`; `verify()` challenges the
`Evidence` that proceeds; `admit()` weighs the proposed action against the
finding, the verdict and the `ControlPolicy` — allow, hold or deny — and
records each decision on the `AuditTrail` passed to it.

{{ locus_diagram trust-chain }}

!!! sdk-distinctive "Distinctive to the SDK"
    - **The control runtime — let an agent act, on your terms.** A
      side-effecting action (a refund, a production deploy, a GDPR deletion)
      runs only after it clears a `ControlPolicy` you write: `approve()`
      weighs it, `admit()` runs it only on an allow, or on a hold a named
      person approves (`approved_by=`), and a supplied
      `AuditTrail` records each decision (each entry is chained to
      the one before it — editing any record breaks `verify()`). Policy →
      approval → admission → audit, enforced in code, not convention.
    - **Eight native multi-agent shapes** — Composition
      (Sequential / Parallel / Loop), Orchestrator + Specialists, Swarm,
      Handoff, StateGraph, and cross-process A2A — plus the Functional API
      (`@task` / `@entrypoint`) and DeepAgent (a research factory built on
      top).
      Use them directly, or reach for them from the loop as tools.
    - **In-process observability** — opt-in `EventBus` with agent yield
      bridge. One `run_context()` streams {{ locus_event_count }} canonical events from every
      layer (agent, multi-agent, RAG, memory, A2A). Zero allocations
      when unused.
    - **Reasoning loop nodes** — Reflexion, Grounding, Causal as first-class
      Think → Execute → **Reflect** → Think nodes, not bolted-on libraries.
    - **GSAR** — typed-grounding safety layer from
      [arXiv:2604.23366 (2026)](https://arxiv.org/abs/2604.23366):
      four-way claim partition (grounded / ungrounded / contradicted /
      complementary) + tiered replanning decisions. A claim graded by
      `ground_finding()` becomes a typed `Evidence` only above the threshold,
      else it **abstains**, and
      `verify()` challenges it before it drives an action.
    - **Termination algebra** — `MaxIterations(10) | TextMention("DONE") & ConfidenceMet(0.9)` is real Python (`__or__` / `__and__` overloads). Greppable, unit-testable, serialisable.
    - **Idempotent tools** — `@tool(idempotent=True)` dedupes identical
      `(name, args)` calls inside the documented run/checkpoint scope. External
      systems still need stable idempotency keys for crash recovery.
    - **OCI Generative AI, OpenAI, Anthropic, and compatible providers** —
      OCI Generative AI (V1, SDK and Responses transports), OpenAI and
      Anthropic as native transports, plus
      hosted and self-hosted OpenAI-compatible endpoints (OpenRouter,
      Together.ai and more) auto-routed by model prefix. One
      `get_model()` call, any provider.

## Agent core

| Feature | What it does | Surface |
|---|---|---|
| **Agent** + `AgentConfig` + `AgentResult` | The Think → Execute → Reflect → Terminate loop | `locus.agent` · [The Agent](concepts/agent.md) · [Agent loop](concepts/agent-loop.md) |
| **Termination algebra** | Stop conditions compose with `&` and <code>&#124;</code> into one Python expression — a refund run ends once `ToolCalled("issue_refund") & ConfidenceMet(0.9)` holds, on `TextMention("ESCALATE")`, or at `MaxIterations(10)` | `locus.core.termination` · [Termination](concepts/termination.md) |
| **Idempotent tools** | `@tool(idempotent=True)` reuses results for identical calls in the documented run/checkpoint scope | `locus.tools.decorator` · [Idempotency](concepts/idempotency.md) |
| **Reflexion** | Self-evaluation node in the ReAct cycle; rewrites the next turn when the last one was wrong | `Agent(reflexion=True)` · [Reasoning](concepts/reasoning.md) |
| **Grounding** | LLM-as-judge claim verification against tool results; below-threshold triggers replanning | `Agent(grounding=True)` · [Reasoning](concepts/reasoning.md) |
| **Causal chains** | Cause-effect graph builder with cycle/contradiction detection | `locus.reasoning.causal.CausalChain` · [Reasoning](concepts/reasoning.md) |
| **GSAR** | Typed-grounding safety layer ([arXiv:2604.23366 (2026)](https://arxiv.org/abs/2604.23366)) — four-way claim partition + tiered replanning | `Agent(gsar=GSARConfig(...))` · [GSAR](concepts/gsar.md) |
| **Cancel** | Thread-safe abort during a run; emits `TerminateEvent` with reason | `agent.cancel()` · [Agent loop](concepts/agent-loop.md) |
| **Interrupts (HITL)** | Pause via `InterruptEvent`; resume with `agent.resume(...)` | `locus.core.interrupt` · [Interrupts](concepts/interrupts.md) |
| **Structured output** | Pass `output_schema=` (Pydantic), final answer is parsed into a typed instance | `locus.agent.config`, `locus.core.structured` · [Structured output](concepts/structured-output.md) |
| **Hooks** | before/after × invocation × tool × model lifecycle observation + steering | `locus.hooks.provider` · [Hooks](concepts/hooks.md) |
| **Plugins** | Bundle hooks + tools as one drop-in unit | `locus.hooks.plugin` · [Hooks](concepts/hooks.md) |
| **DeepAgent** | `create_deepagent(...)` builds a deep-research agent in one call, with planning, reflexion and grounding, and it stays a plain `Agent` you can extend | `locus.deepagent` · [DeepAgent](concepts/deepagent.md) |
| **State** | `AgentState` holds everything a run has seen: messages, tool calls and results, confidence and metadata, typed and serialisable | `locus.core.state` · [State](concepts/state.md) |
| **Prompts** | What the model sees on each iteration, what belongs in the system prompt, and prompt caching | [Prompts](concepts/prompts.md) |
| **Errors** | Every class in `locus.core.errors` subclasses `LocusError` and carries a stable `kind`, so one handler routes them | `locus.core.errors` · [Errors](concepts/errors.md) |
| **Typed decisions** | Ask a model a question with a fixed list of answers and get a probability for every answer from one forward pass | `locus.decision` · [Typed decisions](decision.md) |
| **Test doubles** | `ScriptedModel` and `FunctionModel` script the model's replies and `AgentTestClient` asserts on what the agent did, so unit tests run offline | `locus.testing` · [Testing agents](concepts/testing.md) |

## Multi-agent — operational shapes

Every pattern maps to a real workflow across domains — payments, infra,
support, data, security. The shape *is* the discipline: who runs in
parallel and who hands off. No shape gates whether a refund clears, a host
is isolated, or a record is deleted — route that side effect through
`admit()`.

{{ locus_diagram orchestrator }}

| Shape | Maps to | Surface |
|---|---|---|
| **Composition** | Payments: sequential fraud-check → risk-score → settle; parallel enrichment fan-out over a transaction's signals | `locus.agent.composition` · [Composition](concepts/multi-agent/composition.md) |
| **Orchestrator** | Security: one coordinator dispatches the triage, forensics and containment specialists it picks, in parallel, then correlates their findings | `locus.multiagent.orchestrator` · [Orchestrator](concepts/multi-agent/orchestrator.md) |
| **Swarm** | Data & privacy: peers claim the tasks of a GDPR deletion from a shared queue and post their findings to a shared context | `locus.multiagent.swarm` · [Swarm](concepts/multi-agent/swarm.md) |
| **Handoff** | Customer support: tier-1 hands the ticket + full history to tier-2, with context preserved | `locus.multiagent.handoff` · [Handoff](concepts/multi-agent/handoff.md) |
| **StateGraph** | Infra: re-run a DB migration until the schema is healthy, conditional rollback edges | `locus.multiagent.graph` · [StateGraph](concepts/multi-agent/graph.md) |
| **Functional API** | Cloud: map a config audit over N instances, reduce to one posture verdict | `locus.multiagent.functional` · [Functional](concepts/multi-agent/functional.md) |
| **A2A** | Cross-process handoff to a remote payouts, IR, or threat-intel service | `locus.a2a` · [A2A](concepts/multi-agent/a2a.md) |
| **Cognitive router** | The model fills in a typed goal frame, and the router picks the shape and compiles the graph deterministically | `locus.router` · [Benchmark the router](how-to/router-benchmark.md) |

[Multi-agent shapes](concepts/multi-agent.md) compares the shapes and helps you choose one. [Production-readiness](concepts/multi-agent/production.md) lists what a multi-agent workflow needs before it serves real traffic: typed outputs, idempotent tools, durable memory, grounding, streaming, observability and guardrails.

```python
# Orchestrator over fraud-check, risk-score and settlement: the desk's model
# picks which run, the picked ones run in parallel, then the desk correlates
# and summarizes. Specialists never see each other's work, and their tool
# calls are not executed — send the refund itself through admit().
from locus.models import get_model
from locus.multiagent import Orchestrator, Specialist

model = get_model("{{ locus_example_model }}")
settlement = Specialist(
    name="settlement",
    specialist_type="settlement",
    description="Recommends how to settle a dispute.",
    system_prompt="Recommend a settlement, citing the evidence in the task.",
    model=model,
)
desk = Orchestrator(model=model)
desk.register_specialists([fraud_check, risk_score, settlement])
result = await desk.execute("Recommend how to resolve the duplicate charge on order 8842.")
```

## Control — grounding, gating, audit

One chain — grounding, gating, audit — applies to any domain: a claim graded by `ground_finding()` becomes evidence only when it clears the GSAR threshold, a side effect routed through `admit()` runs only on an allow decision or on a hold a named person approves, and `admit()` records every decision it makes (allowed, held or denied) on the trail you pass.

What it cannot do is gate a side effect that never passes through it, or classify your actions for you — an action left labelled `environment="staging"` never matches a policy that holds production, so see [Guarantees and boundaries](why-locus.md).

{{ locus_diagram grounded-findings }}

| Feature | What it does | Surface |
|---|---|---|
| **Grounded findings** | `ground_finding` returns a typed `Evidence` only when the claim clears the GSAR threshold — else an `Abstention`. Build findings through it, not by constructing `Evidence` directly. | `ground_finding` · [GSAR](concepts/gsar.md) |
| **Verification** | An independent skeptic challenges a finding's evidence and rescores confidence | `verify(finding) -> VerificationResult` · [The control layer](concepts/control-layer.md) |
| **Policy + approval** | Weigh an action against evidence, verification, and a `ControlPolicy` → allow / hold / deny (`allow` / `require_human` / `deny` in the API) | `approve(action, policy=…)` · [The control layer](concepts/control-layer.md) |
| **Admission gate** | Run a side-effecting action only if it clears the chain; `admit(trail=...)` records the decision to the audit trail you pass; else raises `AdmissionError` | `admit(...)` · [The control layer](concepts/control-layer.md) |
| **Audit trail** | Hash-chained, tamper-evident record of every entry written to it, including each decision `admit(trail=...)` makes; exports JSONL for a SIEM | `AuditTrail` · [Observability](concepts/observability.md) |
| **Cloud posture (read-only)** | Spec-driven OCI auditing — `describe_oci` introspects the OCI SDK; `use_oci` runs read-only calls, writes refused by default | `locus.tools.oci` (`describe_oci`, `use_oci`) · [OCI tools](concepts/oci-tools.md) · [API](api/tools.md#oci-tools) |
| **Governed agent** | An `Agent` with grounding + guardrails + audit trail on by default | `governed_agent(...)` · [The control layer](concepts/control-layer.md) |
| **Policy as a file** | `ControlPolicy.load(...)` reads the policy from YAML or JSON, `PolicyWatcher` re-reads it when the file changes, and `locus policy lint` and `locus policy explain` check it before it ships | `locus.control` · [Writing a policy that holds](concepts/policy-authoring.md) |
| **Tool-call judge** | `ToolCallJudge` weighs the arguments of a proposed tool call against the intent and the per-tool guidance you write | `locus.control` · [Guidance for the judge](concepts/policy-authoring.md#guidance-for-the-judge) |

[First controlled action](how-to/first-controlled-action.md) runs a refund example that needs no credentials and shows all three admission outcomes with their audit record.

```python
# A finding only exists above the GSAR bar — else it abstains. ground_finding never
# returns an ungrounded Evidence.
from locus.control import ground_finding, Severity, is_finding

result = ground_finding(
    title="Expired TLS certificate on 192.0.2.10:443",
    description="Certificate expired 3 days ago; clients see TLS errors.",
    severity=Severity.HIGH, asset="192.0.2.10:443",
    remediation="Renew and redeploy the certificate.",
    partition=partition,  # GSAR claim partition from tool evidence
)
if is_finding(result):
    print("SHIPPED", result.title, result.gsar_score)
else:
    print("ABSTAINED", result.decision, "—", result.reason)
```

```python
# The action chain: policy → admission gate → audit trail.
# The refund runs only if the policy allows; production → hold (require_human).
from locus.control import Action, AdmissionError, AuditTrail, ControlPolicy, admit

policy = ControlPolicy()        # conservative defaults: production → human
trail = AuditTrail()
refund = Action(
    name="refund", asset="cust:4821",
    blast_radius=1, kind="payment", environment="production",
)
try:
    await admit(refund, lambda: issue_refund("cust:4821"), policy=policy, trail=trail)
except AdmissionError as e:
    print(e.decision.outcome)   # "require_human": the refund did not run
```

## OCI tenancies

| Feature | What it does | Surface |
|---|---|---|
| **`Tenancy`** | Names one OCI tenancy and how to sign for it; `tenancy.model()`, `tenancy.embedder()` and `tenancy.client()` build resources bound to it | `locus.tenancy` · [Multi-tenancy on OCI](concepts/tenancy.md) |
| `TenancyRegistry` | The tenancies a process may work in, registered in code or read from a file with `TenancyRegistry.from_file(...)` | `locus.tenancy` · [Multi-tenancy on OCI](concepts/tenancy.md#keep-the-registry-in-a-file) |
| `across_tenancies()` | Runs an async function once per tenancy, each call inside its own tenancy | `locus.tenancy` · [Multi-tenancy on OCI](concepts/tenancy.md#run-the-same-work-across-tenancies) |
| Tenant isolation guard | Inside `across_tenancies()` or `with tenancy.active():`, a resource of another tenancy refuses to run and raises `TenancyMismatchError` | `locus.tenancy` · [Multi-tenancy on OCI](concepts/tenancy.md#tenant-isolation-the-guard) |

## The coding harness

| Feature | What it does | Surface |
|---|---|---|
| **Harness tools** | `build_harness(...)` gives a coding agent read, write, edit, search and shell tools, written once against a workspace protocol | `locus.harness` · [The coding harness](harness.md) |
| Sandbox backends | The host, an in-memory workspace, any host over SSH, OCI Container Instances, E2B and Daytona, each chosen by name with `open_sandbox(SandboxSpec(backend=...))` | `locus.harness` · [Sandbox backends](harness/backends.md) |
| OCI GenAI Sandboxes | `OCISandboxBackend` runs the tools in a managed, temporary Linux workspace in your OCI tenancy | `locus.harness` · [OCI GenAI Sandboxes](harness/oci-sandbox.md) |
| NVIDIA OpenShell | `OpenShellBackend` runs the tools in a container that a gateway starts and confines | `locus.harness` · [NVIDIA OpenShell](harness/openshell.md) |
| Box runner | `locus-runner` runs one agent's loop inside an OpenShell sandbox for one run, started and supervised by a gateway | `locus.runner` · [The box runner](runner.md) |

## Command line and deployment

| Feature | What it does | Surface |
|---|---|---|
| **`locus` command** | Runs, resumes and serves an agent from the shell, and works with approvals, policies, evaluations, A2A cards and MCP servers | `locus.cli` · [The `locus` command](how-to/command-line.md) |
| **`locus deploy`** | One values file generates Terraform for OKE, Container Instances or Functions, builds the server image and applies the target you chose | `locus.deploy` · [Deploy to OCI](how-to/deploy-oci.md) |
| Deploy anywhere | `AgentServer` is a FastAPI service: containerise it, configure the provider and run it anywhere FastAPI runs | `locus.server` · [Deploy](how-to/deploy.md) |
| **Codex skill** | A skill that teaches OpenAI Codex the SDK, `locus codex` to start it sandboxed, a first-agent specification and a gateway to run it on OCI | `locus.codex` · [Build it with Codex](how-to/codex.md) |

## Observability

| Feature | What it does | Surface |
|---|---|---|
| **`EventBus`** | Singleton in-process pub/sub — per-run + global subscribers, bounded queues, history replay, drop accounting | `locus.observability.EventBus` · [Observability](concepts/observability.md) |
| **`run_context()`** | ContextVar-based opt-in gate — zero allocations when inactive | `locus.observability.run_context` |
| **Agent yield bridge** | `@_bus_bridge` on `Agent.run` transparently republishes the loop's yielded `LocusEvent`s — think, tool, reflect, grounding, model, interrupt, compaction and terminate — as `agent.*` SSE events | `locus.agent.runtime_loop` |
| **`EventBusHook`** | `HookProvider` that bridges all agent lifecycle hooks onto the bus (for non-async / pre-built agents) | `locus.observability.EventBusHook` |
| **Canonical event catalogue** | {{ locus_event_count }} `EV_*` constants across {{ locus_event_prefixes }} | `locus.observability.emit` · [SSE event catalogue](concepts/sse-events.md) |

## Reasoning

`GSAREvaluator` runs the loop below. A judge partitions the claims of a
synthesis against its evidence, the partition is scored, and the score
decides: proceed ends the loop, regenerate rewrites the synthesis from the
same evidence, and replan — or a judge that abstains — gathers new evidence
while the replan budget lasts, after which the report is returned as
degraded. `Agent(gsar=GSARConfig(...))` runs the judge once over the final
answer and reports the decision.

{{ locus_diagram gsar-decision }}

| Feature | What it does | Surface |
|---|---|---|
| **Reflexion** | After each turn, the agent self-evaluates and re-plans on wrong premises | `Agent(reflexion=True)` · [Reasoning](concepts/reasoning.md) |
| **Grounding** | LLM-as-judge over claims vs the tool results that produced them | `Agent(grounding=True)` · [Reasoning](concepts/reasoning.md) |
| **Causal** | Build a cause-effect graph from the trace; surface contradictions | `build_causal_chain()` · [Reasoning](concepts/reasoning.md) |
| **GSAR** | Typed claim partition (grounded / ungrounded / contradicted / complementary) + `proceed`/`regenerate`/`replan`/`abstain` decision | `Agent(gsar=GSARConfig(...))` · [GSAR](concepts/gsar.md) |

## Tools

| Feature | What it does | Surface |
|---|---|---|
| `@tool` decorator | Function → JSON-Schema-typed tool the model can call | `locus.tools.decorator` · [Tools](concepts/tools.md) · [Build a custom tool](how-to/custom-tools.md) |
| Idempotent dedup | `@tool(idempotent=True)` skips repeat calls (same args) in the loop | `locus.tools.decorator` · [Idempotency](concepts/idempotency.md) |
| **Sequential executor** | Run tool calls one at a time | `locus.tools.executor` · [Executors](concepts/executors.md) |
| **Concurrent executor** | Run tool calls in parallel | `locus.tools.executor` · [Executors](concepts/executors.md) |
| **CircuitBreaker executor** | Auto-disable a tool after N failures | `locus.tools.executor` · [Executors](concepts/executors.md) |
| Result-store offload | Move large tool results to object storage; agent sees a pointer | `locus.tools.result_storage` |
| Path / URL safety | Validate filesystem and network access from tool args | `locus.tools.path_safety`, `locus.tools.url_safety` · [Safety](concepts/safety.md) |
| **MCP — client + server** | Talk to / be talked to by Anthropic-spec MCP servers | `locus.integrations.fastmcp` · [MCP](concepts/mcp.md) |
| Capability providers | Web search, page fetching, image and speech services an agent can use, each behind a pluggable interface | `locus.providers` · [Multi-modal providers](concepts/multi-modal-providers.md) |

## Memory — checkpointer backends

[Memory](concepts/memory.md) explains the three memories of an agent and what backs each, and [Persist conversations](how-to/persist-conversations.md) resumes a thread across runs, restarts and deploys.

| Backend | Best for | Surface |
|---|---|---|
| `MemoryCheckpointer` | Tests, REPL — in-process dict | `locus.memory.backends.memory` · [Checkpointers](concepts/checkpointers.md) |
| `FileCheckpointer` | Local dev — JSON files on disk | `locus.memory.backends.file` |
| `HTTPCheckpointer` | A remote checkpoint service you already run | `locus.memory.backends.http` |
| **`S3Backend`** | vendor-neutral, lifecycle policies, region replication | `locus.memory.backends.s3` |
| `RedisBackend` | Multi-replica, fast, TTLs (a managed Redis) | `locus.memory.backends.redis` |
| `PostgreSQLBackend` | Production DB with metadata queries | `locus.memory.backends.postgresql` |
| `MySQLBackend` | Production MySQL with official async Connector/Python | `locus.memory.backends.mysql` |
| `OpenSearchBackend` | Full-text search across past runs | `locus.memory.backends.opensearch` |
| `OracleCheckpointSaver` / `oracle_checkpointer()` | Oracle Database 26ai — durable threads, versioned history and time travel | `locus.memory.backends.oracle_versioned` · `locus.memory.backends.adapters` · [Oracle Database 26ai](concepts/oracle-26ai.md) |
| `PgCheckpointer` | Multi-tenant conversation threads in Postgres, with per-message retention | `locus.memory.backends` · [PgCheckpointer](pg-checkpointer.md) |
| Your own backend | Subclass `BaseCheckpointer`, implement `save`, `load` and `list_checkpoints`, and declare its capabilities | `locus.memory.checkpointer` · [Add a checkpointer backend](how-to/custom-checkpointer.md) |

## Memory — context management

| Feature | What it does | Surface |
|---|---|---|
| `SlidingWindowManager` | Keeps the last N messages; drops the rest | `locus.memory.conversation` · [Conversation management](concepts/conversation-management.md) |
| `SummarizingManager` | LLM rollup of older turns | `locus.memory.conversation` |
| **`LLMCompactor`** | Budget-aware compaction with head + tail protection | `locus.memory.compactor` |
| Long-term key-value store | Cross-run user prefs / results with optimistic-locking `version` counter | `locus.memory.store` |
| `LLMMemoryManager` | Extracts facts from conversations, stores them and recalls them in later sessions | `locus.memory` · [Long-term memory](concepts/memory-manager.md) |

## Hooks (built-in)

| Hook | What it does | Import |
|---|---|---|
| `LoggingHook` / `StructuredLoggingHook` | Stdlib / structured-JSON logs of every event | `locus.hooks.builtin` · [Observability](concepts/observability.md) |
| **`TelemetryHook`** | OpenTelemetry traces + metrics (counters, histograms) | `locus.hooks.builtin` |
| `NoOpTelemetryHook` | Opt-out variant for tests | `locus.hooks.builtin` |
| `ModelRetryHook` | Auto-retry model calls on throttle/empty with exponential back-off | `locus.hooks.builtin` · [Retry](concepts/retry.md) |
| **`GuardrailsHook`** | Block dangerous tools, redact PII, enforce content/topic policies | `locus.hooks.builtin` · [Safety](concepts/safety.md) |
| `ContentFilterHook` | Standalone content moderation | `locus.hooks.builtin` |
| **`SteeringHook`** | LLM-as-judge approval gate on every tool call | `locus.hooks.builtin` · [Safety](concepts/safety.md) |

## Streaming + Server

| Feature | What it does | Surface |
|---|---|---|
| **Typed events** | Frozen Pydantic events for `match`-statement consumers | `locus.core.events` · [Events](concepts/events.md) |
| `StructuredStream` | Incremental Pydantic-partial parsing during streaming | `locus.streaming.structured` |
| Console + SSE handlers | Render to terminal or stream over Server-Sent Events | `locus.streaming` (`ConsoleHandler`, `SSEHandler`, `AsyncSSEHandler`) · [Streaming](concepts/streaming.md) |
| **`AgentServer`** | Drop-in FastAPI app: `/invoke`, `/stream`, `/threads/{id}`, `/health` | `locus.server` · [Agent Server](concepts/server.md) |
| Thread scoping | Bearer-token auth + thread-id namespacing; one shared `api_key` per instance (single-principal — run one keyed instance per tenant for isolation) | `AgentServer(api_key=...)` · [Agent Server](concepts/server.md) |
| Graph streaming | Multi-agent state-graph event streams | `locus.multiagent.graph` · [Graph streaming](concepts/graph-streaming.md) |

## RAG

| Component | Options | Surface |
|---|---|---|
| Vector stores | Oracle Database 26ai (`OracleVectorStore`) · pgvector · OpenSearch · Qdrant · Chroma · in-memory | `locus.rag.stores` · [RAG](concepts/rag.md) |
| Embeddings | `OCIEmbeddings` · `OracleInDBEmbeddings` · `OpenAIEmbeddings` · `CohereEmbeddings` | `locus.rag.embeddings` |
| Multimodal processors | Text · PDF (text + OCR) · Image (OCR) · Audio (transcription) | `locus.rag.multimodal` |
| Tool wiring | `create_rag_tool(retriever)` exposes the retriever as an `@tool` | `locus.rag.tools` |

## Models

| Provider | Models | Surface |
|---|---|---|
| OCI Generative AI | OpenAI, Meta Llama, xAI Grok, Mistral, Google Gemini and Cohere models served on OCI (on-demand or Dedicated AI Cluster) | `locus.models.providers.oci` · [OCI Generative AI](concepts/providers/oci.md) |
| OpenAI | All commercial models (gpt-5.5, o-series, etc) | `locus.models.native.openai` · [OpenAI](concepts/providers/openai.md) |
| Anthropic | Claude 5.x (e.g. `claude-sonnet-5-5`) — direct API | `locus.models.native.anthropic` · [Anthropic](concepts/providers/anthropic.md) |
| OpenAI-compatible endpoints | Groq, Together, OpenRouter, DeepSeek, Mistral, xAI, Fireworks, Ollama, vLLM, LM Studio and any other endpoint that speaks the OpenAI API, each by prefix | `locus.models.registry` · [OpenAI-compatible providers](concepts/providers/openai-compatible.md) |
| OCI Responses API | `OCIResponsesModel` calls the OCI Generative AI Responses API, alongside the chat transports | `locus.models.providers.oci` · [OCI Responses API](concepts/oci-responses.md) |
| OCI Dedicated AI Clusters | Endpoint OCIDs routed to the right transport | `locus.models.providers.oci` · [Dedicated AI Clusters](how-to/oci-dac.md) |
| LiteLLM gateway | Agents routed through a LiteLLM proxy to reach the providers behind it on one OpenAI-compatible endpoint | `litellm:` prefix · [LiteLLM gateway](how-to/litellm-gateway.md) |
| Auto-routing | `get_model("anthropic:…")` picks the transport from the provider prefix; the rest of the string is the provider's model id | `locus.models.registry.get_model` · [Model providers](concepts/models.md) |
| Resilience helpers | Failover classification, credential pooling, prompt-cache breakpoints, rate-limit buckets | `locus.models.failover` · `locus.models.pooled` · `locus.models.caching` · `locus.models.rate_limits` · [Resilience](concepts/providers/resilience.md) |

[Configure a model provider](how-to/configure-providers.md) says where each provider's credentials and endpoint come from. [OCI GenAI models](how-to/oci-models.md) covers the three OCI transports and the model ids of each family, and [Environment variables](how-to/environment-variables.md) lists every variable the SDK reads.

## Skills + Playbooks

| Feature | What it does | Surface |
|---|---|---|
| **Skills** | AgentSkills.io progressive disclosure (catalog → instructions → resources) | `locus.skills.SkillsPlugin` · [Skills](concepts/skills.md) |
| `Skill.from_directory()` | Load a folder of `SKILL.md` bundles | `locus.skills.models.Skill` |
| **Playbooks** | Numbered execution plans with per-step `PlaybookEnforcer` | `locus.playbooks` · [Playbooks](concepts/playbooks.md) |
| YAML / JSON / Python loaders | Author playbooks in any of three formats | `locus.playbooks.loader` |

## Evaluation

| Class | What it does | Surface |
|---|---|---|
| `EvalCase` | A single test case — expected tools / output / iteration / duration budgets | `locus.evaluation` · [Evaluation](concepts/evaluation.md) |
| `EvalRunner` | Runs a list of cases against an agent, returns `EvalReport` | `locus.evaluation` |
| `EvalResult` | Per-case pass / score / duration + diagnostic checks | `locus.evaluation` |
| `EvalReport` | Aggregate stats with `summary()` + JSON serialisation | `locus.evaluation` |
| `locus eval` | Cases in a file, a separate judge model, a saved report, a diff against the last good run and a gate on the exit code | `locus eval run`, `diff`, `gate`, `summary`, `trend` · [Evaluate an agent in CI](how-to/evaluate-in-ci.md) |

## Where to next

- **For first-time visitors**: [Quickstart](how-to/quickstart.md) ships a working agent in five minutes.
- **For installing**: [Install extras](how-to/install-extras.md) says which pip extra enables which part of the SDK.
- **For architecture**: [Agent loop](concepts/agent-loop.md) is the canonical reference.
- **For depth on any feature**: every row in this matrix links to its concept page. Source lives at [`src/locus/`](https://github.com/oracle/locus/tree/main/src/locus); canonical entry is [`src/locus/__init__.py`](https://github.com/oracle/locus/blob/main/src/locus/__init__.py).
