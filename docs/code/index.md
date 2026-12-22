---
title: Locus Code
description: "Locus Code is the coding agent of the Locus SDK, in your terminal: it reads a codebase, edits files, runs commands, asks first, and builds agents on the SDK."
---

# Locus Code

Locus Code is a coding agent for the terminal, built on the Locus SDK. It
reads a codebase, edits files, runs commands and reports what it did, and it
asks before it changes anything.

It also knows the SDK it runs on. Ask it for an agent and it builds one on
the SDK, from the SDK's own guide and source, then runs it.

<figure class="locus-term" markdown>
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus</b></div>
<video class="locus-term__screen" autoplay muted loop playsinline preload="metadata"
       poster="../img/locus-code-poster.png" width="1466" height="1056"
       aria-label="A terminal session: Locus Code is installed with one command, started with the locus command, asked to build an agent with an order-status lookup tool, writes the file after asking, runs it and reports the answer.">
<source src="../img/locus-code.webm" type="video/webm">
<source src="../img/locus-code.mp4" type="video/mp4">
</video>
<figcaption>Installed with one command, then asked for an agent: it writes the file, asks before each change, runs it on OCI Generative AI.</figcaption>
</figure>

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

macOS and Linux. The download brings its own Python and Node.js.
[Install →](install.md) · [Your first session →](first-session.md)
{ .locus-links }

## Get started

- **[Install](install.md)**: one command, what it does, how to update, pin and remove, and the other ways to install.
- **[Your first session](first-session.md)**: connect a model, give a task, answer what it asks.
- **[Signing in, models and cost](models.md)**: providers side by side, choosing a model and how hard it thinks, what a session costs.
- **[Common tasks](workflows.md)**: recipes for understanding a codebase, fixing a bug, writing tests, planning, reviewing and scripting.

## Work with it

- **[Building agents on the SDK](building-agents.md)**: what Locus Code knows about Locus, and an agent built and run from one request.
- **[Working with the agent](working.md)**: background work, subagents, saved teams and workflows, loops, goals, the check of an answer, going back.
- **[What the agent can reach](tools.md)**: code intelligence, a second opinion, the web, a browser, memory, pictures.
- **[The interface and sessions](interface.md)**: every key, saved sessions, worktrees, what a session produced.
- **[Instructions and memory](memory.md)**: the instruction files a project keeps, and the notes the agent keeps between sessions.

## Extend it

- **[Skills](skills.md)**: a procedure in a folder that the agent loads when a task calls for it, and how to add one.
- **[Subagents](subagents.md)**: the built-in helper types, and how to define one with its own tools, model and instructions.
- **[Hooks](hooks.md)**: programs of yours that run at fixed points of a session, and can refuse a call or send the agent back.
- **[MCP servers](mcp.md)**: connect a tracker, a database or another system as tools, over standard input or HTTP.

## Stay in control

- **[Permissions](permissions.md)**: what runs without asking, what is asked first, what is refused, the sandbox, an administrator's settings, the audit log.
- **[Project files and settings](configuration.md)**: the files a team checks in, and where Locus Code keeps its own.

## Automate

- **[Scripts, scoring and editors](automation.md)**: one prompt without the interface, JSON answers, scoring on a set of tasks, driving the engine from an editor.
- **[The protocol](protocol.md)**: what the client and the engine say to each other, for an editor or another client.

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
