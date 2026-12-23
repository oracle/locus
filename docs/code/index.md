---
title: Locus Code
description: "Locus Code is the coding agent of the Locus SDK, in your terminal: it reads a codebase, edits files, runs commands, asks first, and builds agents on the SDK."
hide:
  - navigation
  - toc
---

<div class="locus-hero locus-hero--demo locus-hero--product" markdown>
<div class="locus-hero__copy" markdown>

[**Built on** the Locus SDK, Oracle's agentic harness →](../index.md){ .locus-pill }

# Describe the workflow. <span class="accent">It builds the agents.</span>

Locus Code is a coding agent in your terminal. It reads a codebase, edits files, runs commands, and asks before it changes anything. Ask it for a workflow and it writes the agents on the Locus SDK, then runs them.

[Quickstart](quickstart.md){ .md-button .md-button--primary }
[Documentation](overview.md){ .md-button }
[GitHub](https://github.com/oracle/locus/tree/main/locus-code){ .md-button }

Built inside Oracle · Open source (<span class="locus-nowrap">UPL-1.0</span>)
{ .locus-hero__meta }

</div>

<div class="locus-hero__demo" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<picture>
<source srcset="img/locus-code-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="img/locus-code-animated.avif" type="image/avif">
<img class="locus-term__screen" src="img/locus-code-poster.png" width="992" height="652" alt="A terminal. locus -m oci:xai.grok-4.7 opens the start screen of Locus Code: its name, the model oci:xai.grok-4.7, the mode Ask before changes and the project folder. A request is typed: build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b, where three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person; then run it on the telemetry folder. The agent plans three steps, reads the SDK, writes war_room.py and its offline tests, and asks before each command and each edit. Its answer gives the root cause, a deploy that cut a connection pool from 32 to 4, the evidence from the logs, the metrics and the deploys, and the rollback held for a person.">
</picture>
<figcaption>A recorded session on a model in Oracle Cloud. The six minutes between the request and the answer are shortened to one picture for each question the agent asked.</figcaption>
</figure>

</div>

<div class="locus-get" markdown>

=== "macOS, Linux"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

    Recommended. The download brings its own Python and Node.js.
    { .locus-get__note }

=== "Windows"

    ```powershell
    irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
    ```

    In PowerShell. The download brings its own Python and Node.js.
    { .locus-get__note }

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.4/locus-code-0.1.4.tgz
    ```

    Needs Node.js 22 or later, and Python 3.11 or later or uv.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .locus-get__note }

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.4/locus_code-0.1.4-py3-none-any.whl
    ```

    Needs Python 3.11 or later, and Node.js 22 or later for the interface.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .locus-get__note }

</div>
</div>

## Start in three steps

<div class="grid cards locus-feature-cards locus-steps" markdown>

- **Install it**

    ---
    One line in a terminal. The download brings its own Python and Node.js
    and needs no administrator.

- **Connect a model**

    ---
    The first `locus` asks which model to use: an Oracle Cloud profile, an
    API key, or an endpoint of your own. Nothing is stored until a sign-in
    works.

- **Ask for something**

    ---
    "What does this project do?" It reads the code and answers. A change
    shows its diff and waits for your answer.

</div>

<figure class="locus-term locus-term--center">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Sign in with Oracle Cloud</b></div>
<picture>
<source srcset="img/oci-signin-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="img/oci-signin-animated.avif" type="image/avif">
<img class="locus-term__screen" src="img/oci-signin-poster.png" width="992" height="652" loading="lazy" alt="A terminal. After locus login oci, a dialog named OCI profile lists the profile locus-code, browser sign-in, us-ashburn-1, and New browser sign-in. The profile locus-code is chosen and checked. A dialog named Models region offers us-chicago-1 first, where most Generative AI models are. The compartment is answered with The tenancy. A dialog named Model offers four models, and openai.gpt-oss-120b is chosen. Then: Connected OCI Generative AI with the profile locus-code. Sessions start on oci:openai.gpt-oss-120b.">
</picture>
<figcaption>A recorded Oracle Cloud sign-in. One dialog is left out: the compartment dialog shows the account's OCID.</figcaption>
</figure>

[Quickstart, with a picture of each step →](quickstart.md) ·
[Connect a model, provider by provider →](connect.md)
{ .locus-links }

## One request, a team of agents

Locus Code knows the harness it runs on: the SDK's guide and source are at hand, matched to the installed version. One request can come back as a team of agents built on it.

<div class="grid cards locus-feature-cards locus-steps" markdown>

- **Describe it**

    ---
    "Build an incident war room: three specialists read the logs, the
    metrics and the deploys side by side, a commander decides, and a
    rollback waits for a person."

- **It writes it**

    ---
    One file on the SDK, 176 lines: a `ParallelPipeline` of three agents, a
    commander `Agent`, and the rollback behind `gate_tool`. It shows the
    file and asks before it writes.

- **It runs it**

    ---
    On a real model: the root cause is named, the rollback is held for a
    person, and the audit chain checks out.

</div>

[Building agents on the SDK →](building-agents.md) ·
[The request and the file it wrote →](building-agents.md#one-request-a-team)
{ .locus-links }

## A coding agent you can hand real work

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph agent-loop }} **[Works like a colleague](working.md)**

    ---
    Subagents with their own context, several at once or
    [in the background](background.md), saved [teams and workflows](teams.md),
    loops, [goals](goals.md), a check of the answer.

- {{ locus_glyph guardrails }} **[Asks before it changes anything](permissions.md)**

    ---
    Reading never asks; a file change shows its diff and a command shows its
    line. Modes from plan-only to automatic, rules, a hash-chained audit log.

- {{ locus_glyph tools-mcp }} **[Reaches what you work with](tools.md)**

    ---
    Code intelligence, the web, a browser, pictures, memory across sessions,
    and your own systems through MCP servers.

- {{ locus_glyph skills-eval }} **[Learns your procedures](skills.md)**

    ---
    Skills, hooks, subagents of your own and project instructions a team
    checks in.

- {{ locus_glyph oci-genai }} **[Runs on your models](connect.md)**

    ---
    OCI Generative AI, a hosted provider or an endpoint of your own, each
    connected step by step; pick the model per session.

- {{ locus_glyph cost }} **[Runs without you, too](automation.md)**

    ---
    One prompt in a script or a pipeline, the answer as JSON in a shape you
    name, a score that fails a build when it drops.

</div>

## Built on the Locus SDK

Locus Code is not a separate engine. Each thing it does in a session is a part of the SDK, the same part an agent of yours uses.

| In Locus Code | The SDK part behind it |
| --- | --- |
| The agent that plans, calls tools and answers | [`Agent` and its loop](../concepts/agent-loop.md) |
| Reading, editing, searching, the shell | [The coding harness](../harness.md) |
| Asking before a change, rules, the audit log | [The control layer](../concepts/control-layer.md) |
| Subagents | [`Subagent` and the multi-agent shapes](../concepts/multi-agent.md) |
| Hooks | [Hooks](../concepts/hooks.md) |
| Skills | [Skills](../concepts/skills.md) |
| MCP servers | [The MCP client](../concepts/mcp.md) |
| Saved sessions | [Checkpointers](../concepts/checkpointers.md) |
| The check of an answer | [GSAR, typed grounding](../concepts/gsar.md) |
| Any model behind one string | [Model providers](../concepts/models.md) |

So what you learn here carries over: a hook, a skill or a permission rule works the same way in an agent you ship.

[The Locus SDK →](../index.md) ·
[How Locus Code is built →](how-it-works.md#two-programs-one-product)
{ .locus-links }

## Documentation

<div class="grid cards locus-feature-cards" markdown>

- **[Get started](quickstart.md)**

    ---
    Install, connect a model, ask a first question, make a first change,
    build a first agent.

- **[Guides](working.md)**

    ---
    Work with it, extend it, stay in control, automate it.

- **[Reference](cli.md)**

    ---
    Every command, every `/` command, every setting, every tool.

</div>
