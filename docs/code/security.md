---
description: "Security in Locus Code: the layers between the agent and a mistake, how sign-ins are kept, trust in a project's settings, and what no layer does."
---

# Security

Locus Code changes files and runs commands on your machine, under your
account. This page shows what stands between the agent and a mistake, layer
by layer, and says plainly what each layer does not do.

## The layers

| Layer | What it does | Page |
|---|---|---|
| Asking first | in the `default` mode a file change shows its diff and a command its line, and nothing changes without your answer. What you approve is shown whole, with a character a terminal would hide drawn as a visible mark | [Permission modes](permission-modes.md) |
| The never-run list | a short list of destructive commands is refused in every mode, and no rule allows them | [Commands that never run](permissions.md#commands-that-never-run) |
| The project folder | the file tools work inside the project folder only | [Where the file tools reach](permissions.md#where-the-file-tools-reach) |
| Rules | `deny`, `ask` and `allow` rules decide ahead of time, and `deny` wins | [Permission rules](permission-rules.md) |
| Trust | a project's own settings can only make the agent more careful until you trust the folder | [Trust](#trust) |
| The sandbox | the system confines what a command reads, writes and reaches | [Sandbox](sandbox.md) |
| A second look | in `auto` mode a small model reads each call and holds what a person would want to see | [Automatic mode](auto-mode.md) |
| Hooks | a program of yours runs before a call and can refuse it | [Hooks](hooks.md) |
| An administrator's file | settings for everybody on a machine, which no flag or other file moves | [For administrators](administrators.md) |
| The audit log | every permission decision on record, each chained to the one before | [Audit log](audit.md) |

The layers do not depend on the model behaving. A rule, the never-run list
and the sandbox hold whatever the model asks for.

## Your sign-ins

- A sign-in to a model provider is kept in `credentials.json` in
  [the Locus Code home folder](files.md), and a sign-in to an MCP server
  under `mcp-tokens/` there. They are plain files that only your account can
  read. They are not encrypted.
- The file tools refuse them in every mode, under any name that leads to
  them, and a search of a folder that holds them leaves them out.
- A command that names where they are stored is asked for every time, in
  every mode. With the sandbox on, a command cannot read them at all.
- A provider key that Locus Code holds is replaced where its exact text turns
  up in what a tool returns, before the model or the transcript sees it. So
  is a sign-in to an MCP server that Locus Code keeps.

[What leaves the machine](privacy.md) lists every request a session makes.

## Trust

A project's own settings are only partly in force until the folder is trusted.

- Always in force: the project's `deny` and `ask` rules, and
  `disableBypass`.
- Held back until `/trust`: everything else in the project's two settings
  files, and its saved workflows. That is its `allow` rules, default mode,
  model, shell, provider settings, hooks, MCP servers, environment variables,
  language servers, and its `sandbox`, `autoMode`, `answerCheck`, `browser`,
  `webSearch`, `docs` and other feature settings.
- Also held back: a command, a subagent type or a skill of the project's
  that is named like a built-in one or one of yours. The one you know stays
  until `/trust`.
- `/trust` covers the repository the folder is in, from its top folder down.
  Outside a repository it covers the folder and every folder below it.
- `LOCUS_CODE_TRUST=1` trusts the folder for one run without recording it.
- A session that [moves into a worktree](worktrees.md#moving-a-session-that-is-already-running)
  keeps the settings it had. From the settings files there it takes the
  `deny` and `ask` rules only.

The interface, and an editor, say what is held back when a session starts. A
run with `-p` does not.

## What no layer does

| Limit | What to do about it |
|---|---|
| A read-only command runs without a question in every mode, on any file your account can read but the stored sign-ins | turn on [the sandbox](sandbox.md), and name what must stay closed in `denyRead` |
| A rule names a tool or a program. It does not follow a file or a host through another tool | see [What a rule does not cover](permission-rules.md#what-a-rule-does-not-cover) |
| The never-run list names commands, not effects | `deny` rules for the commands your project must never run |
| Windows has no sandbox for commands | rules, and a mode that asks |
| In a [workspace somewhere else](remote.md) the sandbox of this machine is off: a command there reaches whatever the user it runs as can. The file tools follow no symbolic link there, since a rule cannot see behind one | sign in to a host as a user that holds only what the work needs, or work in an OpenShell sandbox |
| Secrets other than the keys Locus Code holds are not recognised in tool output | start `locus` without secrets in its environment, and keep secret files closed with the sandbox |
| The audit log is signed only where you name a key, and whoever can read the key file can sign | [sign the log](audit.md#sign-the-log), keep the key file closed to the agent's commands, and copy the log off the machine as it is written where it has to hold as evidence |
| An engine started with `locus acp --port` runs commands for whoever holds its token | it listens on this machine only and refuses a web page; keep `~/.locus/serve` to yourself, and stop the engine when it is not in use |
| A command you run yourself with `!` is yours | it is not asked for, not confined and not held to the never-run list |

## Report a vulnerability

Do not open a public issue for a security problem. The repository's
[security policy](https://github.com/oracle/locus/blob/main/SECURITY.md) says
how to report one to Oracle.
