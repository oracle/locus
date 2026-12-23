---
description: "The files a project checks in for Locus Code, where it keeps its own files, and what leaves the machine: no telemetry, no usage reporting, no update check."
---

# Project files and settings

The files a project checks in, where Locus Code keeps its own, and what
leaves the machine. Each kind of file has a page of its own; this page is
the map.

## Project files

| File | Purpose | Page |
|---|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from `~/.locus` and from the repository root down to the working directory | [Instructions and memory](memory.md) |
| `.locus/settings.json` | settings the team shares | [Settings](settings.md) |
| `.locus/settings.local.json` | settings for one person; keep it out of version control | [Settings](settings.md) |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it | [Commands of your own](commands.md#commands-of-your-own) |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings (`model`, `tools`, `effort` and the like), the body as its prompt | [Subagents](subagents.md) |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant | [Skills](skills.md) |
| `.locus/teams/<name>.md`, `.locus/workflows/<name>.py` | a saved team, and a saved workflow | [Saved teams and workflows](working.md#saved-teams-and-workflows) |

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
[check on automatic mode](permissions.md#the-check-on-automatic-mode) looks
at the call in your place.

A server can also offer resources: documents, records, files.
[MCP servers](mcp.md) covers both.

## Where it keeps its files

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `credentials.json` | your sign-ins to model providers: a plain file that only your account can read. It is not encrypted |
| `mcp-tokens/` | your sign-ins to [MCP servers](mcp.md#servers-that-ask-for-a-sign-in) made in the browser, and the tokens and values you typed at `/mcp add`, one file a server: plain files that only your account can read. They are not encrypted |
| `preferences.json` | the effort level you last chose for each model |
| `trusted.json` | the folders you trusted |
| `bypass-accepted.json` | that you accepted the bypass-permissions mode once |
| `history.jsonl` | the messages you sent, the last 500 of each project, readable by you only |
| `sessions/<project>/<session>/` | one session: its transcript, checkpoints, audit log, what it produced, and what `/rewind` needs |
| `<repository>/.locus/worktrees/<name>/` | the checkout of a session started with `--worktree` (in the project, not under `~/.locus`) |
| `locks/` | empty files that let two Locus Code processes take turns writing one file |
| `memory/<project>/`, `memory/user/` | the notes kept between sessions |
| `logs/` | debug logs, with `--debug` |
| `cache/docs/` | the index and the pages of the Locus documentation, fetched at most once a day |
| `run-code/`, `sandbox/` | what the sandbox for programs and for commands starts with, and the record that it was tried on this machine |
| `engine/<version>/` | the Python engine of an install made with npm |

- A saved session stays until you delete its folder.
- Deleting `cache`, `run-code` or `sandbox` costs only the time to make them
  again.
- A session's transcript and audit log are written with your account's usual
  file permissions. On a machine other people sign in to, close the folder
  to them: `chmod 700 ~/.locus`.

## What leaves the machine

Locus Code has no telemetry. It reports nothing about its use: there is no
usage reporting, no crash report and no check for a newer release. A running
session reaches the network for the following, and for nothing else.

| What | Goes to | When |
|---|---|---|
| The conversation, with what the tools returned | the model provider the session is signed in to, and the provider of a model you name for a feature or a subagent | every model call |
| A key you enter, to check it | the provider it is for, or the address you gave for an endpoint of your own | once, when you sign in with a key |
| A call and what you typed, for [the check on automatic mode](permissions.md#the-check-on-automatic-mode) | the same provider | in `auto` mode |
| A web search, a fetched page or a page the browser opens | the provider's search, or the page's host | when the agent uses `web_search`, `web_fetch` or the browser |
| A request for the documentation index and its pages | `locusagents.ai`, or the mirror the `docs` setting names | at most once a day; a query is searched on the machine and not sent |
| What a tool of an MCP server is called with | the servers you configured | when the agent calls one |
| A sign-in to an MCP server | that server and the authorization server it names: from Locus Code, and the sign-in page in your browser | when you add such a server, at `/mcp login`, and when a stored sign-in is renewed |
| The name of the package an MCP server is started from with `npx`, `bunx`, `pnpx`, `uvx` or `pipx` | the OSV database, `api.osv.dev` | when the session connects that server; `LOCUS_MCP_SKIP_OSV=1` turns it off |
| A description of a picture, speech or a video | a media model of a provider you are signed in to | when the agent uses a media tool |
| The Oracle Cloud sign-in | Oracle Cloud, through the `oci` program | when a browser sign-in is made or renewed |

- A command the agent runs reaches what that command reaches. With
  [the sandbox](permissions.md#sandbox-for-shell-commands) on, that is the
  hosts you list.
- A model provider key that Locus Code holds, from a stored sign-in or from
  its environment, is replaced where its exact text turns up in what a tool
  returns, before the model or the transcript sees it. So is a sign-in to an
  MCP server that Locus Code keeps. Other secrets, and a key in another form
  such as base64, are not recognised.
- An install made with npm downloads the engine's Python packages the first
  time `locus` runs. [Install](install.md) says what each way of installing
  downloads.
- `LOCUS_CODE_OFFLINE=1` keeps the documentation lookup on the machine.
- The first run says so before anything is sent: nothing goes anywhere
  until you choose a provider.

## Environment variables

`LOCUS_CODE_MODEL`, `LOCUS_CODE_HOME` and the other variables Locus Code
reads are listed under
[Environment variables](settings.md#environment-variables).
