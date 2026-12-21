---
description: "The files a project checks in for Locus Code, where Locus Code keeps its own settings and sessions, and the environment variables it reads."
---

# Project files and settings

The files a project checks in, where Locus Code keeps its own, and the
environment variables it reads.

## Project files

| File | Purpose |
|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from the home directory and from the repository root down to the working directory |
| `.locus/settings.json` | settings the team shares |
| `.locus/settings.local.json` | settings for one person; keep it out of version control |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings (`model`, `tools`, `effort` and the like), the body as its prompt |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant |

The same folders under `~/.locus` apply to every project.

`/learn` writes a skill from what a conversation worked out: the procedure
that worked, its checks and its dead ends, as `.locus/skills/<name>/SKILL.md`.
A skill written or changed during a turn is offered from the next message on,
and one that does not load is reported with the reason.

`/autofix-pr [number]` reads the failing checks and the review comments of
the branch's pull request with the GitHub CLI (`gh`), fixes what is the
code's fault, commits and pushes to the pull request's branch, and reports
what it left for a person. It never force-pushes, merges or closes. Where
the checks take long it schedules itself to look again, which works while
the session is open.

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

A server can also offer resources: documents, records, files. The agent lists
them with `list_mcp_resources`, which asks nobody, and reads one with
`read_mcp_resource`, which is asked for like a tool of that server.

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

| Variable | Effect |
|---|---|
| `LOCUS_CODE_MODEL` | the model to use when `--model` is not given |
| `LOCUS_CODE_EFFORT` | the effort level to start at when `--effort` is not given |
| `LOCUS_CODE_HOME` | where settings and sessions are kept, instead of `~/.locus` |
| `LOCUS_CODE_NODE` | the `node` binary that runs the interface |
| `LOCUS_CODE_LOG` | log level on standard error: `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `LOCUS_CODE_EDIT_TOOLS` | the editing tools the model is given: `replace`, `patch` or `both` |
| `LOCUS_CODE_OFFLINE` | `1` keeps the Locus documentation to the guide shipped with the SDK |
| `NO_COLOR` | any value turns colour and text styling off |

Without `LOCUS_CODE_EDIT_TOOLS` the choice follows the model: models that
write patches well get both sets, the others get the replace set.
