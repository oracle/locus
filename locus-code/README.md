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
- Holds an answer to what its tools returned: when a turn ends on "the tests
  pass" next to a run that failed, a notice under the answer says so.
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
- Scores itself on a set of tasks: `locus code eval` runs each task in a
  folder of its own, checks what was built, and fails a pipeline when the
  score drops.

## Requirements

- macOS or Linux, on Apple silicon, Intel or ARM. On a Linux built on musl
  (Alpine), install the wheel.
- Nothing else for the one-command install: it brings its own Python and
  Node.js. The other routes need Python 3.11 or later, and Node.js 22 or
  later for the interface.
- Credentials for a model provider

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

That one command installs the `locus` command on macOS and Linux. The machine
needs no Python and no Node.js, and nothing needs an administrator:

- It fetches the release's download for the machine, about 90 MB, and checks
  it against the release's checksums before anything from it runs.
- It goes into `~/.local/share/locus-code`, about 350 MB, and the command into
  `~/.local/bin/locus`.
- Run it again to move to a newer release. `... | sh -s -- --uninstall`
  removes it; your sessions, settings and sign-ins in `~/.locus` stay.
- `... | sh -s -- --version <number>` installs a release by number, and
  `--help` lists the rest.

Then start it in a project:

```bash
cd your-project
locus
```

### The files of a release

Locus Code is one Python package that carries its terminal interface, a
Node.js program. A release is files that hold that same package, and each
gives you the `locus` command. The one command above installs the first:

| File | Install it with | It needs |
|---|---|---|
| `locus-code-<version>-<platform>.tar.gz` | `sh install.sh`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-installer.tar.gz` | `sh install.sh`, after unpacking | Python 3.11 or later, or [uv](https://docs.astral.sh/uv/) |
| `locus-code-<version>.tgz` | `npm install -g` | Node.js 22 or later, and Python 3.11 or later or uv |
| `locus_code-<version>-py3-none-any.whl` | `pipx install` | Python 3.11 or later |

On the last three routes the interface needs Node.js 22 or later on the
machine. Without it, one prompt at a time still works: `locus -p "..."`.

### The download with everything inside

```bash
tar -xzf locus-code-<version>-macos-arm64.tar.gz
sh locus-code-<version>-macos-arm64/install.sh
```

This one needs neither Python nor Node.js on the machine: both are inside, for
one kind of machine each (`macos-arm64`, `macos-x64`, `linux-x64`,
`linux-arm64`). It is the largest of the downloads for that reason, and it is
kept to what a session runs on: of the OCI SDK, for one, only the services
Locus Code uses are inside.

- It goes into `~/.local/share/locus-code/standalone`, and the command into
  `~/.local/bin/locus`. Nothing needs an administrator.
- `LOCUS_CODE_PREFIX`, `LOCUS_CODE_BIN`, `--force` and `--uninstall` work as
  for the installer below.
- `LOCUS_CODE_NODE` names another Node.js to run the interface with.
- On macOS, a download made with a browser can be held back by the system the
  first time it runs. One fetched with `curl` is not.

### The installer

```bash
tar -xzf locus-code-<version>-installer.tar.gz
sh locus-code-<version>/install.sh
```

The engine goes into `~/.local/share/locus-code` and the command into
`~/.local/bin/locus`. Nothing needs an administrator.

- `LOCUS_CODE_PREFIX` and `LOCUS_CODE_BIN` name other folders.
- A `locus` that the installer did not write is left alone, unless you pass
  `--force`.
- `sh install.sh --uninstall` removes the engine and the command. Your
  sessions, settings and sign-ins in `~/.locus` stay.

### npm

```bash
npm install -g ./locus-code-<version>.tgz
locus
```

The first run sets the Python engine up in `~/.locus/engine/<version>`, once,
in about a minute. Later runs start at once, and a newer version replaces the
engine of the older one.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_PYTHON` | the Python the engine's environment is made with |
| `LOCUS_CODE_ENGINE` | a Python that already has `locus-code`: nothing is set up |

### Python

```bash
pipx install ./locus_code-<version>-py3-none-any.whl
```

The package installs two commands, `locus` and `locus-code`. The Locus SDK,
which it depends on, installs a `locus` of its own, and an installer keeps one
of the two. Either one starts Locus Code: the SDK's command hands every line
that is not one of its own subcommands to Locus Code.

An SDK release from before that hand-over keeps such a line to itself. With
one of those, `pipx` and `pip` keep Locus Code's `locus` and `uv` may keep
either. The installer and the npm package above do not have this question, and
`locus-code` starts Locus Code on every route.

### From a source checkout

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
locus doctor
```

`python scripts/release.py --check` builds the release files into `dist/`,
installs each in a scratch folder and runs it. With `--standalone` it also
builds the download with everything inside, for the machine it runs on, and
tries it on a `PATH` that has no Python and no Node.js.

## Start

```bash
cd your-project
locus
```

The first time, no model is connected yet. Locus Code says so, shows the ways
to connect one and walks you through the one you choose; a choice that does not
work is asked again, and nothing is stored until one works. After that, `locus`
opens the interface directly. [Sign in](docs/models.md#sign-in) has the details.

Type a request and press Enter. To try the interface without a model, start
with the built-in demo model, which reacts to keywords and calls the real
tools:

```bash
locus --model demo:coder
```

| Option | Meaning |
|---|---|
| `locus "fix the failing test"` | start with this prompt |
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

### One command, shared with the Locus SDK

`locus` is also the command of the Locus SDK, and the two share it:

| You type | What runs |
|---|---|
| `locus`, `locus "a prompt"`, `locus -p ...`, any option | Locus Code |
| `locus login`, `locus logout`, `locus doctor`, `locus sessions`, `locus worktree`, `locus acp` | Locus Code |
| `locus run`, `locus serve`, `locus mcp` and the SDK's other commands | the Locus SDK |
| `locus eval` | the Locus SDK's evaluation command |
| `locus code eval` | Locus Code's own: [Scoring it on a set of tasks](docs/automation.md#scoring-it-on-a-set-of-tasks) |

`locus code ...` always means Locus Code, whatever follows. `locus --help`
lists both sets.

## Documentation

| Page | What it covers |
|---|---|
| [Signing in, models and cost](docs/models.md) | Connecting a model provider, choosing a model and how hard it thinks, and what a session costs. |
| [Working with the agent](docs/working.md) | Work that goes on in the background, programs and saved workflows, questions, loops, goals, the check of an answer and going back. |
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

### Cutting a release

A release of Locus Code is a GitHub release whose tag is
`locus-code-v<version>`, cut from `main`:

1. Set the version in `pyproject.toml`, `src/locus_code/__init__.py`, the two
   `package.json` files and `install.sh`. `python scripts/release.py` stops
   when they disagree.
2. Merge that, then publish the release:
   `gh release create locus-code-v<version> --target main --latest=false`.
   `--latest=false` keeps the repository's latest release the SDK's own.
3. Publishing starts the `Locus Code release` workflow. It builds the
   download on each kind of machine, tries it there, and attaches the
   downloads, the wheel, the npm package and the installer with their
   `SHA256SUMS`. The one-line installer fetches from that release.

`python scripts/release.py --standalone --check` builds and tries the same
on the machine it runs on.

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
