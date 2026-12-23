---
title: Locus Code
description: "Locus Code is the coding agent of the Locus SDK, in your terminal: it reads a codebase, edits files, runs commands, asks first, and builds agents on the SDK."
hide:
  - navigation
  - toc
---

<div class="lh lh--code" markdown>

<section class="lh-hero" markdown>
<div class="lh-wrap" markdown>
<div class="lh-row lh-row--mid" markdown>
<div class="lh-hero__copy" markdown>

<p class="lh-legal">Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK</p>

[**Built on** the Locus SDK, Oracle's agentic harness <i aria-hidden="true">→</i>](../index.md){ .lh-pill }

# Describe the workflow. <span class="accent">It builds the agents.</span>

A coding agent in your terminal that asks before it changes anything. Sign in with Oracle Cloud, ask for a workflow, and it writes the agents on the Locus SDK, then runs them.
{ .lh-lead }

[Quickstart](quickstart.md){ .lh-btn .lh-btn--primary }
[Documentation](overview.md){ .lh-btn }
[GitHub](https://github.com/oracle/locus/tree/main/locus-code){ .lh-btn .lh-btn--ghost .lh-btn--github }
{ .lh-btns }

<span>Built inside Oracle</span> <i></i> <span>Open source (UPL-1.0)</span> <i></i> <span>macOS, Linux, Windows</span>
{ .lh-meta }

</div>
<div class="lh-col" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<picture>
<source srcset="img/locus-code-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="img/locus-code-animated.avif" type="image/avif">
<img class="locus-term__screen" src="img/locus-code-poster.png" width="992" height="652" alt="A terminal. locus -m oci:xai.grok-4.7 opens the start screen of Locus Code: its name, the model oci:xai.grok-4.7, the mode Ask before changes and the project folder. A request is typed: build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b, where three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person; then run it on the telemetry folder. The agent plans three steps, reads the SDK, writes war_room.py and its offline tests, and asks before each command and each edit. Its answer gives the root cause, a deploy that cut a connection pool from 32 to 4, the evidence from the logs, the metrics and the deploys, and the rollback held for a person.">
</picture>
</figure>

A recorded session on a model in Oracle Cloud. The six minutes between the request and the answer are shortened to one picture for each question the agent asked.
{ .lh-small .lh-caption }

</div>
</div>
<div class="lh-get" markdown>

=== "macOS, Linux"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

    Recommended. The download brings its own Python and Node.js and needs no administrator.
    { .lh-get__note }

=== "Windows"

    ```powershell
    irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
    ```

    In PowerShell. The download brings its own Python and Node.js.
    { .lh-get__note }

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.5/locus-code-0.1.5.tgz
    ```

    Needs Node.js 22 or later, and Python 3.11 or later or uv.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .lh-get__note }

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.5/locus_code-0.1.5-py3-none-any.whl
    ```

    Needs Python 3.11 or later, and Node.js 22 or later for the interface.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .lh-get__note }

</div>
</div>
</section>

<section class="lh-band lh-band--sand" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">Start</p>

## From install to a first change

</div>
<div class="lh-step" markdown>
<div class="lh-step__copy" markdown>

<p class="lh-step__no">1</p>

### Install it

One line in a terminal. It ends by telling you how to start: `cd your-project && locus`.

[Install, by operating system](install.md){ .lh-go }

</div>
<div class="lh-step__show" markdown>

<figure class="locus-term lh-crop">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>terminal</b></div>
<img class="locus-term__screen" src="img/start-poster.png" width="992" height="834" loading="lazy" alt="A terminal after an install. The installer's last lines read: Start it in a project: cd your-project and locus. Then locus --version prints the version of Locus Code and of the Locus SDK, and locus opens a welcome screen and a menu named Sign in that asks which provider to connect.">
</figure>

The installer's last lines say how to start.
{ .lh-notice }

</div>
</div>
<div class="lh-step" markdown>
<div class="lh-step__copy" markdown>

<p class="lh-step__no">2</p>

### Sign in with Oracle Cloud

The first `locus` asks which model to use. Choose your Oracle Cloud profile, a region, a model. An API key or an endpoint of your own works too. Nothing is stored until a sign-in works.

[Connect a model, every way in](connect.md){ .lh-go }

</div>
<div class="lh-step__show" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Sign in with Oracle Cloud</b></div>
<picture>
<source srcset="img/oci-signin-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="img/oci-signin-animated.avif" type="image/avif">
<img class="locus-term__screen" src="img/oci-signin-poster.png" width="992" height="652" loading="lazy" alt="A terminal. After locus login oci, a dialog named OCI profile lists the profile locus-code, browser sign-in, us-ashburn-1, and New browser sign-in. The profile locus-code is chosen and checked. A dialog named Models region offers us-chicago-1 first, where most Generative AI models are. The compartment is answered with The tenancy. A dialog named Model offers four models, and openai.gpt-oss-120b is chosen. Then: Connected OCI Generative AI with the profile locus-code. Sessions start on oci:openai.gpt-oss-120b.">
</picture>
</figure>

The last line names the model that sessions start on.
{ .lh-notice }

</div>
</div>
<div class="lh-step" markdown>
<div class="lh-step__copy" markdown>

<p class="lh-step__no">3</p>

### Ask for something

"Add volume discounts: 5% from 50 units, 10% from 100, 15% from 500. Test the boundaries." It reads the code, shows each change and waits for your answer, then runs the tests and the linter.

[Quickstart](quickstart.md){ .lh-go }

</div>
<div class="lh-step__show" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<picture>
<source srcset="img/first-session-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="img/first-session-animated.avif" type="image/avif">
<img class="locus-term__screen" src="img/first-session-poster.png" width="992" height="652" loading="lazy" alt="A Locus Code session on oci:google.gemini-2.5-pro, from its start screen. It answers what the project does. Then the request: add volume discounts of 5% from 50 units, 10% from 100 and 15% from 500, and test the boundaries. Each edit to pricing.py and to its tests is shown as a diff and approved, and each command asks before it runs. Two expected totals in the new tests are corrected, and the session ends with seven tests, the linter and the formatter passing.">
</picture>
</figure>

Each change is shown as a diff and waits for an answer.
{ .lh-notice }

</div>
</div>
</div>
</section>

<section class="lh-band" markdown>
<div class="lh-wrap" markdown>
<div class="lh-head lh-head--center" markdown>

<p class="lh-eyebrow">What it does</p>

## A coding agent you can hand real work

</div>
<div class="lh-bento" markdown>
<div class="lh-card lh-tile lh-tile--big" markdown>

### Asks before it changes anything

Reading never asks. A file change shows its diff, a command shows its line, and both wait for you. Modes from plan-only to automatic, rules, a hash-chained audit log.

[Permissions](permissions.md){ .lh-go }

<div class="lh-tile__show lh-tile__show--shot"><img src="img/first-change.png" width="992" height="652" loading="lazy" alt="A dialog of Locus Code named Edit file: Update pricing.py, 17 additions, 1 removal. The change is shown as a diff. The added lines, in green, name a constant NO_DISCOUNT and a typed table VOLUME_DISCOUNTS of three tiers, 15% from 500 units, 10% from 100 and 5% from 50, and begin a function discount_rate. It asks: Do you want to proceed? 1. Yes. 2. Yes, and accept edits for the rest of this session. 3. No, and tell the agent what to do instead."></div>

</div>
<div class="lh-card lh-tile lh-tile--big" markdown>

### Works like a colleague

Subagents with their own context, several at once or [in the background](background.md), saved [teams and workflows](teams.md), loops, [goals](goals.md), a check of the answer.

[Working with the agent](working.md){ .lh-go }

<div class="lh-tile__show lh-tile__show--draw">
<svg viewBox="0 0 520 250" role="img" aria-label="The agent hands parts of the work to three subagents, one of them in the background, and joins their answers">
<defs><marker id="lh-b1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto"><path d="M0 0l10 5-10 5z" fill="#6c717c"/></marker></defs>
<rect x="8" y="96" width="120" height="58" rx="13" fill="#2a1917" stroke="#c74634" stroke-width="1.5"/><text x="68" y="121" fill="#fff" font-size="14" font-weight="650" text-anchor="middle">The agent</text><text x="68" y="140" fill="#f08d7d" font-size="11.5" text-anchor="middle" class="mono">your session</text>
<g fill="none" stroke="#6c717c" stroke-width="1.4" marker-end="url(#lh-b1)"><path d="M128 114C168 114 160 44 198 44"/><path d="M128 125h70"/><path d="M128 136C168 136 160 206 198 206" stroke-dasharray="4 4"/></g>
<rect x="202" y="16" width="150" height="56" rx="12" fill="#1b1d24" stroke="#343843"/><text x="220" y="40" fill="#fff" font-size="13.5" font-weight="600">Subagent</text><text x="220" y="58" fill="#a0a5af" font-size="12">reads the tests</text>
<rect x="202" y="97" width="150" height="56" rx="12" fill="#1b1d24" stroke="#343843"/><text x="220" y="121" fill="#fff" font-size="13.5" font-weight="600">Subagent</text><text x="220" y="139" fill="#a0a5af" font-size="12">reviews the change</text>
<rect x="202" y="178" width="150" height="56" rx="12" fill="#15171c" stroke="#343843" stroke-dasharray="5 4"/><text x="220" y="202" fill="#fff" font-size="13.5" font-weight="600">Subagent</text><text x="220" y="220" fill="#a0a5af" font-size="12">in the background</text>
<g fill="none" stroke="#6c717c" stroke-width="1.4" marker-end="url(#lh-b1)"><path d="M352 44C392 44 380 114 418 114"/><path d="M352 125h66"/><path d="M352 206C392 206 380 136 418 136" stroke-dasharray="4 4"/></g>
<rect x="422" y="96" width="90" height="58" rx="13" fill="#1b1d24" stroke="#343843"/><text x="467" y="130" fill="#fff" font-size="13.5" font-weight="600" text-anchor="middle">One answer</text>
</svg>
</div>

</div>
<div class="lh-card lh-tile" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.6 2.4 2.6 14.6 0 17M12 3.5c-2.6 2.4-2.6 14.6 0 17"/></svg></span>

### Reaches what you work with

Code intelligence, the web, a browser, pictures, memory across sessions, your own systems through [MCP servers](mcp.md).

[What the agent can reach](tools.md){ .lh-go }

</div>
<div class="lh-card lh-tile" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4.5h10.5a3 3 0 0 1 3 3v12H8a3 3 0 0 1-3-3v-12z"/><path d="M9 9h6M9 13h4"/></svg></span>

### Learns your procedures

[Skills](skills.md), [hooks](hooks.md), [subagents](subagents.md) of your own, project instructions a team checks in.

[Instructions and memory](memory.md){ .lh-go }

</div>
<div class="lh-card lh-tile" markdown>

<span class="lh-badge" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7.5h9M4 12h16M4 16.5h9"/><path d="M16.5 5.5l3 2-3 2M16.5 14.5l3 2-3 2"/></svg></span>

### Runs without you, too

One prompt in a script or a pipeline, the answer as JSON in a shape you name, a score that fails a build when it drops.

[Scripts and pipelines](automation.md){ .lh-go }

</div>
</div>
</div>
</section>

<section class="lh-band lh-band--stage" markdown>
<div class="lh-wrap lh-row lh-row--mid lh-row--wide" markdown>
<div class="lh-team__copy" markdown>

<p class="lh-eyebrow">Builds agents on the Locus SDK</p>

## One request, a team of agents

Locus Code knows the harness it runs on: the SDK's guide and source are at hand, matched to the installed version.
{ .lh-sub }

<div class="lh-quote" markdown>

<p class="lh-quote__who">The request</p>

<span class="lh-quote__mark" aria-hidden="true">&gt;</span> Build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b: three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person. Then run it on telemetry/.

</div>

[The request and the file it wrote](building-agents.md#one-request-a-team){ .lh-go }

</div>
<div class="lh-col" markdown>
<div class="lh-dia">
<svg class="lh-dia__tall" viewBox="0 0 340 372" role="img" aria-label="The team it built: three specialists side by side, a commander, and a rollback that waits for a person">
<defs><marker id="lh-t1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0l10 5-10 5z" fill="#6c717c"/></marker><marker id="lh-t2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0l10 5-10 5z" fill="#e0aa48"/></marker></defs>
<text x="8" y="16" fill="#8f95a1" font-size="10.5" font-weight="600" letter-spacing="1.3" class="mono">PARALLELPIPELINE</text>
<rect x="6" y="26" width="328" height="86" rx="15" fill="none" stroke="#343843" stroke-dasharray="5 5"/>
<rect x="18" y="40" width="94" height="58" rx="12" fill="#1b1d24" stroke="#343843"/><text x="32" y="65" fill="#fff" font-size="14" font-weight="600">Logs</text><text x="32" y="84" fill="#a0a5af" font-size="12">specialist</text>
<rect x="123" y="40" width="94" height="58" rx="12" fill="#1b1d24" stroke="#343843"/><text x="137" y="65" fill="#fff" font-size="14" font-weight="600">Metrics</text><text x="137" y="84" fill="#a0a5af" font-size="12">specialist</text>
<rect x="228" y="40" width="94" height="58" rx="12" fill="#1b1d24" stroke="#343843"/><text x="242" y="65" fill="#fff" font-size="14" font-weight="600">Deploys</text><text x="242" y="84" fill="#a0a5af" font-size="12">specialist</text>
<g fill="none" stroke="#6c717c" stroke-width="1.5" marker-end="url(#lh-t1)"><path d="M65 98C65 136 150 118 150 152"/><path d="M170 98V152"/><path d="M275 98C275 136 190 118 190 152"/></g>
<rect x="85" y="156" width="170" height="76" rx="16" fill="#2a1917" stroke="#c74634" stroke-width="1.6"/><text x="170" y="190" fill="#fff" font-size="16" font-weight="700" text-anchor="middle">Commander</text><text x="170" y="212" fill="#f08d7d" font-size="12" text-anchor="middle" class="mono">Agent</text>
<path d="M170 232V268" stroke="#e0aa48" stroke-width="1.8" marker-end="url(#lh-t2)"/>
<rect x="65" y="272" width="210" height="92" rx="16" fill="#2a2110" stroke="#e0aa48" stroke-width="1.5"/><text x="170" y="304" fill="#fff" font-size="15" font-weight="700" text-anchor="middle">Rollback</text><text x="170" y="326" fill="#d9c08a" font-size="12.5" text-anchor="middle">waits for a person</text><text x="170" y="346" fill="#e0aa48" font-size="11" text-anchor="middle" class="mono">gate_tool</text>
</svg>
<svg class="lh-dia__wide" viewBox="0 0 640 300" role="img" aria-label="The team it built: three specialists side by side, a commander, and a rollback that waits for a person">
<defs><marker id="lh-c1" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0l10 5-10 5z" fill="#6c717c"/></marker><marker id="lh-c2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0l10 5-10 5z" fill="#e0aa48"/></marker></defs>
<text x="8" y="20" fill="#8f95a1" font-size="11" font-weight="600" letter-spacing="1.4" class="mono">PARALLELPIPELINE</text>
<rect x="8" y="32" width="170" height="236" rx="16" fill="none" stroke="#343843" stroke-dasharray="5 5"/>
<rect x="24" y="50" width="138" height="54" rx="12" fill="#1b1d24" stroke="#343843"/><text x="42" y="74" fill="#fff" font-size="14" font-weight="600">Logs</text><text x="42" y="92" fill="#a0a5af" font-size="12">specialist</text>
<rect x="24" y="123" width="138" height="54" rx="12" fill="#1b1d24" stroke="#343843"/><text x="42" y="147" fill="#fff" font-size="14" font-weight="600">Metrics</text><text x="42" y="165" fill="#a0a5af" font-size="12">specialist</text>
<rect x="24" y="196" width="138" height="54" rx="12" fill="#1b1d24" stroke="#343843"/><text x="42" y="220" fill="#fff" font-size="14" font-weight="600">Deploys</text><text x="42" y="238" fill="#a0a5af" font-size="12">specialist</text>
<g fill="none" stroke="#6c717c" stroke-width="1.5" marker-end="url(#lh-c1)"><path d="M162 77C210 77 200 140 244 140"/><path d="M162 150h82"/><path d="M162 223C210 223 200 160 244 160"/></g>
<rect x="248" y="110" width="150" height="80" rx="16" fill="#2a1917" stroke="#c74634" stroke-width="1.6"/><text x="323" y="146" fill="#fff" font-size="16" font-weight="700" text-anchor="middle">Commander</text><text x="323" y="168" fill="#f08d7d" font-size="12" text-anchor="middle" class="mono">Agent</text>
<path d="M398 150h58" stroke="#e0aa48" stroke-width="1.8" marker-end="url(#lh-c2)"/>
<rect x="460" y="110" width="172" height="80" rx="16" fill="#2a2110" stroke="#e0aa48" stroke-width="1.5"/><text x="546" y="142" fill="#fff" font-size="15" font-weight="700" text-anchor="middle">Rollback</text><text x="546" y="163" fill="#d9c08a" font-size="12" text-anchor="middle">waits for a person</text><text x="546" y="180" fill="#e0aa48" font-size="11" text-anchor="middle" class="mono">gate_tool</text>
</svg>
</div>
<div class="lh-moments" markdown>
<div class="lh-moment" markdown>

### Describe it

One request, in your words.

</div>
<div class="lh-moment" markdown>

### It writes it

One file on the SDK: a `ParallelPipeline` of three agents, a commander `Agent`, the rollback behind `gate_tool`. It shows the file and asks before it writes.

</div>
<div class="lh-moment" markdown>

### It runs it

On a real model: the root cause is named, the rollback is held for a person, and the audit chain checks out.

</div>
</div>
</div>
</div>
</section>

<section class="lh-band" markdown>
<div class="lh-wrap lh-row lh-row--mid lh-row--wide lh-row--rev" markdown>
<div class="lh-col" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<img class="locus-term__screen" src="img/sign-in-menu.png" width="992" height="652" loading="lazy" alt="The welcome screen of Locus Code and a menu named Sign in: Which provider do you want to connect? Others can be typed by name. OCI Generative AI is first: models with an Oracle session or API key. Then OCI Dedicated AI Cluster, your own endpoints with the same sign-in; hosted providers with an API key; Another endpoint, a URL and a key; and Other.">
</figure>

</div>
<div class="lh-models__copy" markdown>

<p class="lh-eyebrow">Models</p>

## Runs on your models

Each way in is connected step by step. Pick the model per session.
{ .lh-sub }

<div class="lh-ways" markdown>

[**Oracle Cloud** Models with an Oracle session or API key.](connect.md#oracle-cloud-oci-generative-ai){ .lh-way .lh-way--first }

[**Dedicated AI Cluster** Your own endpoints, with the same sign-in.](connect.md#a-dedicated-ai-cluster){ .lh-way }

[**An API key** A hosted provider, such as OpenAI.](connect.md#openai){ .lh-way }

[**Another endpoint** A gateway, a proxy or a local server.](connect.md#a-gateway-or-another-endpoint){ .lh-way }

</div>

[Connect a model](connect.md){ .lh-go }

</div>
</div>
</section>

<section class="lh-band lh-band--sand" markdown>
<div class="lh-wrap lh-row lh-row--docs" markdown>
<div class="lh-sdk__copy" markdown>

<p class="lh-eyebrow">Built on the Locus SDK</p>

## Not a separate engine

Each thing it does in a session is a part of the SDK, the same part an agent of yours uses. A hook, a skill or a permission rule works the same way in an agent you ship.
{ .lh-sub }

[`Agent` and its loop](../concepts/agent-loop.md){ .lh-chip }
[The coding harness](../harness.md){ .lh-chip }
[The control layer](../concepts/control-layer.md){ .lh-chip }
[Subagents](../concepts/multi-agent.md){ .lh-chip }
[Hooks](../concepts/hooks.md){ .lh-chip }
[Skills](../concepts/skills.md){ .lh-chip }
[The MCP client](../concepts/mcp.md){ .lh-chip }
[Checkpointers](../concepts/checkpointers.md){ .lh-chip }
[GSAR](../concepts/gsar.md){ .lh-chip }
[Model providers](../concepts/models.md){ .lh-chip }
{ .lh-chips }

[How Locus Code is built](how-it-works.md#built-on-the-locus-sdk){ .lh-go }

</div>
<div class="lh-col" markdown>
<div class="lh-grid lh-grid--3 lh-docs" markdown>
<div class="lh-card lh-doc" markdown>

<p class="lh-kick">Start here</p>

### [Get started](overview.md#get-started)

- [Overview](overview.md)
- [Quickstart](quickstart.md)
- [Install](install.md)
- [Connect a model](connect.md)
- [Signing in, models and cost](models.md)
- [Common tasks](workflows.md)

</div>
<div class="lh-card lh-doc" markdown>

<p class="lh-kick">By subject</p>

### [Guides](guides/index.md)

- [Understand it](guides/index.md#understand-it)
- [Work with it](guides/index.md#work-with-it)
- [Longer work](guides/index.md#longer-work)
- [Extend it](guides/index.md#extend-it)
- [Stay in control](guides/index.md#stay-in-control)
- [Automate](guides/index.md#automate)

</div>
<div class="lh-card lh-doc" markdown>

<p class="lh-kick">Look it up</p>

### [Reference](reference/index.md)

- [CLI reference](cli.md)
- [Slash commands](commands.md)
- [Settings](settings.md)
- [Tools reference](tools-reference.md)
- [Troubleshooting](troubleshooting.md)
- [Release notes](releases.md)

</div>
</div>
</div>
</div>
</section>

<section class="lh-closing" markdown>
<div class="lh-wrap" markdown>

## Install it and ask your first question

<div class="lh-cmd lh-cmd--long" markdown>

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

</div>

[Quickstart](quickstart.md){ .lh-btn .lh-btn--primary }
[Install on Windows](install.md#windows){ .lh-btn }
{ .lh-btns }

</div>
</section>

</div>
