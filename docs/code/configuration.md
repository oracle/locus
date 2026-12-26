---
description: "The files a project checks in for Locus Code: instruction files, shared and personal settings, commands, subagent types, skills, teams and workflows."
---

# Project files and settings

The files a project checks in for Locus Code. Each kind of file has a page
of its own; this page is the map.

## Project files

| File | Purpose | Page |
|---|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from `~/.locus` and from the repository root down to the working directory | [Instructions and memory](memory.md) |
| `.locus/settings.json` | settings the team shares | [Settings](settings.md) |
| `.locus/settings.local.json` | settings for one person; keep it out of version control | [Settings](settings.md) |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it | [Commands of your own](custom-commands.md) |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings (`model`, `tools`, `effort` and the like), the body as its prompt | [Subagents](subagents.md) |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant | [Skills](skills.md) |
| `.locus/teams/<name>.md`, `.locus/workflows/<name>.py` | a saved team, and a saved workflow | [Saved teams and workflows](teams.md) |

The same folders under `~/.locus` (`commands`, `agents`, `skills`, `teams`,
`workflows`) apply to every project.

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

A server's tools appear as `mcp__<server>__<tool>`. They ask before they
run, unless an `allow` rule names them. In `auto` mode the
[check on automatic mode](auto-mode.md) looks
at the call in your place.

A server can also offer resources: documents, records, files.
[MCP servers](mcp.md) covers both.

## Where it keeps its files

Locus Code keeps its own files under `~/.locus`: your settings, your
sign-ins, the saved sessions, the notes between sessions.
[Files and folders](files.md) lists each one.

## Environment variables

`LOCUS_CODE_MODEL`, `LOCUS_CODE_HOME` and the other variables Locus Code
reads are listed under [Environment variables](env.md).

## What leaves the machine

Locus Code has no usage reporting and no check for a newer release, and it
sends [traces of a session](telemetry.md) only to a collector you name.
[What leaves the machine](privacy.md) lists every request a session makes.
