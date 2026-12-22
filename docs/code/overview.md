---
title: Overview
description: "The Locus Code documentation at a glance: install it, work with it, extend it, stay in control, automate it, and the reference for every command and setting."
hide:
  - toc
---

# Locus Code documentation

Locus Code is the coding agent of the Locus SDK, in your terminal. It reads a codebase, edits files, runs commands, and asks before it changes anything.

It also knows the harness it runs on. Describe a workflow and it writes the agents on the SDK, from the SDK's own guide and source, then runs them.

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
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.1/locus-code-0.1.1.tgz
    ```

    Needs Node.js 22 or later, and Python 3.11 or later or uv.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .locus-get__note }

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.1/locus_code-0.1.1-py3-none-any.whl
    ```

    Needs Python 3.11 or later, and Node.js 22 or later for the interface.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .locus-get__note }

</div>

Then start it in a project folder with `locus`. The [quickstart](quickstart.md) goes from there to a first agent.

## Get started

From nothing installed to a first agent, in one sitting.

<div class="grid cards locus-feature-cards locus-steps" markdown>

- **[Quickstart](quickstart.md)**

    ---
    Install, connect a model, ask a first question, make a first change,
    build a first agent, work with Git.

- **[Install](install.md)**

    ---
    The one command and what it does, updating, pinning and removing, and
    the routes through npm and pipx.

- **[Connect a model](connect.md)**

    ---
    Oracle Cloud, Anthropic, OpenAI, another hosted provider, a local server
    or a gateway: each one step by step.

- **[Signing in, models and cost](models.md)**

    ---
    The sign-in command and where a key is kept, choosing a model, how hard
    it thinks, and what a session costs.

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

In the default mode nothing changes without your answer, and every decision is on record.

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
- **[Slash commands](commands.md)**: every `/` command, by task, and how to add your own.
- **[Settings](settings.md)**: every key of `settings.json`, and every environment variable.
- **[Tools reference](tools-reference.md)**: every tool the agent has, and what the permission gate counts it as.
- **[Troubleshooting](troubleshooting.md)**: what to check when it does not start, does not sign in, refuses a call or runs slowly.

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

### Two programs, one product

The engine is Python: it runs the SDK's agent loop, the tools, the permission gate and the saved sessions. The client is TypeScript: the interface in the terminal.

{{ locus_diagram locus-code }}

- **Tools run in the engine.** The client draws what the engine reports and
  returns the person's decisions.
- **One protocol.** The two talk over the
  [Agent Client Protocol](https://agentclientprotocol.com), so an editor that
  speaks it can drive the same engine.
- **The released SDK underneath.** The engine uses `locus-sdk` as published,
  so a fix in the SDK reaches Locus Code and your agents together.
