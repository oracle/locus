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
- Signs in to a provider with an Oracle Cloud profile, an API key, or the URL
  and key of an endpoint of your own, and keeps several side by side.
- Plans first when asked: plan mode changes nothing until the plan is approved.
- Shows its reasoning where the model returns it, and titles each command in
  plain words, with the command itself underneath.
- Sets how hard the model thinks, from `low` to `max`, with `/effort`, on
  Claude models and on OpenAI's reasoning models.
- Shows what a command prints while it runs, and reads a message you send
  while it works at its next step, without waiting for the turn to end.
- Looks twice in automatic mode: a small model reads each command before it
  runs, and a push, a deploy or a delete you did not ask for is put to you.
- Follows the settings the administrator of a machine enforces: rules nobody
  loosens, modes turned off, the models that may be used.
- Runs the agent's shell commands in a sandbox when you turn it on: they
  write only in the project, and reach only the network you open.
- Delegates a sub-task to a subagent with its own context, and several at
  once when the work splits. A subagent can run in the background while the
  conversation goes on, take a message while it works, and be given a git
  worktree of its own.
- Writes a short program that calls its tools when a task is many small
  steps. The program runs in a sandbox, and each call it makes is checked
  and shown like any other.
- Keeps a team of subagents and a workflow by name, so work that is the same
  every time is done the same way: `/team` and `/workflow`.
- Asks a question without stopping: the work that does not depend on the
  answer goes on while you answer.
- Works without being asked each time: `/loop` runs a prompt again and again,
  the agent schedules a prompt for later, and it goes on by itself when
  background work ends.
- Works toward a goal: `/goal` names a condition, and the agent goes on until
  a check of what it actually did says the condition holds.
- Goes back: `/rewind` returns the conversation, and the files the agent
  changed, to before a turn.
- Asks the language servers on the machine where a name is defined, where it
  is used, and what the type checker says.
- Knows the Locus SDK it runs on: the SDK's guide, its source and the
  documentation are at hand, matched to the installed version.
- Searches the web where the model's provider offers it, and answers a
  question about Locus from the Locus documentation.
- Takes pictures: one pasted into the prompt, dragged in or mentioned as a
  file goes to a model that can see.
- Makes pictures, speech and video where a provider you are signed in to
  offers it, and saves them in the project.
- Drives a browser, its own or yours, for pages a plain fetch cannot read.
- Keeps notes between sessions, so what it learned once is there next time,
  and looks through a conversation for what is worth keeping.
- Records what a session produced: files to take away, the findings of a
  review, the sources of a piece of research.
- Turns what it worked out into a skill with `/learn`, and works on a pull
  request's failing checks and review comments with `/autofix-pr`.
- Saves every session and resumes it later.
- Gives a session a git worktree of its own, at the start or in the middle
  of the work, so several can work on one repository without sharing a
  checkout.
- Records each permission decision in a hash-chained audit log.
- Loads project instructions, custom commands, subagents, skills, hooks and
  MCP servers from files a team can check in.
- Runs without the interface for scripts and pipelines, with the answer as
  JSON in a shape you name when a script reads it.
- Scores itself on a set of tasks: `locus-code eval` runs each task in a
  folder of its own, checks what was built, and fails a pipeline when the
  score drops.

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
| `--effort low\|medium\|high\|xhigh\|max` | how hard the model thinks in this run; see [How hard the model thinks](docs/models.md#how-hard-the-model-thinks) |
| `-c`, `--continue` | continue the most recent session of this directory |
| `-r`, `--resume [id]` | resume a saved session, from a list or by id |
| `-p`, `--print` | run one prompt and exit, without the interface |
| `--json-schema SCHEMA` | with `-p`: the answer is JSON that matches this schema |
| `--cwd DIR` | work in another directory |
| `-w`, `--worktree [name]` | work in a git worktree of its own, on its own branch |
| `--debug` | write the engine log and the wire traffic to the log directory |

## Documentation

| Page | What it covers |
|---|---|
| [Signing in, models and cost](docs/models.md) | Connecting a model provider, choosing a model and how hard it thinks, and what a session costs. |
| [Working with the agent](docs/working.md) | Work that goes on in the background, programs and saved workflows, questions, loops, goals and going back. |
| [What the agent can reach](docs/tools.md) | Code intelligence, a second opinion, tools on demand, the web, a browser, memory and media. |
| [Permissions](docs/permissions.md) | What runs without asking, what is asked first and what is refused: modes, the check on automatic mode, the sandbox, rules, trust, an administrator's settings and the audit log. |
| [The interface and sessions](docs/interface.md) | The terminal interface, saved sessions and worktrees, and what a session produced. |
| [Scripts, scoring and editors](docs/automation.md) | Running without the interface, scoring Locus Code on a set of tasks, and driving the engine from an editor. |
| [Project files and settings](docs/configuration.md) | The files a project checks in, where Locus Code keeps its own, and the environment variables it reads. |
| [The protocol](docs/protocol.md) | What the client and the engine say to each other, for an editor or another client. |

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

- A picture is sent as it is: one over 5 MB is refused, not made smaller.
- "Don't ask again" answers last for the session; write a rule in the
  settings to keep one.
- Web search needs a provider that searches; `web_fetch` reads a URL the
  agent is given on any provider.
- A message sent while the agent works is read between tool calls, not while
  the model is writing.
- The check on automatic mode is a model's reading. It is surest on a
  single command, and less sure on a line that chains several: such a line
  can be held although you asked for it, or run with a step you did not.
- A loop or a scheduled prompt runs only while its session is open: nothing
  runs in the background after Locus Code is closed.
- `run_code` needs the macOS sandbox, or bubblewrap on Linux. Elsewhere it
  is not offered unless the settings allow programs without a sandbox.
- `/autofix-pr` works on GitHub pull requests through `gh`, and only while
  the session is open.
- A question asked without waiting is set aside when the turn is stopped
  with Esc.

## Development

```bash
.venv/bin/python -m pytest tests            # engine
.venv/bin/ruff check src tests
MYPYPATH=src .venv/bin/mypy -p locus_code

cd client
npm run check            # typecheck, lint, format check and tests
npm run lint:fix         # fix what the linter can
npm run format           # format with Prettier
```

The client's lint rules (`client/eslint.config.js`) also keep its folders in
order: `acp` and `render` import nothing of the client, `state` may use both,
`input` may use `render`, `app` may use those four, and `ui` may use all of
them. A file stays under 500 lines; a function stays under 100 lines, a
complexity of 25 and four levels of nesting.

The engine keeps the same sizes. `tests/test_limits.py` fails when a file has
more than 500 lines of code or a function more than 100, and ruff checks a
complexity of 25 (`pyproject.toml`).

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
