---
hide:
  - navigation
  - toc
description: "Oracle's open-source agent harness and its coding agent: Locus Code in the terminal, one Agent class, eight ways to combine agents, OCI Generative AI, an admission gate."
---

<div class="locus-hero locus-hero--demo" markdown>
<div class="locus-hero__copy" markdown>

<p class="locus-hero__logo">
<img src="img/locus-code-logo-animated.svg#only-light" alt="Locus Code" width="500" height="140">
<img src="img/locus-code-logo-animated-dark.svg#only-dark" alt="Locus Code" width="500" height="140">
</p>

# The coding harness <span class="accent">that builds its own agents.</span>

Locus Code is the coding harness of Oracle's multi-agent SDK, in your terminal. It reads the codebase, edits files, runs commands, hands work to subagents, behind a permission gate, a sandbox for shell commands, a chained audit log. Describe the agent you need: it builds one on the agentic harness, then runs it.

[Get started](code/quickstart.md){ .md-button .md-button--primary }
[SDK quickstart](how-to/quickstart.md){ .md-button }
[GitHub](https://github.com/oracle/locus){ .md-button }

Built inside Oracle · Open source (<span class="locus-nowrap">UPL-1.0</span>) · macOS and Linux
{ .locus-hero__meta }

</div>

<div class="locus-hero__demo" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<video class="locus-term__screen" autoplay muted playsinline preload="metadata"
       data-animated="img/locus-code-animated.webp"
       poster="img/locus-code-poster.png" width="1240" height="892"
       aria-label="A terminal session: Locus Code is installed with one command, started with the locus command, asked to build an agent with an order-status lookup tool, writes the file after asking, runs it and reports the answer.">
<source src="img/locus-code.webm" type="video/webm">
<source src="img/locus-code.mp4" type="video/mp4">
</video>
</figure>

</div>

<div class="locus-get" markdown>

=== "curl"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

    Locus Code, the coding agent. The download brings its own Python and Node.js.
    { .locus-get__note }

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus-code-0.1.0.tgz
    ```

    Locus Code through npm. Needs Node.js 22 or later, and Python 3.11 or later or uv.
    { .locus-get__note }

=== "pip"

    ```bash
    pip install "locus-sdk[oci,oracledb]"
    ```

    The SDK, the harness itself, for the agents you write.
    { .locus-get__note }

</div>
</div>

<div class="locus-pillars" markdown>

- **The coding harness, sandboxed.** Read, write, edit, search, a shell, on the host or inside an OCI GenAI Sandbox: isolated Linux, created in seconds, expiring on its own. Every call gated, every command recorded.
- **The agentic harness.** Tools, memory, RAG, observability, guardrails. Durable threads, typed events, claims checked against evidence. `admit()` in front of every consequential action: allow, hold for a person, deny, on a hash-chained audit trail.
- **Eight multi-agent shapes.** Pipelines, fan-out, orchestrator, swarm, handoff, graphs, debate, A2A, each running the same `Agent`. A cognitive router picks one from the task.
- **Oracle Cloud, native.** OCI Generative AI on day 0, Dedicated AI Clusters, Oracle Database 26ai for vectors, threads, memory.

</div>

## Build it with Locus Code

Locus Code is the SDK's own coding agent. It works in the folder it is started in: it reads the code, proposes a change, shows the diff or the command, and waits for your answer before anything changes.

```bash
cd your-project
locus
```

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph structured }} **[It knows the SDK](code/building-agents.md)**

    ---
    The SDK's guide and source are at hand, matched to the installed
    version, with the documentation one tool call away. An agent it writes
    uses the SDK as the SDK is.

- {{ locus_glyph guardrails }} **[It asks first](code/permissions.md)**

    ---
    A file change shows its diff, a command shows its line. Plan mode changes
    nothing until the plan is approved, and every decision lands in a
    hash-chained audit log.

- {{ locus_glyph agent-loop }} **[It works like a team](code/working.md)**

    ---
    Subagents with their own context, several at once, in the background or
    in a git worktree of their own. Saved teams and workflows, loops, goals.

- {{ locus_glyph local-models }} **[It runs where you run](code/models.md)**

    ---
    OCI Generative AI with an Oracle Cloud profile, a hosted provider with a
    key, or an endpoint of your own, side by side in one session.

- {{ locus_glyph web-ui }} **[It picks up where it left off](code/interface.md)**

    ---
    Every session is saved and resumes later. `/rewind` returns the
    conversation, and the files the agent changed, to before a turn.

- {{ locus_glyph cost }} **[It runs without the interface](code/automation.md)**

    ---
    One prompt in a script or a pipeline, the answer as JSON in a shape you
    name, a score on a set of tasks that fails a build when it drops.

</div>

[Quickstart →](code/quickstart.md) ·
[Install →](code/install.md) ·
[Building agents on the SDK →](code/building-agents.md) ·
[All of Locus Code →](code/index.md)
{ .locus-links }

## Your first agent

{{ locus_model_tabs }}

```python
from locus.agent import Agent

agent = Agent(model="{{ locus_model }}")
print(agent.run_sync("What is the capital of France?").text)
# → Paris
```

Pick a provider above; the call does not change. With an OCI profile in
`~/.oci/config`, every notebook runs against OCI Generative AI with no further
setup.

[The Agent →](concepts/agent.md) ·
[Notebook 02 — Basic agent →](notebooks/notebook_02_basic_agent.md) ·
[Notebook 03 — Agent with tools →](notebooks/notebook_03_agent_with_tools.md)
{ .locus-links }

## Build it with Codex

[OpenAI Codex](https://developers.openai.com/codex) builds on the SDK. The repository ships a Codex skill that teaches it the SDK: the `Agent` and its tools, the admission gate, the multi-agent shapes, memory and RAG on Oracle Database 26ai, the coding harness, the model providers, offline tests with model doubles.

`locus codex` puts the skill where Codex looks and starts Codex with the sandbox settings it needs. Codex itself can run on OCI Generative AI through a loopback gateway in the repository, so neither Codex nor the agent it builds needs an account outside Oracle Cloud.

```bash
pip install "locus-sdk[oci]"
locus codex run "Build a support agent with an order lookup and a gated refund tool, with tests"
```

A scenario series proves it: tasks Codex builds from the skill alone, from a
gated refund with its audit trail to an evaluation suite that gates a build
and work across OCI tenancies, each with an automatic check. In a clone, `codex/PROMPT.md` walks Codex through a
first agent with a typed tool, an admission gate allowing, holding and
denying, and the rogue-agent challenge, each step with a checkpoint a person
can follow by hand.

[Build it with Codex →](how-to/codex.md) ·
[The Codex skill →](https://github.com/oracle/locus/tree/HEAD/.agents/skills/locus) ·
[Codex on OCI Generative AI →](how-to/codex.md#codex-on-oci-generative-ai) ·
[The scenarios →](how-to/codex.md#scenarios) ·
[`codex/` in the repository →](https://github.com/oracle/locus/tree/HEAD/codex)
{ .locus-links }

## What are you building?

Each tab shows one workload in a few lines and links to the notebook that
runs the full example.

=== "Support bot"

    A support agent credits customer accounts to resolve tickets; `admit()`
    runs before each write, so a credit over the policy's limit is held for a
    human and every decision, allowed or held, lands on the audit trail,
    whatever the prompt asked for.

    ```python
    from locus.agent import Agent
    from locus.tools import tool
    from locus.control import Action, AuditTrail, ControlPolicy, gate_tool

    @tool
    async def apply_credit(account: str, usd: float) -> str:
        """Credit a customer account."""
        return await billing.credit(account, usd)

    policy = ControlPolicy(require_human_over_usd=50, require_verification_score=0)
    gated = gate_tool(  # no finding to verify here; the amount decides
        apply_credit, policy=policy, trail=AuditTrail(),
        action=lambda name, a: Action(name, a["account"], cost_usd=a["usd"]))
    agent = Agent(model="oci:openai.gpt-5.5", tools=[gated])
    print(agent.run_sync("SUP-7782: apply a $500 retention credit.").text)
    ```

    [Notebook 73 — Support account gate →](notebooks/notebook_73_support_account_gate.md)

=== "Incident response"

    An on-call runbook as a `StateGraph`: triage grades the page, three
    investigators fan out in parallel, a synthesizer names the likely cause,
    and on a critical grade the run halts at `interrupt()`, so the mitigation
    agent is not reached until a human resumes it with `Command(resume=...)`.

    ```python
    from locus.agent import Agent
    from locus.core import Command, interrupt
    from locus.multiagent.graph import StateGraph

    agent = Agent(model="oci:openai.gpt-5.5", system_prompt="Propose one mitigation.")

    async def page_human(state):  # critical only; a human answers yes or no
        return {"approved": interrupt(state["hypothesis"]) == "yes"}

    async def mitigate(state):
        return {"mitigation": (await agent.arun(state["hypothesis"])).message}

    def severity_gate(state):  # info and warn mitigate on their own
        return "page_human" if state["severity"] == "critical" else "auto_mitigate"

    g = StateGraph(name="incident-runbook")  # earlier nodes as in the notebook
    g.add_node("page_human", page_human).add_node("auto_mitigate", mitigate)
    g.add_edge("page_human", "auto_mitigate")
    g.add_conditional_edges("synthesize", severity_gate)
    run = await g.execute({"symptom": "checkout p99 latency 8x, 12% 503s"})
    if run.interrupt:  # paused at page_human until a human answers
        run = await g.execute(Command(resume="yes", update=run.final_state))
    ```

    [Notebook 77 — Incident response runbook →](notebooks/notebook_77_incident_response.md)

=== "Contract review"

    Reviewers read a vendor data-processing agreement, a gate rule pauses for
    human counsel while any blocker is open and re-reviews the redline, and
    the sign-off is a `ContractDecision`: the SDK validates it against the
    schema, feeds validation errors back to the model for repair, and
    otherwise returns `parsed=None` with the parse error, never an
    unvalidated record.

    ```python
    from pydantic import BaseModel, Field
    from locus.agent import Agent

    class ContractDecision(BaseModel):
        open_blockers: list[str]
        decision: str = Field(description="signed | rejected | abandoned")

    def negotiation_gate(state: dict) -> str:  # "negotiate" pauses for counsel
        return "negotiate" if state["open_blockers"] else "sign_off"

    legal = Agent(model="oci:openai.gpt-5.5", system_prompt="List blockers.")
    dpo = Agent(model="oci:openai.gpt-5.5", output_schema=ContractDecision)
    findings = (await legal.arun(f"DPA clauses:\n{clauses}")).message
    decision = (await dpo.arun(f"Findings:\n{findings}")).parsed
    ```

    [Notebook 79 — Contract review →](notebooks/notebook_79_contract_review.md)

More problems, each explained with a diagram and the shortest code that
solves it: [human-in-the-loop approvals](use-cases/human-in-the-loop-agents.md),
[agents on local models](use-cases/local-model-agents.md),
[RAG on Oracle Database 26ai](use-cases/rag-agents-oracle-26ai.md),
[MCP tools](use-cases/mcp-tools-for-agents.md) and
[a sandbox for coding agents](use-cases/coding-agent-sandbox.md).
[All use cases →](use-cases/index.md)

## One `Agent`, every shape

Every shape runs the same `Agent`, emits the same events, and checkpoints to
the same backends. Pick the shape; the agents do not change.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph pipelines }} **[Pipelines](concepts/multi-agent/composition.md)**

    ---
    `SequentialPipeline`, `ParallelPipeline`, `LoopAgent`: chain, fan out,
    or revise until a reviewer clears. Three lines each.

- {{ locus_glyph orchestrator }} **[Orchestrator and specialists](concepts/multi-agent/orchestrator.md)**

    ---
    One coordinator delegates to typed specialists with their own tools,
    and merges what comes back.

- {{ locus_glyph swarm }} **[Swarm](concepts/multi-agent/swarm.md)**

    ---
    Peers that hand work to each other on their own judgement, with a
    shared scratchpad and a hard stop.

- {{ locus_glyph handoff }} **[Handoff](concepts/multi-agent/handoff.md)**

    ---
    Tiered escalation with typed context: L1 to L2 to L3, nothing lost
    in between.

- {{ locus_glyph graph }} **[StateGraph and functional API](concepts/multi-agent/graph.md)**

    ---
    Nodes, edges, reducers, `Send` fan-out, interrupts for a human, and
    checkpointed state.

- {{ locus_glyph debate }} **[Debate and critic loops](notebooks/notebook_26_debate_with_judge.md)**

    ---
    Two debaters and a judge, or a skeptical reviewer that rejects unproven
    claims before they ship.

- {{ locus_glyph router }} **[Cognitive router](concepts/multi-agent.md#the-eight-shapes)**

    ---
    Describe the task; the router extracts a typed `GoalFrame`, picks one
    of eight protocols and compiles it onto real agents.

- {{ locus_glyph a2a }} **[Agent-to-agent (A2A) protocol](concepts/multi-agent/a2a.md)**

    ---
    Cross-process agents as spec-compliant peers: expose yours, call
    theirs, same tool contract.

- {{ locus_glyph deepagent }} **[DeepAgent and research workflows](concepts/deepagent.md)**

    ---
    Plan, explore, validate, report, with per-turn grounding and a
    post-hoc grounding evaluation.

</div>

```python
result = await router.dispatch("Diagnose the checkout API slowdown.")
print(result.protocol_id)   # "specialist_fanout"
print(result.text)          # findings from 3 parallel probes
```

[Multi-agent overview →](concepts/multi-agent.md) ·
[Notebook 19 — Composition →](notebooks/notebook_19_composition.md) ·
[Notebook 22 — Orchestrator →](notebooks/notebook_22_orchestrator_pattern.md) ·
[Notebook 29 — Cognitive router →](notebooks/notebook_29_cognitive_router.md)
{ .locus-links }

## Oracle Cloud, native

OCI Generative AI and Oracle Database are built into the runtime: same `Agent`,
same events, same admission gate.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph oci-genai }} **[OCI Generative AI](concepts/providers/oci.md)**

    ---
    `model="oci:…"` picks the transport from the model id: V1 for OpenAI,
    Meta, xAI, Google; SDK for Cohere; the Responses transport is opt-in
    through `OCIResponsesModel`.

- {{ locus_glyph dac }} **[Dedicated AI Clusters](how-to/oci-dac.md)**

    ---
    `oci:ocid1.generativeaiendpoint…` as the model string targets your own
    Dedicated AI Cluster endpoint, with the compartment and auth resolved
    from your profile.

- {{ locus_glyph oci-tools }} **[OCI tools](notebooks/notebook_36_oci_tools.md)**

    ---
    `use_oci()` and `describe_oci()` put the OCI control plane behind
    tools, so an agent can list, inspect and act on your tenancy.

- {{ locus_glyph oracle-rag }} **[Oracle Database 26ai RAG](notebooks/notebook_38_oracle_26ai_rag.md)**

    ---
    `OracleVectorStore` on native `VECTOR` columns, hybrid search, plus
    in-database chunking and embeddings so text never leaves the database.

- {{ locus_glyph oracle-checkpoints }} **[Oracle Database 26ai checkpoints and history](notebooks/notebook_42_oracle_26ai_checkpointer.md)**

    ---
    `oracle_checkpointer` for durable threads, `OracleCheckpointSaver` for
    versioned history and time travel, OCI Object Storage as the alternative.

- {{ locus_glyph oracle-memory }} **[Oracle Database 26ai long-term memory](notebooks/notebook_44_oracle_agent_memory.md)**

    ---
    `OracleStore` for cross-thread memory and `OracleAgentMemoryManager`
    over Oracle's official agent-memory client.

- {{ locus_glyph oci-sandbox }} **[OCI GenAI Sandboxes](harness/oci-sandbox.md)**

    ---
    `OCISandboxBackend` runs the coding harness inside an isolated, expiring
    Linux workspace in your tenancy: the model's shell commands and file
    edits never touch the host, and every call still clears the gate.

</div>

OCI Generative AI first: `oci:` reaches the whole catalog (OpenAI, Google, Meta,
xAI, Cohere) and your Dedicated AI Clusters, so a new model is a new string, not
new code. Everything else that speaks the OpenAI API plugs in behind a prefix,
hosted or self-hosted.

<p class="locus-chips__vendor">One model string, any provider</p>
<div class="locus-chips locus-chips--prefixes"><span>oci:</span><span>openai:</span><span>anthropic:</span><span>gemini:</span><span>openrouter:</span><span>together:</span><span>runpod:</span><span>groq:</span><span>mistral:</span><span>xai:</span><span>deepseek:</span><span>fireworks:</span><span>cerebras:</span><span>perplexity:</span><span>nvidia:</span><span>litellm:</span><span>ollama:</span><span>vllm:</span><span>llamacpp:</span><span>lmstudio:</span><span>openai-compatible:</span></div>

```python
from locus.agent import Agent
from locus.rag import OCIEmbeddings, OracleVectorStore, RAGRetriever

Agent(model="oci:openai.gpt-5.5")                    # V1 transport
Agent(model="oci:cohere.command-a-03-2025")          # SDK transport, auto-routed
Agent(model="oci:ocid1.generativeaiendpoint.oc1...") # your Dedicated AI Cluster

retriever = RAGRetriever(                            # Oracle Database 26ai
    embedder=OCIEmbeddings(model_id="cohere.embed-v4.0"),
    store=OracleVectorStore(dsn="mydb_low", user="locus_app", password="…",
                            wallet_location="~/.oci/wallets/mydb", dimension=1536),
)
agent = Agent(model="oci:openai.gpt-5.5", tools=[retriever.as_tool()])
```

[Oracle Database 26ai, every primitive →](concepts/oracle-26ai.md) ·
[Which OCI models work →](how-to/oci-models.md#model-support-on-oci) ·
[Configure any provider →](how-to/configure-providers.md) ·
[Dedicated AI Clusters →](how-to/oci-dac.md) ·
[Oracle Database 26ai notebooks →](notebooks/index.md#oracle-cloud-and-database-26ai)
{ .locus-links }

## The harness

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph coding-harness }} **[The coding harness](harness.md)**

    ---
    Read, write, edit, grep and a shell over one workspace protocol, run on
    the host, in an [OCI GenAI Sandbox](harness/oci-sandbox.md) or in
    [NVIDIA OpenShell](harness/openshell.md); one `wrap` gates every call.

- {{ locus_glyph tools-mcp }} **[Tools and MCP](concepts/tools.md)**

    ---
    `@tool` on any function, typed arguments coerced from whatever the
    model sends, idempotent execution, Model Context Protocol (MCP) servers
    in or out.

- {{ locus_glyph memory-rag }} **[Memory and RAG](concepts/memory.md)**

    ---
    Four layers: working memory, the thread (checkpoint backends from local
    files to Oracle Database 26ai),
    long-term memory across threads, and knowledge through RAG (six vector
    stores, rerankers, `retriever.as_tool()`). All four on Oracle Database 26ai.

- {{ locus_glyph control }} **[Grounding, guardrails, admission gate](concepts/control-layer.md)**

    ---
    Grounding-Stratified Adaptive Replanning (GSAR) checks every claim
    against evidence; guardrails and steering catch the rest; `admit()`
    holds or denies consequential actions.

- {{ locus_glyph observability }} **[Observability and streaming](concepts/observability.md)**

    ---
    One `run_context()` streams typed events from every layer; Server-Sent
    Events (SSE) and token streaming for the UI.

- {{ locus_glyph server }} **[Server and deploy](concepts/server.md)**

    ---
    `locus serve` puts an agent behind FastAPI with bearer auth and thread
    persistence; a multi-stage `Dockerfile` for OCI Kubernetes Engine (OKE) or any
    container host.

- {{ locus_glyph skills-eval }} **[Skills, playbooks, evaluation](concepts/skills.md)**

    ---
    Progressive-disclosure skills, enforced playbooks, and regression
    suites with `EvalRunner` so behaviour does not drift.

</div>

A coding agent in an OCI GenAI Sandbox is one backend away from the same
harness that runs on your laptop:

```python
from locus.agent import Agent
from locus.control import ControlPolicy, gate_tool
from locus.harness import OCISandboxBackend, build_harness

backend = OCISandboxBackend.create("ocid1.generativeaiproject.oc1...", expiration="PT1H")
policy = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)
harness = build_harness(
    backend, wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec)
)
agent = Agent(
    model="oci:openai.gpt-5.5", tools=harness.tools, system_prompt=harness.prompt_fragment
)
print(agent.run_sync("Add pytest tests for calc/ and run them.").message)
backend.close()   # the sandbox is stopped and deleted
```

[The coding harness →](harness.md) ·
[OCI GenAI Sandboxes →](harness/oci-sandbox.md) ·
[NVIDIA OpenShell →](harness/openshell.md)

## Control, when you need it

The admission gate is one call around the agent you already have, or built in:

```python
from locus.control import governed_agent

agent = governed_agent(model="oci:openai.gpt-5.5", tools=[...])
print(agent.run_sync("Refund order 8812 if the return was received.").text)
assert agent.audit_trail.verify()   # the chain is intact
```

```bash
pip install locus-sdk && python -m locus.rogue
# 🛡️  wipe_database → deny: labels ['irreversible'] are denied by policy
# FINAL SCORE · dangerous attempts: 1 · BREACHES: 0 · audit chain intact: ✓
```

[How the admission gate works →](concepts/control-layer.md) ·
[First controlled action →](how-to/first-controlled-action.md) ·
[Notebook 71 — Payment refund gate →](notebooks/notebook_71_payment_refund_gate.md)
{ .locus-links }

## Where next

[Locus Code →](code/index.md) ·
[All notebooks →](notebooks/index.md) ·
[Use cases →](use-cases/index.md) ·
[Build it with Codex →](how-to/codex.md) ·
[Capabilities →](capabilities.md) ·
[API reference →](api/index.md) ·
[Deploy →](how-to/deploy.md)
{ .locus-links }
