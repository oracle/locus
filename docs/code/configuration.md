---
description: "The files a project checks in for Locus Code: instructions, settings, commands, subagents, skills, hooks and MCP servers; and where it keeps its own files."
---

# Project files and settings

The files a project checks in, and where Locus Code keeps its own. Each
kind of file has a page of its own; this page is the map.

## Project files

| File | Purpose | Page |
|---|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from the home directory and from the repository root down to the working directory | [Instructions and memory](memory.md) |
| `.locus/settings.json` | settings the team shares | [Settings](settings.md) |
| `.locus/settings.local.json` | settings for one person; keep it out of version control | [Settings](settings.md) |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it | [Commands of your own](commands.md#commands-of-your-own) |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings (`model`, `tools`, `effort` and the like), the body as its prompt | [Subagents](subagents.md) |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant | [Skills](skills.md) |

The same folders under `~/.locus` apply to every project.

A project's settings travel with its repository. Until you trust the folder
with `/trust`, they can only make the agent more careful.
[Settings files](settings.md#settings-files) says what waits for trust.

### Hooks

A hook is a program the engine runs at a lifecycle event, with the event as
JSON on its standard input.

```json
{
  "hooks": {
    "PostToolUse": [
      {"matcher": "edit|write", "hooks": [{"type": "command", "command": "ruff format --quiet ."}]}
    ]
  }
}
```

[Hooks](hooks.md) lists the events, what a hook receives and how it answers.

### MCP servers

```json
{
  "mcpServers": {
    "notes": {"command": "python", "args": ["notes_server.py"]},
    "search": {"url": "https://mcp.example.com/mcp"}
  }
}
```

A server's tools appear as `mcp__<server>__<tool>` and ask before they run.
A server can also offer resources: documents, records, files.
[MCP servers](mcp.md) covers both.

## Where it keeps its files

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `credentials.json` | your sign-ins to model providers, readable by you only |
| `preferences.json` | the effort level you last chose for each model |
| `trusted.json` | the folders you trusted |
| `sessions/<project>/<session>/` | transcript, checkpoints and audit log of one session |
| `<repository>/.locus/worktrees/<name>/` | the checkout of a session started with `--worktree` (in the project, not under `~/.locus`) |
| `locks/` | empty files that let two Locus Code processes take turns writing one file |
| `memory/<project>/`, `memory/user/` | the notes kept between sessions |
| `logs/` | debug logs, with `--debug` |
| `engine/<version>/` | the Python engine of an install made with npm |

## Environment variables

`LOCUS_CODE_MODEL`, `LOCUS_CODE_HOME` and the other variables Locus Code
reads are listed under
[Environment variables](settings.md#environment-variables).
