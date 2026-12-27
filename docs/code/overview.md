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
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.5.0/locus-code-1.5.0.tgz
    ```

    Needs Node.js 22 or later, and Python 3.11 or later or uv.
    On Windows, Node.js 22.17 or later, or 24.2 or later.
    { .locus-get__note }

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v1.5.0/locus_code-1.5.0-py3-none-any.whl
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
    Oracle Cloud, OpenAI, Anthropic, another hosted provider, a local server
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

## Understand it

What happens when you send a message, and how to get the most out of it.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph agent-loop }} **[How Locus Code works](how-it-works.md)**

    ---
    One turn, step by step: model calls, tool calls and the permission
    gate. What a session knows when it starts, and the two programs.

- {{ locus_glyph structured }} **[Building agents on the SDK](building-agents.md)**

    ---
    The SDK's guide and source are at hand, matched to the installed
    version. An agent it writes uses the SDK as the SDK is.

- {{ locus_glyph skills-eval }} **[Getting good results](best-practices.md)**

    ---
    Give it a way to check its work, tell it about the project once, plan
    larger changes, steer early.

</div>

## Work with it

A colleague in the terminal: ask, watch, answer, stop, come back later.

<div class="grid cards locus-feature-cards locus-cards-4" markdown>

- {{ locus_glyph coding-harness }} **[Working with the agent](working.md)**

    ---
    A turn from your side: asking, what you see while it works, a message
    sent mid-turn, questions, approvals, stopping.

- {{ locus_glyph web-ui }} **[The interface](interface.md)**

    ---
    The banner, the command list, prompt history, mentions of files, shell
    commands of your own, the status row.

- {{ locus_glyph oracle-checkpoints }} **[Sessions](sessions.md)**

    ---
    Every session is saved as it runs. Continue, resume, rename, fork and
    export, and see what a session produced.

- {{ locus_glyph graph }} **[Worktrees](worktrees.md)**

    ---
    A session, or a subagent, in a git worktree and branch of its own, so
    parallel work does not collide.

- {{ locus_glyph graph }} **[A workspace somewhere else](remote.md)**

    ---
    Work on a folder of another machine over SSH, or in an OpenShell
    sandbox, under the same permission rules.

- {{ locus_glyph oracle-memory }} **[Long conversations](context.md)**

    ---
    How full the context window is, what a summary of the older turns
    keeps, and what keeps a conversation small.

- {{ locus_glyph handoff }} **[Going back](rewind.md)**

    ---
    Return to before a turn: the conversation, and the files the agent
    changed since.

- {{ locus_glyph memory-rag }} **[Instructions and memory](memory.md)**

    ---
    The instruction files a project keeps, read at the start of every
    session, and the notes the agent keeps between sessions.

- {{ locus_glyph tools-mcp }} **[What the agent can reach](tools.md)**

    ---
    Code intelligence, a second opinion from another model, the web, a
    browser, pictures, programs that call tools.

</div>

## Longer work

Work that outlasts one question: in the background, toward a goal, on a schedule, by a team.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph pipelines }} **[Background work](background.md)**

    ---
    Subagents and commands that run while the session goes on. List them,
    message them, stop them.

- {{ locus_glyph router }} **[Goals](goals.md)**

    ---
    Name a condition once. The agent goes on until a check of what was
    done says the condition holds.

- {{ locus_glyph debate }} **[The check of an answer](answer-check.md)**

    ---
    The answer is put next to what the tools returned, and a notice says
    where the two do not agree.

- {{ locus_glyph structured }} **[Suggested next message](suggestions.md)**

    ---
    Examples from git before the first message, then a guess at your next
    one after each turn, by a small model of your provider or one you
    choose, at a cost you are told.

- {{ locus_glyph observability }} **[Loops and schedules](schedules.md)**

    ---
    A prompt on an interval, by a cron expression, or at the agent's own
    pace.

- {{ locus_glyph swarm }} **[Teams and workflows](teams.md)**

    ---
    A team made up for one goal, and teams and workflows saved by name to
    use again.

</div>

## Extend it

Teach it your procedures, and connect it to your systems.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph skills-eval }} **[Skills](skills.md)**

    ---
    A procedure in a folder that the agent loads when a task calls for it.
    `/skills` lists them, and `/<name>` runs one.

- {{ locus_glyph orchestrator }} **[Subagents](subagents.md)**

    ---
    The built-in helper types, a row for each one at work under the prompt,
    and how to define one with its own tools, model and instructions.

- {{ locus_glyph oci-tools }} **[Commands of your own](custom-commands.md)**

    ---
    A Markdown file becomes a `/` command, for a project or for every
    project.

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
    its line. The commands that never run, and where the file tools reach.

- {{ locus_glyph router }} **[Permission modes](permission-modes.md)**

    ---
    Ask before changes, accept edits, plan, automatic, bypass: what each
    is for and how to switch.

- {{ locus_glyph deepagent }} **[Automatic mode](auto-mode.md)**

    ---
    A small model reads each call the mode would run unasked, and holds
    what a person would want to see first.

- {{ locus_glyph oci-sandbox }} **[Sandbox](sandbox.md)**

    ---
    The system confines what a command reads, writes and reaches.

- {{ locus_glyph dac }} **[Security](security.md)**

    ---
    The layers together, how sign-ins are kept, trust in a project's
    settings, and what no layer does.

- {{ locus_glyph local-models }} **[What leaves the machine](privacy.md)**

    ---
    No usage reporting and no update check. Every request a session makes,
    where it goes and when.

- {{ locus_glyph observability }} **[Audit log](audit.md)**

    ---
    Every permission decision as one line, each chained to the one before.

- {{ locus_glyph observability }} **[Traces of your sessions](telemetry.md)**

    ---
    OpenTelemetry traces of your sessions at a collector you name. Off
    until you name one.

- {{ locus_glyph oci-genai }} **[For administrators](administrators.md)**

    ---
    The settings file that holds for everybody on a machine, and the keys
    only it can set.

- {{ locus_glyph control }} **[Project files and settings](configuration.md)**

    ---
    `AGENTS.md` and the settings, commands, subagent types and skills a
    team checks in.

</div>

## Automate

The same engine without the interface, and behind an editor.

<div class="grid cards locus-feature-cards" markdown>

- {{ locus_glyph cost }} **[Scripts and pipelines](automation.md)**

    ---
    One prompt in a script or a pipeline, piped input, the answer as JSON
    in a shape you name.

- {{ locus_glyph skills-eval }} **[Scoring on a set of tasks](eval.md)**

    ---
    Run Locus Code on a set of tasks and score what it did. Fail a build
    when the score drops.

- {{ locus_glyph a2a }} **[In an editor](editors.md)**

    ---
    The engine behind an editor that speaks the Agent Client Protocol.

</div>

## Commands

- **[CLI reference](cli.md)**: every command and option of `locus`.
- **[Slash commands](commands.md)**: every `/` command, by task.
- **[Keyboard shortcuts](keys.md)**: every key, at the prompt, in a list and in a dialog.

## Configuration

- **[Settings](settings.md)**: every key of `settings.json`.
- **[Environment variables](env.md)**: every variable Locus Code reads.
- **[Permission rules](permission-rules.md)**: the grammar of `allow`, `ask` and `deny`.
- **[Hooks reference](hooks-reference.md)**: every event, what a hook receives and how it answers.

## What it uses and writes

- **[Tools reference](tools-reference.md)**: every tool the agent has, and what the permission gate counts it as.
- **[Output formats](output.md)**: the result object, the events of a stream and the exit status.
- **[Files and folders](files.md)**: every file Locus Code keeps.
- **[The protocol](protocol.md)**: the messages between a client and the engine.

## Help

- **[Troubleshooting](troubleshooting.md)**: what to check when it does not start, does not sign in, refuses a call or runs slowly.
- **[Glossary](glossary.md)**: the words these pages use.
- **[Release notes](releases.md)**: what each release added.
