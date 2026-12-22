---
title: Locus Code
description: "Locus Code is the coding agent of the Locus SDK, in your terminal: it reads a codebase, edits files, runs commands, asks first, and builds agents on the SDK."
hide:
  - navigation
  - toc
---

<div class="locus-hero locus-hero--demo locus-hero--product" markdown>
<div class="locus-hero__copy" markdown>

<p class="locus-hero__logo">
<img src="../img/locus-code-logo-animated.svg#only-light" alt="Locus Code" width="500" height="140">
<img src="../img/locus-code-logo-animated-dark.svg#only-dark" alt="Locus Code" width="500" height="140">
</p>

# The coding agent <span class="accent">of the agentic harness.</span>

Locus Code works in your terminal. It reads a codebase, edits files, runs commands, and asks before it changes anything. Ask it for an agent and it builds one on the Locus SDK, from the SDK's own guide and source, then runs it.

[Quickstart](quickstart.md){ .md-button .md-button--primary }
[GitHub](https://github.com/oracle/locus/tree/main/locus-code){ .md-button }

macOS and Linux · Open source (<span class="locus-nowrap">UPL-1.0</span>) · Built inside Oracle
{ .locus-hero__meta }

</div>

<div class="locus-hero__demo" markdown>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<video class="locus-term__screen" autoplay muted playsinline preload="metadata"
       data-animated="../img/locus-code-animated.webp"
       poster="../img/locus-code-poster.png" width="1240" height="892"
       aria-label="A terminal session: Locus Code is installed with one command, started with the locus command, asked to build an agent with an order-status lookup tool, writes the file after asking, runs it and reports the answer.">
<source src="../img/locus-code.webm" type="video/webm">
<source src="../img/locus-code.mp4" type="video/mp4">
</video>
<figcaption>A recorded session, with the waits on the model shortened.</figcaption>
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
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus-code-0.1.0.tgz
    ```

    Needs Node.js 22 or later, and Python 3.11 or later or uv.
    { .locus-get__note }

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus_code-0.1.0-py3-none-any.whl
    ```

    Needs Python 3.11 or later, and Node.js 22 or later for the interface.
    { .locus-get__note }

</div>
</div>

## Get started

From nothing installed to a first agent, in one sitting.

<div class="grid cards locus-feature-cards locus-cards-4 locus-steps" markdown>

- **[Quickstart](quickstart.md)**

    ---
    Install, connect a model, ask a first question, make a first change,
    build a first agent, work with Git.

- **[Install](install.md)**

    ---
    The one command and what it does, updating, pinning and removing, and
    the routes through npm and pipx.

- **[Signing in, models and cost](models.md)**

    ---
    OCI Generative AI, a hosted provider or an endpoint of your own, side by
    side; choosing a model and what a session costs.

- **[Common tasks](workflows.md)**

    ---
    Recipes for understanding a codebase, fixing a bug, writing tests,
    planning, reviewing and scripting.

</div>

## Work with it

A colleague in the terminal that also knows the harness it runs on.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph structured }} **[Building agents on the SDK](building-agents.md)**

    ---
    The SDK's guide and source are at hand, matched to the installed
    version. An agent it writes uses the SDK as the SDK is.

- {{ locus_glyph agent-loop }} **[Working with the agent](working.md)**

    ---
    Subagents with their own context, several at once or in the background,
    saved teams and workflows, loops, goals, a check of the answer.

- {{ locus_glyph tools-mcp }} **[What the agent can reach](tools.md)**

    ---
    Code intelligence, a second opinion from another model, the web, a
    browser, memory across sessions, pictures.

- {{ locus_glyph web-ui }} **[The interface and sessions](interface.md)**

    ---
    Every key and command. Every session is saved and resumes later, in a
    git worktree of its own when you want one.

- {{ locus_glyph memory-rag }} **[Instructions and memory](memory.md)**

    ---
    The instruction files a project keeps, read at the start of every
    session, and the notes the agent keeps between sessions.

</div>

## Extend it

Teach it your procedures, and connect it to your systems.

<div class="grid cards locus-feature-cards locus-cards-4" markdown>

- {{ locus_glyph skills-eval }} **[Skills](skills.md)**

    ---
    A procedure in a folder that the agent loads when a task calls for it.
    `/skills` lists them, and `/<name>` runs one.

- {{ locus_glyph orchestrator }} **[Subagents](subagents.md)**

    ---
    The built-in helper types, and how to define one with its own tools,
    model and instructions.

- {{ locus_glyph pipelines }} **[Hooks](hooks.md)**

    ---
    Programs of yours that run at fixed points of a session, and can refuse
    a call or send the agent back.

- {{ locus_glyph server }} **[MCP servers](mcp.md)**

    ---
    A tracker, a database or another system connected as tools, over
    standard input or HTTP.

</div>

## Stay in control

Nothing changes without an answer, and every decision is on record.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph guardrails }} **[Permissions](permissions.md)**

    ---
    Reading never asks; a file change shows its diff and a command shows
    its line. Modes from plan-only to automatic, rules, a sandbox, an
    administrator's settings, a hash-chained audit log.

- {{ locus_glyph control }} **[Project files and settings](configuration.md)**

    ---
    `AGENTS.md` and the settings a team checks in, where Locus Code keeps
    its own files, the environment variables it reads.

</div>

## Automate

The same engine without the interface, and behind an editor.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph cost }} **[Scripts, scoring and editors](automation.md)**

    ---
    One prompt in a script or a pipeline, the answer as JSON in a shape you
    name, a score on a set of tasks that fails a build when it drops.

- {{ locus_glyph a2a }} **[The protocol](protocol.md)**

    ---
    The client and the engine talk over the Agent Client Protocol, so an
    editor or another client can drive the same engine.

</div>

## Reference

- **[CLI reference](cli.md)**: every command and option of `locus`.
- **[Commands](commands.md)**: every `/` command, by task, and how to add your own.
- **[Settings](settings.md)**: every key of `settings.json`, and every environment variable.
- **[Tools reference](tools-reference.md)**: every tool the agent has, and what the permission gate counts it as.
- **[Troubleshooting](troubleshooting.md)**: what to check when it does not start, does not sign in, refuses a call or runs slowly.

## How it is built

Locus Code is two programs that ship as one. The engine is Python: it runs
the Locus SDK's agent loop, the tools, the permission gate and the saved
sessions. The client is TypeScript: the interface in the terminal.

{{ locus_diagram locus-code }}

- **Tools run in the engine.** The client draws what the engine reports and
  returns the person's decisions.
- **One protocol.** The two talk over the
  [Agent Client Protocol](https://agentclientprotocol.com), so an editor that
  speaks it can drive the same engine.
- **The released SDK underneath.** The engine uses `locus-sdk` as published:
  its agent loop, coding harness, permission rules, admission gate, hooks,
  skills and MCP client.
