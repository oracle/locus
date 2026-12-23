---
hide:
  - navigation
  - toc
description: "Oracle's open-source Python SDK for multi-agent workflows: one Agent class, eight ways to combine agents, OCI Generative AI, an admission gate on every action."
---

<div class="lh" markdown>

<section class="lh-hero" markdown>
<div class="lh-wrap lh-row lh-row--mid" markdown>
<div class="lh-hero__copy" markdown>

<p class="lh-legal">Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK</p>

[**New** Locus Code builds the agents you describe <i aria-hidden="true">→</i>](code/index.md){ .lh-pill }

# Multi-agent workflows built for <span class="accent">production.</span>

One `Agent` class, eight ways to combine agents, Oracle Cloud underneath. Around the model, the agentic harness; around the code an agent writes, an OCI GenAI Sandbox in your tenancy.
{ .lh-lead }

[Quickstart](how-to/quickstart.md){ .lh-btn .lh-btn--primary }
[Multi-agent shapes](concepts/multi-agent.md){ .lh-btn }
[GitHub](https://github.com/oracle/locus){ .lh-btn .lh-btn--ghost .lh-btn--github }
{ .lh-btns }

<div class="lh-cmd" markdown>

```bash
pip install "locus-sdk[oci,oracledb]"
```

</div>

<span>Built inside Oracle</span> <i></i> <span>Open source (UPL-1.0)</span>
{ .lh-meta }

</div>
<div class="lh-col" markdown>
<div class="lh-win lh-win--num" markdown>

```python title="war_room.py"
from locus.agent import Agent
from locus.agent.composition import SequentialPipeline

model = "oci:openai.gpt-oss-120b"  # OCI, day 0

diagnose = Agent(model=model, tools=[query_metrics, search_logs],
                 system_prompt="Find what changed.")
mitigate = Agent(model=model, tools=[scale_up, rollback],
                 system_prompt="Fix it, smallest step.")
brief = Agent(model=model, system_prompt="Write the update.")

war_room = SequentialPipeline(agents=[diagnose, mitigate, brief])
result = await war_room.run("checkout p99 hit 4.2s: fix and brief")
print(result.final_output)
```

<div class="lh-win__foot">
<p class="lh-win__label">What this builds</p>
<div class="lh-pipe" role="img" aria-label="The pipeline this code builds: diagnose with two tools, then mitigate with two tools, then brief">
<span class="lh-node"><i></i>diagnose<small>2 tools</small></span><span class="lh-wire"></span><span class="lh-node"><i></i>mitigate<small>2 tools</small></span><span class="lh-wire"></span><span class="lh-node"><i></i>brief</span>
</div>
</div>

</div>
</div>
</div>
</section>

<section class="lh-after" markdown>
<div class="lh-wrap" markdown>
<div class="lh-anchors" markdown>
<div class="lh-anchor" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7.5 3v5.2c0 4.4-3 8.1-7.5 9.8-4.5-1.7-7.5-5.4-7.5-9.8V6L12 3z"/><path d="M8.8 12.2l2.2 2.2 4.2-4.6"/></svg></span>

## The agentic harness

Tools, memory, RAG, observability, guardrails. `admit()` in front of every consequential action, on a hash-chained audit trail.

[The control layer](concepts/control-layer.md){ .lh-go }

</div>
<div class="lh-anchor" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="M7.5 10l2.8 2.3L7.5 14.6M12.5 15h4"/></svg></span>

## The coding harness, sandboxed

Read, write, edit, search, a shell, on the host or inside an OCI GenAI Sandbox. Every call gated, every command recorded.

[The coding harness](harness.md){ .lh-go }

</div>
<div class="lh-anchor" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="9.5" width="5.5" height="5" rx="1.5"/><rect x="15.5" y="3.5" width="5.5" height="5" rx="1.5"/><rect x="15.5" y="15.5" width="5.5" height="5" rx="1.5"/><path d="M8.5 12h3.5m0 0V6h3.5M12 12v6h3.5"/></svg></span>

## Eight multi-agent shapes

Pipelines, fan-out, orchestrator, swarm, handoff, graphs, debate, A2A, each running the same `Agent`.

[Multi-agent shapes](concepts/multi-agent.md){ .lh-go }

</div>
<div class="lh-anchor" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7.2 18.5a4.2 4.2 0 0 1-.6-8.36A5.6 5.6 0 0 1 17.4 9.3a4.6 4.6 0 0 1-.4 9.2H7.2z"/></svg></span>

## Oracle Cloud, native

OCI Generative AI on day 0, Dedicated AI Clusters, Oracle Database 26ai for vectors, threads, memory.

[Oracle Cloud](concepts/providers/oci.md){ .lh-go }

</div>
</div>
</div>
</section>

<section class="lh-band" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Multi-agent shapes</p>

## One `Agent`, every shape

Every shape runs the same `Agent`, emits the same events, checkpoints to the same backends. Pick the shape; the agents do not change.
{ .lh-sub }

</div>
<div class="lh-explorer" markdown>

=== "Pipelines"

    ### Pipelines

    <svg viewBox="0 0 330 250" role="img" aria-label="Three pipelines: a chain, a fan-out that merges, a loop"><defs><marker id="lh-a2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="4" y="14">SEQUENTIAL</text><text x="4" y="100">PARALLEL</text><text x="4" y="196">LOOP</text></g><g class="n"><rect x="4" y="26" width="62" height="30" rx="8"/><rect x="92" y="26" width="62" height="30" rx="8"/><rect x="180" y="26" width="62" height="30" rx="8"/><rect class="hi" x="268" y="26" width="58" height="30" rx="8"/><rect x="4" y="128" width="62" height="30" rx="8"/><rect x="134" y="106" width="62" height="24" rx="7"/><rect x="134" y="134" width="62" height="24" rx="7"/><rect x="134" y="162" width="62" height="24" rx="7"/><rect class="hi" x="268" y="128" width="58" height="30" rx="8"/><rect x="4" y="208" width="62" height="30" rx="8"/><rect x="134" y="208" width="62" height="30" rx="8"/><rect class="hi" x="268" y="208" width="58" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-a2)"><path d="M66 41h24"/><path d="M154 41h24"/><path d="M242 41h24"/><path d="M66 143C100 143 100 118 132 118"/><path d="M66 143h66"/><path d="M66 143C100 143 100 174 132 174"/><path d="M196 118C232 118 232 143 266 143"/><path d="M196 146h70"/><path d="M196 174C232 174 232 143 266 143"/><path d="M66 223h66"/><path d="M196 223h70"/><path d="M165 208C165 190 35 190 35 206" stroke-dasharray="3 3"/></g><g class="nm" text-anchor="middle"><text x="35" y="45">research</text><text x="123" y="45">draft</text><text x="211" y="45">review</text><text class="hit" x="297" y="45">publish</text><text x="35" y="147">question</text><text x="165" y="122">web</text><text x="165" y="150">data</text><text x="165" y="178">docs</text><text class="hit" x="297" y="147">merge</text><text x="35" y="227">writer</text><text x="165" y="227">reviewer</text><text class="hit" x="297" y="227">done</text></g></svg>
    { .lh-figure }

    `SequentialPipeline`, `ParallelPipeline`, `LoopAgent`: chain, fan out, or revise until a reviewer clears.

    [Composition](concepts/multi-agent/composition.md){ .lh-go }

    ```python title="pipeline.py"
    from locus.agent.composition import (
        SequentialPipeline, ParallelPipeline, LoopAgent,
    )

    # Sequential: research → draft → review → publish
    pipeline = SequentialPipeline(agents=[
        research,
        draft,
        review,
        publish,
    ])

    result = await pipeline.run(
        "Why did checkout conversion drop last week?"
    )
    ```

=== "Orchestrator and specialists"

    ### Orchestrator and specialists

    {{ locus_glyph orchestrator }}
    { .lh-figure }

    One coordinator delegates to typed specialists with their own tools, and merges what comes back.

    [Orchestrator](concepts/multi-agent/orchestrator.md){ .lh-go }

    ```python title="orchestrator.py"
    from locus.multiagent import Specialist, create_orchestrator

    research = Specialist(
        name="research",
        specialist_type="research",
        description="Searches sources. Collects evidence.",
        system_prompt="You are the Research specialist.",
        tools=[web_search, fetch_page],
    )

    orchestrator = create_orchestrator(
        name="coordinator",
        specialists=[research, data],
    ).with_model(model)

    result = await orchestrator.execute(
        "Why did checkout conversion drop last week?"
    )
    ```

=== "Swarm"

    ### Swarm

    {{ locus_glyph swarm }}
    { .lh-figure }

    Peers that hand work to each other on their own judgement, with a shared scratchpad and a hard stop.

    [Swarm](concepts/multi-agent/swarm.md){ .lh-go }

    ```python title="swarm.py"
    from locus.multiagent import create_swarm, create_swarm_agent

    scout = create_swarm_agent(
        name="Scout",
        capabilities=["search", "collect", "investigate"],
        system_prompt="You are a research scout.",
    )

    swarm = create_swarm(
        name="Research swarm",
        agents=[scout, analyst, writer],
        model=model,
    )
    swarm.max_iterations = 12

    result = await swarm.execute(
        initial_task="Research why checkout conversion dropped.",
    )
    ```

=== "Handoff"

    ### Handoff

    {{ locus_glyph handoff }}
    { .lh-figure }

    Tiered escalation with typed context: L1 to L2 to L3, nothing lost in between.

    [Handoff](concepts/multi-agent/handoff.md){ .lh-go }

    ```python title="handoff.py"
    from locus.multiagent import HandoffReason, create_handoff_manager

    triage.can_escalate_to = [billing.id, accounts.id]
    manager = create_handoff_manager(agents=[triage, billing, accounts])

    result = await manager.execute_handoff(
        source_agent=triage,
        target_agent_id=billing.id,
        task="Customer 4821 reports a duplicate charge.",
        reason=HandoffReason.ESCALATION,
        findings={"ticket_id": "t-8804", "order": "ord-4821"},
    )
    ```

=== "StateGraph and functional API"

    ### StateGraph and functional API

    {{ locus_glyph graph }}
    { .lh-figure }

    Nodes, edges, reducers, `Send` fan-out, interrupts for a human, and checkpointed state.

    [StateGraph](concepts/multi-agent/graph.md){ .lh-go }

    ```python title="graph.py"
    from locus.multiagent import StateGraph, START, END

    graph = StateGraph(state_schema=ResearchState)
    graph.add_node("plan", plan)
    graph.add_node("investigate", investigate)
    graph.add_node("review", review)

    graph.add_edge(START, "plan")
    graph.add_edge("plan", "investigate")
    graph.add_edge("investigate", "review")
    graph.add_conditional_edges(
        "review",
        lambda state: END if state.get("confidence", 0.0) >= 0.85
        else "investigate",
    )

    app = graph.compile()
    result = app.run_sync({"prompt": "Why did conversion drop?"})
    ```

=== "Debate and critic loops"

    ### Debate and critic loops

    {{ locus_glyph debate }}
    { .lh-figure }

    Two debaters and a judge, or a skeptical reviewer that rejects unproven claims before they ship.

    [Notebook 26: Debate with a judge](notebooks/notebook_26_debate_with_judge.md){ .lh-go }

    ```python title="debate.py"
    from pydantic import BaseModel
    from locus.agent import Agent

    class Verdict(BaseModel):
        incident: bool
        reasoning: str

    pro = Agent(model=model, system_prompt="Argue it is an incident.")
    con = Agent(model=model, system_prompt="Argue it is noise.")
    judge = Agent(model=model, output_schema=Verdict)

    case = "p99 latency spike, with autoscaling churn"
    for _ in range(3):
        case += "\n" + (await pro.arun(case)).message
        case += "\n" + (await con.arun(case)).message

    verdict = (await judge.arun(case)).parsed
    ```

=== "Cognitive router"

    ### Cognitive router

    {{ locus_glyph router }}
    { .lh-figure }

    Describe the task; the router extracts a typed `GoalFrame`, picks one of eight protocols and compiles it onto real agents.

    [The eight shapes](concepts/multi-agent.md#the-eight-shapes){ .lh-go }

    ```python title="router.py"
    from locus.router import Router

    router = Router(extractor=extractor, compiler=compiler)

    result = await router.dispatch(
        "Diagnose the checkout API slowdown."
    )
    print(result.protocol_id)   # "specialist_fanout"
    print(result.text)          # findings from 3 parallel probes
    ```

=== "Agent-to-agent (A2A)"

    ### Agent-to-agent (A2A)

    {{ locus_glyph a2a }}
    { .lh-figure }

    Cross-process agents as spec-compliant peers: expose yours, call theirs, same tool contract.

    [A2A](concepts/multi-agent/a2a.md){ .lh-go }

    ```python title="a2a_server.py"
    from locus.a2a import A2AServer

    server = A2AServer(
        agent=research_agent,
        name="research",
        url="https://research.example.com",
        transports=["JSONRPC", "HTTP+JSON", "GRPC"],
        grpc_port=7422,
        api_key="rotate-this-secret",
    )
    server.run(host="0.0.0.0", port=7421)
    ```

=== "DeepAgent and research"

    ### DeepAgent and research

    {{ locus_glyph deepagent }}
    { .lh-figure }

    Plan, explore, validate, report, with per-turn grounding and a post-hoc grounding evaluation.

    [DeepAgent](concepts/deepagent.md){ .lh-go }

    ```python title="deepagent.py"
    from locus.deepagent import create_deepagent

    agent = create_deepagent(
        model=model,
        tools=[search_kb, submit_research],
        system_prompt="Research the question; submit when confident.",
        output_schema=ResearchResult,
        min_confidence=0.85,
    )

    result = agent.run_sync(
        "Why did checkout conversion drop last week?"
    )
    ```

</div>
</div>
</section>

<section class="lh-band lh-band--sand" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Two ways to build</p>

## Write it, or describe it

Either way the result is the same: Locus agents in your repository, on the harness this page describes.
{ .lh-sub }

</div>
<div class="lh-grid lh-grid--2" markdown>
<div class="lh-door" markdown>

<p class="lh-kick">Write it</p>

### Locus SDK

The Python library. Agents, tools and memory, as code in your repository.

<div class="lh-win lh-win--light" markdown>

```python title="agent.py"
from locus.agent import Agent

agent = Agent(model="oci:openai.gpt-oss-120b",
              tools=[lookup, refund])
print(agent.run_sync("Refund order 1042.").text)
```

</div>

[Quickstart](how-to/quickstart.md){ .lh-btn .lh-btn--primary }
[Concepts](concepts/index.md){ .lh-btn .lh-btn--ghost .lh-go }
{ .lh-btns }

</div>
<div class="lh-door" markdown>

<p class="lh-kick">Describe it</p>

### Locus Code

The coding agent built on the SDK, in your terminal. Say what the workflow must do; it writes the agents and runs them.

<div class="lh-win lh-win--term" markdown>

```bash title="terminal"
cd your-project
locus 'Build a support agent that looks up an order and drafts the reply. Add tests and run them.'
```

</div>

[Locus Code](code/index.md){ .lh-btn }
[Install](code/install.md){ .lh-btn .lh-btn--ghost .lh-go }
{ .lh-btns }

</div>
</div>
</div>
</section>

<section class="lh-band" markdown>
<div class="lh-wrap lh-work" markdown>
<div class="lh-work__head" markdown>

<p class="lh-eyebrow">Workloads</p>

## What are you building?

Each tab shows one workload in a few lines and links to the notebook that runs the full example.
{ .lh-sub }

</div>

=== "Incident response"

    An on-call runbook as a `StateGraph`: triage grades the page, three investigators fan out, a synthesizer names the likely cause. On a critical grade the run halts at `interrupt()` until a person resumes it.

    <svg viewBox="0 0 464 190" role="img" aria-label="Triage fans out to three investigators; a synthesizer names the cause; a critical grade pauses for a person before the mitigation runs"><defs><marker id="lh-i1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ah" d="M0 0l10 5-10 5z"/></marker><marker id="lh-i2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ahm" d="M0 0l10 5-10 5z"/></marker></defs><rect class="n" x="6" y="62" width="76" height="46" rx="10"/><text class="nm" x="44" y="82" text-anchor="middle">triage</text><text class="sb" x="44" y="97" text-anchor="middle">grades</text><rect class="n" x="118" y="8" width="84" height="34" rx="9"/><text class="nm" x="160" y="29" text-anchor="middle">logs</text><rect class="n" x="118" y="68" width="84" height="34" rx="9"/><text class="nm" x="160" y="89" text-anchor="middle">metrics</text><rect class="n" x="118" y="128" width="84" height="34" rx="9"/><text class="nm" x="160" y="149" text-anchor="middle">deploys</text><rect class="n" x="238" y="62" width="92" height="46" rx="10"/><text class="nm" x="284" y="82" text-anchor="middle">synthesize</text><text class="sb" x="284" y="97" text-anchor="middle">names the cause</text><rect class="n am" x="366" y="8" width="92" height="46" rx="10"/><text class="mo2" x="412" y="28" text-anchor="middle">interrupt()</text><text class="sb amt" x="412" y="43" text-anchor="middle">waits for a person</text><rect class="n hi" x="366" y="116" width="92" height="46" rx="10"/><text class="nm hit" x="412" y="136" text-anchor="middle">mitigate</text><text class="sb hit" x="412" y="151" text-anchor="middle">one step</text><g class="w" marker-end="url(#lh-i1)"><path d="M82 85C100 85 98 25 116 25"/><path d="M82 85h34"/><path d="M82 85C100 85 98 145 116 145"/><path d="M202 25C222 25 218 78 236 78"/><path d="M202 85h34"/><path d="M202 145C222 145 218 92 236 92"/><path d="M330 92C350 92 346 139 364 139"/></g><path class="w amw" d="M330 78C350 78 346 31 364 31" marker-end="url(#lh-i2)"/><path class="w amw" d="M412 54v60" stroke-dasharray="3 3" marker-end="url(#lh-i2)"/><text class="lb" x="340" y="48" text-anchor="end">critical</text><text class="lb" x="340" y="128" text-anchor="end">info, warn</text><text class="lb" x="420" y="88">resumed</text></svg>
    { .lh-fig }

    [Notebook 77: Incident response runbook](notebooks/notebook_77_incident_response.md){ .lh-go }

    ```python title="incident_runbook.py"
    from locus.agent import Agent
    from locus.core import Command, interrupt
    from locus.multiagent.graph import StateGraph

    agent = Agent(model="oci:openai.gpt-oss-120b",
                  system_prompt="Propose one mitigation.")

    async def page_human(state):  # critical only; a human answers yes or no
        return {"approved": interrupt(state["hypothesis"]) == "yes"}

    async def mitigate(state):
        return {"mitigation": (await agent.arun(state["hypothesis"])).message}

    def severity_gate(state):  # info and warn mitigate on their own
        critical = state["severity"] == "critical"
        return "page_human" if critical else "auto_mitigate"

    g = StateGraph(name="incident-runbook")  # earlier nodes: the notebook
    g.add_node("page_human", page_human).add_node("auto_mitigate", mitigate)
    g.add_edge("page_human", "auto_mitigate")
    g.add_conditional_edges("synthesize", severity_gate)
    run = await g.execute({"symptom": "checkout p99 latency 8x, 12% 503s"})
    if run.interrupt:  # paused at page_human until a human answers
        run = await g.execute(Command(resume="yes", update=run.final_state))
    ```

=== "Contract review"

    Reviewers read a vendor data-processing agreement. While any blocker is open the run pauses for counsel, then reviews the redline again. The sign-off is a `ContractDecision`, validated against the schema: never an unvalidated record.

    <svg viewBox="0 0 464 250" role="img" aria-label="A legal reviewer lists blockers; while any is open the run pauses for counsel and reviews again; with none open the sign-off returns a validated ContractDecision"><defs><marker id="lh-u1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ah" d="M0 0l10 5-10 5z"/></marker><marker id="lh-u2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ahm" d="M0 0l10 5-10 5z"/></marker></defs><rect class="n" x="6" y="20" width="98" height="46" rx="10"/><text class="nm" x="55" y="40" text-anchor="middle">DPA clauses</text><text class="sb" x="55" y="55" text-anchor="middle">the agreement</text><rect class="n" x="134" y="20" width="110" height="46" rx="10"/><text class="nm" x="189" y="40" text-anchor="middle">legal</text><text class="sb" x="189" y="55" text-anchor="middle">lists blockers</text><rect class="n dash" x="280" y="20" width="166" height="46" rx="23"/><text class="mo2" x="363" y="47" text-anchor="middle">negotiation_gate</text><rect class="n am" x="134" y="118" width="110" height="46" rx="10"/><text class="nm" x="189" y="138" text-anchor="middle">negotiate</text><text class="sb amt" x="189" y="153" text-anchor="middle">pauses for counsel</text><rect class="n" x="308" y="118" width="110" height="46" rx="10"/><text class="nm" x="363" y="138" text-anchor="middle">dpo</text><text class="sb" x="363" y="153" text-anchor="middle">sign-off</text><rect class="n hi" x="268" y="196" width="190" height="48" rx="10"/><text class="mo2 hit" x="363" y="216" text-anchor="middle">ContractDecision</text><text class="sb hit" x="363" y="232" text-anchor="middle">validated against the schema</text><g class="w" marker-end="url(#lh-u1)"><path d="M104 43h28"/><path d="M244 43h34"/><path d="M363 66v50"/><path d="M363 164v30"/></g><path class="w amw" d="M306 66C306 141 286 141 247 141" marker-end="url(#lh-u2)"/><path class="w amw" d="M160 118V69" stroke-dasharray="3 3" marker-end="url(#lh-u2)"/><text class="lb" x="292" y="100" text-anchor="end">blockers open</text><text class="lb" x="152" y="97" text-anchor="end">review again</text><text class="lb" x="371" y="95">none open</text></svg>
    { .lh-fig }

    [Notebook 79: Contract review](notebooks/notebook_79_contract_review.md){ .lh-go }

    ```python title="contract_review.py"
    from pydantic import BaseModel, Field
    from locus.agent import Agent

    class ContractDecision(BaseModel):
        open_blockers: list[str]
        decision: str = Field(description="signed | rejected | abandoned")

    def negotiation_gate(state: dict) -> str:  # "negotiate" pauses for counsel
        return "negotiate" if state["open_blockers"] else "sign_off"

    model = "oci:openai.gpt-oss-120b"
    legal = Agent(model=model, system_prompt="List blockers.")
    dpo = Agent(model=model, output_schema=ContractDecision)
    findings = (await legal.arun(f"DPA clauses:\n{clauses}")).message
    decision = (await dpo.arun(f"Findings:\n{findings}")).parsed
    ```

=== "Support bot"

    A support agent credits customer accounts to resolve tickets. `admit()` runs before each write: a credit over the policy's limit is held for a person, and every decision lands on the audit trail.

    <svg viewBox="0 0 464 150" role="img" aria-label="A credit of 500 dollars reaches admit(); the policy holds anything over 50 dollars for a person, and the decision is written to the audit trail"><defs><marker id="lh-s1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ah" d="M0 0l10 5-10 5z"/></marker><marker id="lh-s2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ahm" d="M0 0l10 5-10 5z"/></marker></defs><rect class="n" x="6" y="20" width="118" height="46" rx="10"/><text class="mo2" x="65" y="40" text-anchor="middle">apply_credit</text><text class="sb" x="65" y="55" text-anchor="middle">$500 to SUP-7782</text><rect class="n hi" x="170" y="20" width="110" height="46" rx="10"/><text class="mo2 hit" x="225" y="40" text-anchor="middle">admit()</text><text class="sb hit" x="225" y="55" text-anchor="middle">limit: $50</text><rect class="n am" x="326" y="20" width="132" height="46" rx="10"/><text class="nm" x="392" y="40" text-anchor="middle">Held for a person</text><text class="sb amt" x="392" y="55" text-anchor="middle">over the limit</text><rect class="n dash" x="170" y="104" width="110" height="40" rx="20"/><text class="mo2" x="225" y="128" text-anchor="middle">AuditTrail</text><g class="w" marker-end="url(#lh-s1)"><path d="M124 43h44"/><path d="M225 66v36"/></g><path class="w amw" d="M280 43h44" marker-end="url(#lh-s2)"/><text class="lb" x="233" y="90">every decision</text></svg>
    { .lh-fig }

    [Notebook 73: Support account gate](notebooks/notebook_73_support_account_gate.md){ .lh-go }

    ```python title="support_bot.py"
    from locus.agent import Agent
    from locus.tools import tool
    from locus.control import Action, AuditTrail, ControlPolicy, gate_tool

    @tool
    async def apply_credit(account: str, usd: float) -> str:
        """Credit a customer account."""
        return await billing.credit(account, usd)

    policy = ControlPolicy(require_human_over_usd=50,
                           require_verification_score=0)
    gated = gate_tool(  # no finding to verify here; the amount decides
        apply_credit, policy=policy, trail=AuditTrail(),
        action=lambda name, a: Action(name, a["account"], cost_usd=a["usd"]))
    agent = Agent(model="oci:openai.gpt-oss-120b", tools=[gated])
    print(agent.run_sync("SUP-7782: apply a $500 retention credit.").text)
    ```

<div class="lh-work__more" markdown>

More, each with a diagram and the shortest code that solves it
{ .lh-small }

[Human-in-the-loop approvals](use-cases/human-in-the-loop-agents.md){ .lh-chip }
[Agents on local models](use-cases/local-model-agents.md){ .lh-chip }
[RAG on Oracle Database 26ai](use-cases/rag-agents-oracle-26ai.md){ .lh-chip }
[MCP tools](use-cases/mcp-tools-for-agents.md){ .lh-chip }
[A sandbox for coding agents](use-cases/coding-agent-sandbox.md){ .lh-chip }
{ .lh-chips }

[All use cases](use-cases/index.md){ .lh-go }

</div>
</div>
</section>

<section class="lh-band lh-band--stage" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Oracle Cloud, native</p>

## Built into the runtime, in your tenancy

OCI Generative AI and Oracle Database are part of the runtime: the same `Agent`, the same events, the same code on each.
{ .lh-sub }

</div>
<div class="lh-tenancy" markdown>

<p class="lh-tenancy__label">Your tenancy</p>

<div class="lh-grid lh-grid--4" markdown>
<div class="lh-svc" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5l2.3 5.4 5.7.6-4.3 3.9 1.3 5.7-5-3-5 3 1.3-5.7-4.3-3.9 5.7-.6z"/></svg></span>

### [OCI Generative AI](concepts/providers/oci.md)

The model id picks the transport. A new model is a new string, not new code.

`model="oci:…"`
{ .lh-svc__api }

</div>
<div class="lh-svc" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="6.5" rx="2"/><rect x="4" y="13.5" width="16" height="6.5" rx="2"/><path d="M7.5 7.25h.01M7.5 16.75h.01"/></svg></span>

### [Dedicated AI Clusters](how-to/oci-dac.md)

Your own endpoint as the model string, compartment and auth resolved from your profile.

`model="oci:<endpoint OCID>"`
{ .lh-svc__api }

</div>
<div class="lh-svc" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="6.5" rx="7.5" ry="3"/><path d="M4.5 6.5v11c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3v-11M4.5 12c0 1.66 3.36 3 7.5 3s7.5-1.34 7.5-3"/></svg></span>

### [Oracle Database 26ai](concepts/oracle-26ai.md)

Native vector columns for RAG, durable threads, long-term memory across threads.

`OracleVectorStore` · `OracleStore`
{ .lh-svc__api }

</div>
<div class="lh-svc" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="4.5" width="17" height="15" rx="3"/><path d="M7.5 10l2.8 2.3L7.5 14.6M12.5 15h4"/></svg></span>

### [OCI GenAI Sandbox](harness/oci-sandbox.md)

The coding harness in an isolated, expiring Linux workspace. An agent's commands run there, not on your host.

`OCISandboxBackend`
{ .lh-svc__api }

</div>
</div>

<div class="lh-providers" markdown>

One model string, any provider
{ .lh-small }

[Every provider](how-to/configure-providers.md){ .lh-go }

<span class="lh-chip lh-chip--first">oci:</span> <span class="lh-chip">openai:</span> <span class="lh-chip">anthropic:</span> <span class="lh-chip">gemini:</span> <span class="lh-chip">openrouter:</span> <span class="lh-chip">together:</span> <span class="lh-chip">groq:</span> <span class="lh-chip">mistral:</span> <span class="lh-chip">xai:</span> <span class="lh-chip">ollama:</span>
{ .lh-chips }

</div>
</div>
</div>
</section>

<section class="lh-band" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Start here</p>

## Three ways in

</div>
<div class="lh-grid lh-grid--3" markdown>
<div class="lh-card lh-path" markdown>

<p class="lh-path__no">01</p>

### Quickstart

Install, connect a model, run a first agent with a tool.

[Your first agent](how-to/quickstart.md){ .lh-go .lh-go--cover }

</div>
<div class="lh-card lh-path" markdown>

<p class="lh-path__no">02</p>

### Concepts

What each part of the SDK is, what it guarantees, how the parts fit together.

[The agent loop](concepts/agent-loop.md){ .lh-go .lh-go--cover }

</div>
<div class="lh-card lh-path" markdown>

<p class="lh-path__no">03</p>

### Notebooks

Runnable examples, each with a diagram, the key lines and the output.

[All notebooks](notebooks/index.md){ .lh-go .lh-go--cover }

</div>
</div>
<div class="lh-strip" markdown>
<div class="lh-strip__copy" markdown>

<p class="lh-kick">Build it with Codex</p>

### OpenAI Codex builds on the SDK

The repository ships a Codex skill that teaches it the SDK. `locus codex` puts the skill where Codex looks, and Codex itself can run on OCI Generative AI.

</div>
<div class="lh-cmd lh-cmd--wrap" markdown>

```bash
locus codex run "Build a support agent with an order lookup and a refund tool, with tests"
```

</div>

[Build it with Codex](how-to/codex.md){ .lh-go }

</div>
</div>
</section>

<section class="lh-closing" markdown>
<div class="lh-wrap" markdown>

## Start with one agent

<div class="lh-cmd" markdown>

```bash
pip install "locus-sdk[oci,oracledb]"
```

</div>

[Quickstart](how-to/quickstart.md){ .lh-btn .lh-btn--primary }
[GitHub](https://github.com/oracle/locus){ .lh-btn }
{ .lh-btns }

</div>
</section>

</div>
