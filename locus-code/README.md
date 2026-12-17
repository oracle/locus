# Locus Code

A coding agent for the terminal, built on the [Locus SDK](https://github.com/oracle/locus).
It reads a codebase, edits files, runs commands and reports what it did, and it
asks before it changes anything.

Locus Code is two programs that ship as one:

- The **engine** is Python. It runs the agent loop of the Locus SDK, the tools,
  the permission gate and the saved sessions.
- The **client** is TypeScript. It is the interface in the terminal.

They talk over the [Agent Client Protocol](https://agentclientprotocol.com), so
an editor that speaks the protocol can drive the same engine.

Status: pre-release, version 0.1.0.

## What it does

- Works in the directory it is started in, with tools to read, search, edit and
  write files, run shell commands, fetch a URL and keep a task list.
- Asks before a file change or a command, shows the diff or the command line,
  and remembers "don't ask again" answers for the session.
- Runs on Oracle Cloud Infrastructure Generative AI and on any other provider
  the Locus SDK supports.
- Plans first when asked: plan mode changes nothing until the plan is approved.
- Delegates a sub-task to a subagent with its own context.
- Saves every session and resumes it later.
- Records each permission decision in a hash-chained audit log.
- Loads project instructions, custom commands, subagents, skills, hooks and
  MCP servers from files a team can check in.
- Runs without the interface for scripts and pipelines.

## Requirements

- Python 3.11 or later
- Node.js 22 or later, for the interface
- Credentials for a model provider

## Install from a source checkout

```bash
cd locus-code
python -m venv .venv
.venv/bin/pip install -e .

cd client
npm install
npm run bundle:py        # builds the client into the Python package
```

Check the result:

```bash
locus-code doctor
```

## Start

```bash
cd your-project
locus-code
```

Type a request and press Enter. To try the interface without a model, start
with the built-in demo model, which reacts to keywords and calls the real
tools:

```bash
locus-code --model demo:coder
```

| Option | Meaning |
|---|---|
| `locus-code "fix the failing test"` | start with this prompt |
| `-m`, `--model provider:model` | the model for this run |
| `--mode default\|accept-edits\|plan\|auto` | the permission mode to start in |
| `-c`, `--continue` | continue the most recent session of this directory |
| `-r`, `--resume [id]` | resume a saved session, from a list or by id |
| `-p`, `--print` | run one prompt and exit, without the interface |
| `--cwd DIR` | work in another directory |
| `--debug` | write the engine log and the wire traffic to the log directory |

## Models

A model is named `provider:model`. The first of these that is set decides:

1. `--model`
2. the `LOCUS_CODE_MODEL` environment variable
3. `model` in the settings
4. what the environment offers: an OCI configuration file, then
   `OPENAI_API_KEY`, then `ANTHROPIC_API_KEY`

For OCI Generative AI the engine reads the standard OCI configuration.

| Variable | Meaning |
|---|---|
| `OCI_PROFILE` | the profile in `~/.oci/config` |
| `OCI_REGION` | the region that serves the model |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in |

The same values can live in the settings, with a list of models for the
`/model` menu:

```json
{
  "model": "oci:openai.gpt-4.1",
  "models": ["oci:openai.gpt-4.1", "oci:meta.llama-3.3-70b-instruct"],
  "providers": {
    "oci": {"profile": "DEFAULT", "region": "us-chicago-1", "compartment_id": "ocid1.compartment..."}
  }
}
```

## Permissions

### Modes

| Mode | Reads | File changes | Commands |
|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands |
| `accept-edits` | run | run | ask, except read-only commands |
| `plan` | run | refused | read-only commands only |
| `auto` | run | run | run |

Shift+Tab cycles the modes. A command the engine classes as never safe to run
unattended is refused in every mode.

### Rules

Rules in the settings decide ahead of time. `deny` wins over `ask`, which wins
over `allow`, in every mode.

```json
{
  "permissions": {
    "allow": ["Bash(git diff:*)", "Bash(npm test)"],
    "ask": ["Edit(infra/**)"],
    "deny": ["Read(.env)", "WebFetch(domain:pastebin.com)"]
  }
}
```

A shell rule covers a whole command line or none of it: `Bash(git diff:*)`
does not allow `git diff; curl ...`.

### Trust

A project's own settings are only partly in force until the folder is trusted.

- Always in force: the project's `deny` and `ask` rules.
- Held back until `/trust`: its `allow` rules, default mode, model, provider
  settings, hooks, MCP servers and environment variables.

The interface says what is held back when a session starts.

### Audit log

Every permission decision is appended to the session's `audit.jsonl`, each
record chained to the one before it. `/audit` verifies the chain.

## In the interface

| Key | Action |
|---|---|
| Enter | send; while a turn runs the message is queued |
| Shift+Enter | new line |
| Esc | interrupt the running turn, or close a menu |
| Shift+Tab | cycle the permission modes |
| Ctrl+O | show tool output, diffs and thinking in full |
| Ctrl+C | clear the input; twice on an empty input quits |
| `@` | mention a file |
| `!` | run a shell command in the workspace |
| `/` | commands |

| Command | Action |
|---|---|
| `/help` | commands and keys |
| `/model`, `/mode` | choose the model or the permission mode |
| `/status`, `/cost` | model, mode, context, tokens, cost and tools |
| `/compact [instructions]` | summarize the conversation to free context |
| `/clear`, `/resume` | start a new session, or resume an earlier one |
| `/init` | write an `AGENTS.md` for this project |
| `/review` | review the uncommitted changes |
| `/audit` | verify the session's audit log |
| `/trust` | put this folder's own settings in force |
| `/exit` | quit |

## Sessions

Each session is saved as it runs.

```bash
locus-code sessions          # sessions of this directory
locus-code sessions --all    # every saved session
locus-code --continue        # pick up the most recent one
locus-code --resume          # choose from a list
```

## Without the interface

```bash
locus-code -p "summarize what this package does"
git diff | locus-code -p "review this diff"
locus-code -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- `--output-format json` prints one result object; `stream-json` prints one
  event per line.
- The exit status is `0` on success, `1` when the run failed and `130` when it
  was interrupted.

## In an editor

`locus-code acp` runs the engine on standard input and output for a client
that speaks the Agent Client Protocol. [docs/protocol.md](docs/protocol.md) is
the contract.

## Project files

| File | Purpose |
|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from the home directory and from the repository root down to the working directory |
| `.locus/settings.json` | settings the team shares |
| `.locus/settings.local.json` | settings for one person; keep it out of version control |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings, the body as its prompt |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant |

The same folders under `~/.locus` apply to every project.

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

## Where it keeps its files

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `trusted.json` | the folders you trusted |
| `sessions/<project>/<session>/` | transcript, checkpoints and audit log of one session |
| `logs/` | debug logs, with `--debug` |

## How it is built

```
terminal ── client (TypeScript) ── ACP over stdio ── engine (Python) ── Locus SDK ── model
                                                        │
                                                        └── tools, permission gate, sessions
```

- Tools run in the engine. The client draws what the engine reports and
  returns the person's decisions.
- The engine uses the released `locus-sdk` package: its agent loop, coding
  harness, permission rules, admission gate, hooks, skills and MCP client.

## Limits in this version

- Image input is not supported.
- "Don't ask again" answers last for the session; write a rule in the
  settings to keep one.
- There is no web search tool; `web_fetch` reads a URL the agent is given.
- A command's output is shown when the command ends, not while it runs.

## Development

```bash
.venv/bin/python -m pytest tests            # engine
.venv/bin/ruff check src tests
MYPYPATH=src .venv/bin/mypy -p locus_code

cd client
npm run typecheck
npm test
```

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
