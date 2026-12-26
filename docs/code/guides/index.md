---
title: Guides
description: "Guides to Locus Code, by what you want to do: understand it, work with it, give it longer work, extend it, stay in control and automate it."
hide:
  - toc
section_groups:
  Understand it: "What happens in a turn, how it builds agents, and how to get good results."
  Work with it: "A turn from your side, the interface, sessions, long conversations and going back."
  Longer work: "Work that goes on while you do something else."
  Extend it: "Skills, subagents, commands, hooks and MCP servers of your own."
  Stay in control: "What runs unasked, what is asked first, what is confined and what is recorded."
  Automate: "Locus Code without the interface: in a script, in a build, in an editor."
section_cards:
  how-it-works.md: "The loop of model calls and tool calls behind every answer, and what a session reads when it starts."
  building-agents.md: "It reads the SDK's guide and source for the installed version, writes the agent and runs it."
  best-practices.md: "Give it a way to check its work, tell it about the project once, plan larger changes, steer early."
  working.md: "Asking, watching the work, a message sent while it runs, questions, approvals, stopping."
  interface.md: "The banner, the command list, prompt history, mentions of files, the status row."
  sessions.md: "Every session is saved as it runs. Continue, resume, rename and fork."
  worktrees.md: "A session, or a subagent, in a git worktree and branch of its own."
  remote.md: "Work on a folder of another machine over SSH, or in an OpenShell sandbox."
  context.md: "How full the context window is, and what a summary of the older turns keeps."
  rewind.md: "Return to before a turn: the conversation, and the files the agent changed since."
  memory.md: "The instruction files you write, and the notes the agent keeps between sessions."
  tools.md: "Code intelligence, the web, a browser, media, and programs that call tools."
  background.md: "Subagents and commands that run while the session goes on. List them, message them, stop them."
  goals.md: "Name a condition once. The agent goes on until a check says the condition holds."
  answer-check.md: "The answer is put next to what the tools returned, and a notice says where the two do not agree."
  suggestions.md: "Examples from git before the first message, then a small model guesses your next one."
  schedules.md: "A prompt on an interval or by a cron expression, and how to turn it off."
  teams.md: "A team made up for one goal, and teams and workflows saved by name to use again."
  skills.md: "A folder with a SKILL.md that the agent loads when a task matches."
  subagents.md: "The built-in types, and types of your own as Markdown files."
  custom-commands.md: "A Markdown file becomes a slash command, for one project or for every project."
  hooks.md: "Programs the engine runs at fixed points of a session."
  mcp.md: "A program on your machine or a server at an address, connected with /mcp add."
  permissions.md: "What runs unasked, what is asked first and what never runs."
  permission-modes.md: "Ask before changes, accept edits, plan, automatic and bypass, and how to switch."
  auto-mode.md: "A small model reads each call that would run unasked and holds the ones a person would want to see."
  sandbox.md: "The system confines what a command reads, writes and reaches."
  security.md: "The layers between the agent and a mistake, and what no layer does."
  privacy.md: "No usage reporting, no update check. Every request a session makes."
  audit.md: "Every permission decision as one JSON line, chained to the one before."
  telemetry.md: "OpenTelemetry traces of your sessions at a collector you name. Off until you name one."
  administrators.md: "The managed settings file that holds for everybody on a machine."
  configuration.md: "The files a project checks in: instructions, settings, commands, skills, teams."
  automation.md: "One prompt in a script or a pipeline, piped input, an answer in a JSON shape you name."
  eval.md: "Run a set of tasks, check each result, and fail a build when the score drops."
  editors.md: "The engine for an editor that speaks the Agent Client Protocol."
---

# Guides

How to work with Locus Code, extend it, keep it under control and run it without you.

Start here
{ .locus-eyebrow }

<div class="locus-feat locus-feat--shots" markdown>

- [How Locus Code works](../how-it-works.md)

    One turn, step by step, and what a session reads when it starts.

    ![A Locus Code session. The agent has read README.md, the first lines of the file are shown, and it answers what the project does.](../img/first-question.png){ width="992" height="652" loading="lazy" style="--from: 0.27" }

- [Working with the agent](../working.md)

    Asking, steering, approving, stopping: a turn from your side.

    ![A Locus Code session. The linter and the check of the formatting have passed, and the agent reports that the volume discounts and their tests are added and that all tests and checks pass.](../img/first-session-poster.png){ width="992" height="652" loading="lazy" style="--from: 0.26" }

- [Permissions](../permissions.md)

    What runs unasked, what is asked first, and what never runs.

    ![A dialog of Locus Code named Edit file. Under the last lines of a diff of pricing.py it asks: Do you want to proceed? 1. Yes. 2. Yes, and accept edits for the rest of this session. 3. No, and tell the agent what to do instead.](../img/first-change.png){ width="992" height="652" loading="lazy" style="--from: 0.5" }

</div>

{{ locus_section }}

<div class="locus-onward" markdown>

Looking for a command, a key or a setting?
{ .locus-onward__ask }

[Open the reference](../reference/index.md){ .md-button }

</div>
