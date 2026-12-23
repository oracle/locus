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
brief = Agent(model=model,
              system_prompt="Report it in two sentences.")

war_room = SequentialPipeline(agents=[diagnose, mitigate, brief])
result = await war_room.run("checkout p99 hit 4.2s: fix and brief")
print(result.final_output)
```

<div class="lh-win__foot lh-run" data-start-lines="14" data-end-lines="15">
<div class="lh-run__bar">
<div class="lh-pipe" role="group" aria-label="The three agents of this pipeline, in the order they run">
<button class="lh-node" type="button" aria-controls="lh-run-diagnose" aria-label="diagnose, 2 tools: show what it ran" data-lines="6-7"><i></i>diagnose<small>2 tools</small></button><span class="lh-wire"></span><button class="lh-node" type="button" aria-controls="lh-run-mitigate" aria-label="mitigate, 2 tools: show what it ran" data-lines="8-9"><i></i>mitigate<small>2 tools</small></button><span class="lh-wire"></span><button class="lh-node" type="button" aria-controls="lh-run-brief" aria-label="brief: show what it wrote" data-lines="10-11"><i></i>brief</button>
</div>
</div>
<div class="lh-run__steps">
<div class="lh-run__step" id="lh-run-diagnose">
<p class="lh-run__who">diagnose</p>
<p class="lh-run__call">query_metrics("checkout", "p99_latency")</p>
<p class="lh-run__out">4.2 s now, 0.8 s before 14:02</p>
<p class="lh-run__call">search_logs("checkout", "error")</p>
<p class="lh-run__out">14:02 deploy v412: db_pool_size 32 -&gt; 4<br>14:02 pool exhausted, 4 of 4 connections in use (318 times)<br>14:02 timeout waiting for a database connection (211 times)</p>
</div>
<div class="lh-run__step" id="lh-run-mitigate">
<p class="lh-run__who">mitigate</p>
<p class="lh-run__call">rollback("checkout", "v411")</p>
<p class="lh-run__out">checkout is back on v411: db_pool_size 32, p99 0.8 s after two minutes</p>
</div>
<div class="lh-run__step" id="lh-run-brief">
<p class="lh-run__who">brief</p>
<p class="lh-run__say">The rollback to v411 restored the DB-pool size to 32, instantly dropping checkout p99 latency back to ≈ 0.8 s and clearing connection-exhaustion warnings. We’ll now validate the fix under real traffic, lock the pool size in the config with a CI guard, update the incident run-book, plan for capacity spikes, and add an alert for &gt; 80 % pool usage.</p>
</div>
</div>
</div>

</div>
<p class="lh-run__note">One run of <a href="https://github.com/oracle/locus/blob/main/examples/war_room.py">examples/war_room.py</a> on OCI Generative AI. What the model writes differs from run to run.</p>
</div>
</div>
</section>

<section class="lh-band lh-band--sand" id="two-ways-to-build" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Two ways to build</p>

## Describe it, or write it

Either way the result is the same: Locus agents in your repository, on the harness this page describes.
{ .lh-sub }

</div>
<div class="lh-way" markdown>
<div class="lh-way__copy" markdown>

<p class="lh-kick">Describe it</p>

### Locus Code

The coding agent built on the SDK, in your terminal. You do not need to know the SDK to start: say what the workflow must do. It reads the SDK, writes the agents into your repository, asks before each change, and runs them.

[Locus Code](code/index.md){ .lh-btn .lh-btn--primary }
[All install options](code/install.md){ .lh-btn .lh-btn--ghost .lh-go }
{ .lh-btns }

</div>
<div class="lh-way__show" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<picture>
<source srcset="code/img/locus-code-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="code/img/locus-code-animated.avif" type="image/avif">
<img class="locus-term__screen" src="code/img/locus-code-poster.png" width="992" height="652" loading="lazy" alt="A terminal. locus -m oci:xai.grok-4.7 opens the start screen of Locus Code: its name, the model oci:xai.grok-4.7, the mode Ask before changes and the project folder. A request is typed: build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b, where three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person; then run it on the telemetry folder. The agent plans three steps, reads the SDK, writes war_room.py and its offline tests, and asks before each command and each edit. Its answer gives the root cause, a deploy that cut a connection pool from 32 to 4, the evidence from the logs, the metrics and the deploys, and the rollback held for a person.">
</picture>
</figure>

A real session, shortened from six minutes.
{ .lh-small .lh-caption }

<div class="lh-cmd lh-cmd--wrap" markdown>

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

</div>

</div>
</div>
<div class="lh-way lh-way--flip" markdown>
<div class="lh-way__copy" markdown>

<p class="lh-kick">Write it</p>

### Locus SDK

The Python library. An agent is a model, its tools and a prompt, as code in your repository. Memory, the multi-agent shapes and the gate in front of an action are added the same way, one argument at a time.

<div class="lh-cmd" markdown>

```bash
pip install "locus-sdk[oci,oracledb]"
```

</div>

[Quickstart](how-to/quickstart.md){ .lh-btn .lh-btn--primary }
[Concepts](concepts/index.md){ .lh-btn .lh-btn--ghost .lh-go }
{ .lh-btns }

</div>
<div class="lh-way__show" markdown>
<div class="lh-win lh-win--num" markdown>

```python title="support_agent.py"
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

    <svg viewBox="0 0 330 276" role="img" aria-label="Three pipelines: a chain of four agents, a question fanned out to three agents and merged, and a writer and a reviewer in a loop"><defs><marker id="lh-s-pipelines" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="2" y="12">SEQUENTIAL</text><text x="2" y="88">PARALLEL</text><text x="2" y="208">LOOP</text></g><g class="n"><rect x="1" y="22" width="66" height="30" rx="8"/><rect x="89" y="22" width="64" height="30" rx="8"/><rect x="175" y="22" width="66" height="30" rx="8"/><rect class="hi" x="263" y="22" width="66" height="30" rx="8"/><rect x="1" y="124" width="66" height="30" rx="8"/><rect x="134" y="100" width="62" height="24" rx="7"/><rect x="134" y="127" width="62" height="24" rx="7"/><rect x="134" y="154" width="62" height="24" rx="7"/><rect class="hi" x="263" y="124" width="66" height="30" rx="8"/><rect x="1" y="220" width="66" height="30" rx="8"/><rect x="132" y="220" width="66" height="30" rx="8"/><rect class="hi" x="263" y="220" width="66" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-pipelines)"><path d="M67 37h20"/><path d="M153 37h20"/><path d="M241 37h20"/><path d="M67 139C100 139 100 112 132 112"/><path d="M67 139h65"/><path d="M67 139C100 139 100 166 132 166"/><path d="M196 112C230 112 230 139 261 139"/><path d="M196 139h65"/><path d="M196 166C230 166 230 139 261 139"/><path d="M67 235h63"/><path d="M198 235h63"/><path d="M165 250C165 272 34 272 34 252" stroke-dasharray="3 3"/></g><g class="nm" text-anchor="middle"><text x="34" y="41.4">research</text><text x="121" y="41.4">draft</text><text x="208" y="41.4">review</text><text class="hit" x="296" y="41.4">publish</text><text x="34" y="143.4">question</text><text x="165" y="116.4">web</text><text x="165" y="143.4">data</text><text x="165" y="170.4">docs</text><text class="hit" x="296" y="143.4">merge</text><text x="34" y="239.4">writer</text><text x="165" y="239.4">reviewer</text><text class="hit" x="296" y="239.4">done</text></g></svg>
    { .lh-figure }

    `SequentialPipeline`, `ParallelPipeline`, `LoopAgent`: chain, fan out, or revise until a reviewer clears.

    [Composition](concepts/multi-agent/composition.md){ .lh-go }

    ```python title="pipeline.py"
    from locus.agent.composition import (
        LoopAgent, ParallelPipeline, SequentialPipeline,
    )

    MAX_DRAFTS = 3

    # In order: each agent reads the output of the one before.
    report = SequentialPipeline(
        agents=[research, draft, review, publish],
    )
    # At once, on one question: the answers are merged.
    probes = ParallelPipeline(agents=[web, data, docs])
    # Again, until the draft carries the approval.
    revise = LoopAgent(agent=writer, max_loops=MAX_DRAFTS,
                       condition=lambda text: "APPROVED" in text)

    result = await report.run(
        "Why did checkout conversion drop last week?"
    )
    ```

=== "Orchestrator and specialists"

    ### Orchestrator and specialists

    <svg viewBox="0 0 330 168" role="img" aria-label="A coordinator delegates a task to three specialists, each with its own tools, and merges their results into one answer"><defs><marker id="lh-s-orchestrator" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="n"><rect x="115" y="22" width="100" height="30" rx="8"/><rect class="hi" x="263" y="22" width="66" height="30" rx="8"/><rect x="8" y="112" width="84" height="30" rx="8"/><rect x="123" y="112" width="84" height="30" rx="8"/><rect x="238" y="112" width="84" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-orchestrator)"><path d="M26 37h87"/><path d="M215 37h46"/></g><g class="w" marker-start="url(#lh-s-orchestrator)" marker-end="url(#lh-s-orchestrator)"><path d="M150 54C150 88 50 76 50 110"/><path d="M165 54v56"/><path d="M180 54C180 88 280 76 280 110"/></g><g class="nm" text-anchor="middle"><text x="165" y="41.4">coordinator</text><text class="hit" x="296" y="41.4">answer</text><text x="50" y="131.4">research</text><text x="165" y="131.4">data</text><text x="280" y="131.4">docs</text></g><g class="sb"><text x="2" y="41" text-anchor="start">task</text><text x="50" y="158" text-anchor="middle">2 tools</text><text x="165" y="158" text-anchor="middle">3 tools</text><text x="280" y="158" text-anchor="middle">1 tool</text><text x="88" y="76" text-anchor="end">delegates</text><text x="242" y="76" text-anchor="start">results</text></g></svg>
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

    <svg viewBox="0 0 330 204" role="img" aria-label="Three agents claim tasks from a shared queue and read and write one shared context; the swarm stops when no task is left or after 12 iterations"><defs><marker id="lh-s-swarm" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="165" y="196" text-anchor="middle">STOPS: NO TASK LEFT, OR 12 ITERATIONS</text></g><g class="n"><rect class="dash" x="110" y="14" width="110" height="30" rx="8"/><rect x="8" y="78" width="84" height="30" rx="8"/><rect x="123" y="78" width="84" height="30" rx="8"/><rect x="238" y="78" width="84" height="30" rx="8"/><rect class="hi" x="60" y="142" width="210" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-swarm)"><path d="M150 44C150 66 50 56 50 76"/><path d="M165 44v32"/><path d="M180 44C180 66 280 56 280 76"/></g><g class="w" marker-start="url(#lh-s-swarm)" marker-end="url(#lh-s-swarm)"><path d="M50 110C50 128 96 122 96 140"/><path d="M165 110v30"/><path d="M280 110C280 128 234 122 234 140"/></g><g class="nm" text-anchor="middle"><text x="165" y="33.4">task queue</text><text x="50" y="97.4">scout</text><text x="165" y="97.4">analyst</text><text x="280" y="97.4">writer</text><text class="hit" x="165" y="161.4">shared context</text></g><g class="sb"><text x="84" y="52" text-anchor="end">claims</text></g></svg>
    { .lh-figure }

    Peers with no supervisor: each claims tasks from a shared queue by capability and writes its findings to a shared context, with a hard stop.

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

    result = await swarm.execute(
        initial_task="Research why checkout conversion dropped.",
    )
    ```

=== "Handoff"

    ### Handoff

    <svg viewBox="0 0 330 164" role="img" aria-label="A case escalates from triage at level 1 to billing at level 2 to accounts at level 3, and the typed context travels with it"><defs><marker id="lh-s-handoff" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="2" y="116">L1</text><text x="124" y="64">L2</text><text x="247" y="12">L3</text></g><g class="n"><rect x="1" y="124" width="80" height="30" rx="8"/><rect x="124" y="72" width="80" height="30" rx="8"/><rect x="247" y="20" width="82" height="30" rx="8"/><rect class="hi" x="108" y="122" width="60" height="18" rx="9"/><rect class="hi" x="231" y="70" width="60" height="18" rx="9"/></g><g class="w" marker-end="url(#lh-s-handoff)"><path d="M81 139C108 139 98 87 122 87"/><path d="M204 87C231 87 221 35 245 35"/></g><g class="nm" text-anchor="middle"><text x="41" y="143.4">triage</text><text x="164" y="91.4">billing</text><text x="288" y="39.4">accounts</text></g><g class="sb"><text class="hit" x="138" y="134.6" text-anchor="middle">context</text><text class="hit" x="261" y="82.6" text-anchor="middle">context</text></g></svg>
    { .lh-figure }

    Tiered escalation with typed context: L1 to L2 to L3, nothing lost in between.

    [Handoff](concepts/multi-agent/handoff.md){ .lh-go }

    ```python title="handoff.py"
    from locus.multiagent import HandoffReason, create_handoff_manager

    triage.can_escalate_to = [billing.id, accounts.id]
    manager = create_handoff_manager(
        agents=[triage, billing, accounts],
    )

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

    <svg viewBox="0 0 330 126" role="img" aria-label="A graph from START through plan, investigate and review to END; review sends the run back to investigate while confidence is below 0.85"><defs><marker id="lh-s-graph" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="2" y="22">START</text></g><g class="n"><rect x="34" y="34" width="48" height="30" rx="8"/><rect x="102" y="34" width="86" height="30" rx="8"/><rect x="208" y="34" width="56" height="30" rx="8"/><rect class="hi" x="284" y="34" width="45" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-graph)"><path d="M15 49h17"/><path d="M82 49h18"/><path d="M188 49h18"/><path d="M264 49h18"/><path d="M236 66C236 98 145 98 145 68" stroke-dasharray="3 3"/></g><g class="w"><circle class="dot" cx="8" cy="49" r="5"/></g><g class="nm" text-anchor="middle"><text x="58" y="53.4">plan</text><text x="145" y="53.4">investigate</text><text x="236" y="53.4">review</text><text class="hit k" x="306.5" y="53.4">END</text></g><g class="sb"><text x="327" y="24" text-anchor="end">0.85 or more</text><text x="190" y="112" text-anchor="middle">confidence below 0.85</text></g></svg>
    { .lh-figure }

    Nodes, edges, reducers, `Send` fan-out, interrupts for a human, and checkpointed state.

    [StateGraph](concepts/multi-agent/graph.md){ .lh-go }

    ```python title="graph.py"
    from locus.multiagent import END, START, StateGraph

    CONFIDENT = 0.85

    def after_review(state: dict) -> str:
        sure = state.get("confidence", 0.0) >= CONFIDENT
        return END if sure else "investigate"

    graph = StateGraph(state_schema=ResearchState)
    graph.add_node("plan", plan)
    graph.add_node("investigate", investigate)
    graph.add_node("review", review)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "investigate")
    graph.add_edge("investigate", "review")
    graph.add_conditional_edges("review", after_review)

    app = graph.compile()
    result = app.run_sync({"prompt": "Why did conversion drop?"})
    ```

=== "Debate and critic loops"

    ### Debate and critic loops

    <svg viewBox="0 0 330 232" role="img" aria-label="A debate: pro and con each add to the case for three rounds, and a judge returns a verdict. A critic loop: a critic sends a draft back until its claims are proven, then it ships"><defs><marker id="lh-s-debate" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="2" y="12">DEBATE</text><text x="2" y="146">CRITIC</text></g><g class="n"><rect x="1" y="24" width="66" height="30" rx="8"/><rect class="dash" x="113" y="24" width="104" height="30" rx="8"/><rect x="263" y="24" width="66" height="30" rx="8"/><rect x="132" y="80" width="66" height="30" rx="8"/><rect class="hi" x="263" y="80" width="66" height="30" rx="8"/><rect x="1" y="158" width="66" height="30" rx="8"/><rect x="132" y="158" width="66" height="30" rx="8"/><rect class="hi" x="263" y="158" width="66" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-debate)"><path d="M165 54v24"/><path d="M198 95h63"/><path d="M67 173h63"/><path d="M198 173h63"/><path d="M165 188C165 210 34 210 34 190" stroke-dasharray="3 3"/></g><g class="w" marker-start="url(#lh-s-debate)" marker-end="url(#lh-s-debate)"><path d="M69 39h42"/><path d="M219 39h42"/></g><g class="nm" text-anchor="middle"><text x="34" y="43.4">pro</text><text x="165" y="43.4">case</text><text x="296" y="43.4">con</text><text x="165" y="99.4">judge</text><text class="hit" x="296" y="99.4">Verdict</text><text x="34" y="177.4">draft</text><text x="165" y="177.4">critic</text><text class="hit" x="296" y="177.4">ship</text></g><g class="sb"><text x="165" y="16" text-anchor="middle">3 rounds</text><text x="100" y="224" text-anchor="middle">rejects unproven claims</text></g></svg>
    { .lh-figure }

    Two debaters and a judge, or a skeptical reviewer that rejects unproven claims before they ship.

    [Notebook 26: Debate with a judge](notebooks/notebook_26_debate_with_judge.md){ .lh-go }

    ```python title="debate.py"
    from pydantic import BaseModel
    from locus.agent import Agent

    ROUNDS = 3

    class Verdict(BaseModel):
        incident: bool
        reasoning: str

    pro = Agent(model=model, system_prompt="Argue it is an incident.")
    con = Agent(model=model, system_prompt="Argue it is noise.")
    judge = Agent(model=model, output_schema=Verdict)

    debate = "p99 latency spike, with autoscaling churn"
    for _ in range(ROUNDS):
        debate += "\n" + (await pro.arun(debate)).message
        debate += "\n" + (await con.arun(debate)).message

    verdict = (await judge.arun(debate)).parsed
    ```

=== "Cognitive router"

    ### Cognitive router

    <svg viewBox="0 0 330 152" role="img" aria-label="A task becomes a GoalFrame, the router picks one of eight protocols, and the protocol is compiled onto three agents that run in parallel"><defs><marker id="lh-s-router" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="64" y="146">EXTRACT</text><text x="172" y="146">1 OF 8</text><text x="256" y="146">COMPILE</text></g><g class="n"><rect x="1" y="52" width="44" height="30" rx="8"/><rect x="64" y="52" width="88" height="30" rx="8"/><rect x="172" y="27" width="16" height="16" rx="4"/><rect x="193" y="27" width="16" height="16" rx="4"/><rect x="172" y="48" width="16" height="16" rx="4"/><rect class="hi" x="193" y="48" width="16" height="16" rx="4"/><rect x="172" y="69" width="16" height="16" rx="4"/><rect x="193" y="69" width="16" height="16" rx="4"/><rect x="172" y="90" width="16" height="16" rx="4"/><rect x="193" y="90" width="16" height="16" rx="4"/><rect x="256" y="21" width="73" height="24" rx="7"/><rect x="256" y="55" width="73" height="24" rx="7"/><rect x="256" y="89" width="73" height="24" rx="7"/></g><g class="w" marker-end="url(#lh-s-router)"><path d="M45 67h17"/><path d="M152 67h17"/><path d="M211 67C236 67 232 33 254 33"/><path d="M211 67h43"/><path d="M211 67C236 67 232 101 254 101"/></g><g class="nm" text-anchor="middle"><text x="23" y="71.4">task</text><text x="108" y="71.4">GoalFrame</text><text x="292.5" y="37.4">probe 1</text><text x="292.5" y="71.4">probe 2</text><text x="292.5" y="105.4">probe 3</text></g><g class="sb"><text x="190" y="124" text-anchor="middle">specialist_fanout</text></g></svg>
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

    <svg viewBox="0 0 330 166" role="img" aria-label="An agent in your process is exposed by an A2AServer and exchanges calls with an agent in another process over JSON-RPC, HTTP+JSON or gRPC"><defs><marker id="lh-s-a2a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="2" y="12">YOUR PROCESS</text><text x="201" y="12">THEIR PROCESS</text><text x="165" y="156" text-anchor="middle">JSON-RPC · HTTP+JSON · GRPC</text></g><g class="n"><rect class="dash" x="1" y="22" width="128" height="112" rx="10"/><rect class="dash" x="201" y="22" width="128" height="112" rx="10"/><rect x="19" y="36" width="92" height="30" rx="8"/><rect class="hi" x="19" y="92" width="92" height="30" rx="8"/><rect x="219" y="63" width="92" height="30" rx="8"/></g><g class="w" marker-start="url(#lh-s-a2a)" marker-end="url(#lh-s-a2a)"><path d="M65 68v22"/><path d="M113 107C160 107 170 78 217 78"/></g><g class="nm" text-anchor="middle"><text x="65" y="55.4">research</text><text class="hit" x="65" y="111.4">A2AServer</text><text x="265" y="82.4">their agent</text></g></svg>
    { .lh-figure }

    Cross-process agents as spec-compliant peers: expose yours, call theirs, same tool contract.

    [A2A](concepts/multi-agent/a2a.md){ .lh-go }

    ```python title="a2a_server.py"
    import os

    from locus.a2a import A2AServer

    server = A2AServer(
        agent=research_agent,
        name="research",
        url="https://research.example.com",
        transports=["JSONRPC", "HTTP+JSON", "GRPC"],
        grpc_port=7422,
        api_key=os.environ["RESEARCH_A2A_KEY"],
    )
    server.run(port=7421)
    ```

=== "DeepAgent and research"

    ### DeepAgent and research

    <svg viewBox="0 0 330 118" role="img" aria-label="A deep agent plans, explores, validates and reports; grounding is checked every turn, the run goes back to explore while confidence is below 0.85, and the report gets a grounding evaluation"><defs><marker id="lh-s-deepagent" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path class="ah" d="M0 0l10 5-10 5z"/></marker></defs><g class="cap"><text x="85" y="12">GROUNDED EVERY TURN</text></g><g class="n"><rect x="1" y="32" width="54" height="30" rx="8"/><rect x="85" y="32" width="66" height="30" rx="8"/><rect x="181" y="32" width="66" height="30" rx="8"/><rect class="hi" x="273" y="32" width="56" height="30" rx="8"/></g><g class="w" marker-end="url(#lh-s-deepagent)"><path d="M55 47h28"/><path d="M151 47h28"/><path d="M247 47h24"/><path d="M214 64C214 94 118 94 118 66" stroke-dasharray="3 3"/></g><g class="w"><path d="M85 26v-6h162v6"/><path d="M301 62v30" stroke-dasharray="3 3"/></g><g class="nm" text-anchor="middle"><text x="28" y="51.4">plan</text><text x="118" y="51.4">explore</text><text x="214" y="51.4">validate</text><text class="hit" x="301" y="51.4">report</text></g><g class="sb"><text x="166" y="108" text-anchor="middle">below 0.85</text><text x="327" y="108" text-anchor="end">grounding evaluation</text></g></svg>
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

    flow = StateGraph(name="incident-runbook")  # earlier nodes: the notebook
    flow.add_node("page_human", page_human).add_node("auto_mitigate", mitigate)
    flow.add_edge("page_human", "auto_mitigate")
    flow.add_conditional_edges("synthesize", severity_gate)
    run = await flow.execute({"symptom": "checkout p99 latency 8x, 12% 503s"})
    if run.interrupt:  # paused at page_human until a human answers
        run = await flow.execute(Command(resume="yes", update=run.final_state))
    ```

=== "Contract review"

    Reviewers read a vendor data-processing agreement. While any blocker is open the run pauses for counsel, then reviews the redline again. The sign-off is a `ContractDecision`, validated against the schema: never an unvalidated record.

    <svg viewBox="0 0 464 250" role="img" aria-label="A legal reviewer lists blockers; while any is open the run pauses for counsel and reviews again; with none open the sign-off returns a validated ContractDecision"><defs><marker id="lh-u1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ah" d="M0 0l10 5-10 5z"/></marker><marker id="lh-u2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path class="ahm" d="M0 0l10 5-10 5z"/></marker></defs><rect class="n" x="6" y="20" width="98" height="46" rx="10"/><text class="nm" x="55" y="40" text-anchor="middle">DPA clauses</text><text class="sb" x="55" y="55" text-anchor="middle">the agreement</text><rect class="n" x="134" y="20" width="110" height="46" rx="10"/><text class="nm" x="189" y="40" text-anchor="middle">legal</text><text class="sb" x="189" y="55" text-anchor="middle">lists blockers</text><rect class="n dash" x="280" y="20" width="166" height="46" rx="23"/><text class="mo2" x="363" y="47" text-anchor="middle">negotiation_gate</text><rect class="n am" x="134" y="118" width="110" height="46" rx="10"/><text class="nm" x="189" y="138" text-anchor="middle">negotiate</text><text class="sb amt" x="189" y="153" text-anchor="middle">pauses for counsel</text><rect class="n" x="308" y="118" width="110" height="46" rx="10"/><text class="nm" x="363" y="138" text-anchor="middle">dpo</text><text class="sb" x="363" y="153" text-anchor="middle">sign-off</text><rect class="n hi" x="268" y="196" width="190" height="48" rx="10"/><text class="mo2 hit" x="363" y="216" text-anchor="middle">ContractDecision</text><text class="sb hit" x="363" y="232" text-anchor="middle">validated against the schema</text><g class="w" marker-end="url(#lh-u1)"><path d="M104 43h28"/><path d="M244 43h34"/><path d="M363 66v50"/><path d="M363 164v30"/></g><path class="w amw" d="M306 66C306 141 286 141 247 141" marker-end="url(#lh-u2)"/><path class="w amw" d="M160 118V69" stroke-dasharray="3 3" marker-end="url(#lh-u2)"/><text class="lb" x="292" y="100" text-anchor="end">blockers open</text><text class="lb" x="152" y="97" text-anchor="end">review again</text><text class="lb" x="371" y="95">none open</text></svg>
    { .lh-fig }

    [Notebook 79: Contract review](notebooks/notebook_79_contract_review.md){ .lh-go }

    ```python title="contract_review.py"
    from typing import Literal

    from pydantic import BaseModel
    from locus.agent import Agent

    class ContractDecision(BaseModel):
        open_blockers: list[str]
        decision: Literal["signed", "rejected", "abandoned"]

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
