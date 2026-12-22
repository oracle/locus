<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../docs/img/locus-code-logo-animated-dark.svg">
    <img src="../docs/img/locus-code-logo-animated.svg" alt="Locus Code" width="460">
  </picture>
</h1>

<p align="center">
  <strong>The coding agent of the Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK, in your terminal.</strong><br>
  <em>It reads a codebase, edits files, runs commands, and asks before it changes anything.<br>
  It knows the SDK it runs on, so the agents it writes are built on the harness.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-Apple%20silicon%20%C2%B7%20Intel-blue.svg" alt="macOS: Apple silicon and Intel">
  <img src="https://img.shields.io/badge/Linux-x64%20%C2%B7%20ARM-blue.svg" alt="Linux: x64 and ARM">
  <img src="https://img.shields.io/badge/Windows-x64-blue.svg" alt="Windows: x64">
  <img src="https://img.shields.io/badge/status-pre--release-orange.svg" alt="Status: pre-release">
  <img src="https://img.shields.io/badge/License-UPL--1.0-green.svg" alt="License: UPL-1.0">
</p>

<p align="center">
  <a href="https://locusagents.ai/code/">Documentation</a> ·
  <a href="https://locusagents.ai/code/quickstart/">Quickstart</a> ·
  <a href="https://locusagents.ai/code/install/">Install</a> ·
  <a href="https://locusagents.ai/code/building-agents/">Building agents</a> ·
  <a href="https://locusagents.ai/code/permissions/">Permissions</a>
</p>

<p align="center">
  <img src="../docs/img/locus-code.gif" width="680" alt="A terminal session: Locus Code is installed with one command, started with the locus command, asked to build an agent with an order-status lookup tool, writes the file after asking, runs it and reports the answer.">
</p>

---

## Install

macOS and Linux, recommended:

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

Windows, in PowerShell:

```powershell
irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
```

With npm:

```bash
npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus-code-0.1.0.tgz
```

With pipx:

```bash
pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus_code-0.1.0-py3-none-any.whl
```

Then start it in a project:

```bash
cd your-project
locus
```

With the first two commands the machine needs no Python and no Node.js, and
nothing needs an administrator: the download brings both. npm needs Node.js
22 or later, and Python 3.11 or later or uv; pipx needs Python 3.11 or later.

- **Checked before it runs.** The download is compared with the release's
  checksums. One that does not match is not installed.
- **Under your home folder.** On macOS and Linux the program goes into
  `~/.local/share/locus-code` and the command into `~/.local/bin/locus`. On
  Windows both go under `%LOCALAPPDATA%\Programs\locus-code`, and its `bin`
  folder is put on your `PATH`.
- **Update:** run the same command again.
- **Remove:** `... | sh -s -- --uninstall`. Your sessions, settings and
  sign-ins in `~/.locus` stay.
- **A release by number:** `... | sh -s -- --version <number>`. `--help`
  lists the rest.
- **On Windows** the options are `-Uninstall`, `-Version <number>` and
  `-Help`, given to the script run as a block:
  [Install](https://locusagents.ai/code/install/#update-pin-uninstall) has
  the line.
- **Commands on Windows** run in Git Bash where Git for Windows is
  installed, and in PowerShell where it is not.

Each route in detail, and a plain installer for a machine that has Python:
[other ways to install](#other-ways-to-install).

## The first minute

1. **Start it in a project.** `locus` opens the interface in the folder you
   are in.
2. **Connect a model.** The first time, Locus Code shows the ways to connect
   one and walks you through the one you choose: an Oracle Cloud profile, an
   API key, or the URL and key of an endpoint of your own.
3. **Ask.** Type a request and press Enter. Reading never asks; a file change
   shows its diff and a command shows its line, and each waits for your
   answer.

```text
> Build a Locus agent in agent.py with an order-status lookup tool on
  oci:openai.gpt-5.5, then run it: where is order A-1042?
```

To look around before connecting anything, the built-in demo model reacts to
keywords and calls the real tools:

```bash
locus --model demo:coder
```

## What it does

### It codes with you

- Works in the folder it is started in: reads, searches, edits and writes
  files, runs shell commands, fetches a URL, keeps a task list.
- Plans first when asked: plan mode changes nothing until the plan is
  approved.
- Shows its reasoning where the model returns it, and what a command prints
  while it runs.
- Reads a message you send while it works, at its next step.
- Goes back: `/rewind` returns the conversation, and the files the agent
  changed, to before a turn.

### It asks first

- Asks before a file change or a command, with the diff or the command line,
  and a title in plain words above the command.
- Looks twice in automatic mode: a small model reads each command before it
  runs, and a push, a deploy or a delete you did not ask for is put to you.
- Runs the agent's shell commands in a sandbox when you turn it on: they
  write only in the project, and reach only the network you open.
- Follows the settings an administrator enforces: rules nobody loosens, modes
  turned off, the models that may be used.
- Records each permission decision in a hash-chained audit log.

### It knows Locus

- The SDK's guide, its source and the documentation are at hand, matched to
  the installed version. It does not answer questions about Locus from
  memory.
- Asked for an agent, it builds one on the SDK and runs it:
  [Building agents on the SDK](https://locusagents.ai/code/building-agents/).

### It works like a team

- Delegates to subagents with their own context, several at once, in the
  background, each in a git worktree of its own when you want that.
- Writes a short program that calls its tools when a task is many small
  steps. The program runs in a sandbox, and each call is checked and shown.
- Keeps a team of subagents and a workflow by name: `/team` and `/workflow`.
- Goes on without being asked each time: `/loop` repeats a prompt, `/goal`
  works until a check of what it did says the condition holds.
- Holds an answer to what its tools returned: an answer that says "the tests
  pass" next to a run that failed gets a notice under it.

### It runs on your models

- OCI Generative AI, and every other provider the SDK supports, with several
  sign-ins side by side: `/model` moves a session between them.
- `/effort` sets how hard the model thinks, from `low` to `max`, on the
  models that have the setting.
- Takes a picture pasted into the prompt, and makes pictures, speech and
  video where a provider you are signed in to offers it.
- Searches the web where the provider offers it, and drives a browser for
  pages a plain fetch cannot read.

### It remembers, and it automates

- Saves every session and resumes it later, in a git worktree of its own
  when several work on one repository.
- Keeps notes between sessions, and turns what it worked out into a skill
  with `/learn`.
- Loads project instructions, custom commands, subagents, skills, hooks and
  MCP servers from files a team checks in.
- Asks the language servers on the machine where a name is defined, where it
  is used, and what the type checker says.
- Runs without the interface in scripts and pipelines, with the answer as
  JSON in a shape you name: `locus -p "..."`.
- Scores itself on a set of tasks, and fails a pipeline when the score drops:
  `locus code eval`.

## Run it

| Option | Meaning |
|---|---|
| `locus "fix the failing test"` | start with this prompt |
| `-m`, `--model provider:model` | the model for this run |
| `--mode default\|accept-edits\|plan\|auto` | the permission mode to start in |
| `--effort low\|medium\|high\|xhigh\|max` | how hard the model thinks in this run |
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
| `locus code eval` | Locus Code's own |
| `locus-code ...` | Locus Code, whatever follows |

`locus code ...` always means Locus Code, whatever follows. `locus --help`
lists both sets.

## Documentation

The documentation is on the site, under
[Locus Code](https://locusagents.ai/code/):

| Page | What it covers |
|---|---|
| **Get started** | |
| [Quickstart](https://locusagents.ai/code/quickstart/) | Install, connect a model, a first question, a first change, a first agent, Git. |
| [Install](https://locusagents.ai/code/install/) | The one command on macOS, Linux and Windows, updating, pinning, removing, and the routes through npm and pipx. |
| [Connect a model](https://locusagents.ai/code/connect/) | Each way to connect a model, step by step: Oracle Cloud, a Dedicated AI Cluster, a key, a local server, a gateway. |
| [Signing in, models and cost](https://locusagents.ai/code/models/) | Providers side by side, choosing a model and how hard it thinks, what a session costs. |
| [Common tasks](https://locusagents.ai/code/workflows/) | Recipes: understand a codebase, fix a bug, write tests, plan, review, script. |
| **Work with it** | |
| [Building agents on the SDK](https://locusagents.ai/code/building-agents/) | What Locus Code knows about Locus, and an agent built and run from one request. |
| [Working with the agent](https://locusagents.ai/code/working/) | Background work, subagents, saved teams and workflows, loops, goals, the check of an answer, going back. |
| [What the agent can reach](https://locusagents.ai/code/tools/) | Code intelligence, a second opinion, the web, a browser, memory, pictures. |
| [The interface and sessions](https://locusagents.ai/code/interface/) | Every key, saved sessions, worktrees, what a session produced. |
| [Instructions and memory](https://locusagents.ai/code/memory/) | The instruction files a project keeps, and the notes the agent keeps between sessions. |
| **Extend it** | |
| [Skills](https://locusagents.ai/code/skills/) | A procedure in a folder that the agent loads when a task calls for it, and how to add one. |
| [Subagents](https://locusagents.ai/code/subagents/) | The built-in helper types, and how to define one with its own tools, model and instructions. |
| [Hooks](https://locusagents.ai/code/hooks/) | Programs of yours that run at fixed points of a session, and can refuse a call or send the agent back. |
| [MCP servers](https://locusagents.ai/code/mcp/) | Connecting a tracker, a database or another system as tools. |
| **Stay in control** | |
| [Permissions](https://locusagents.ai/code/permissions/) | Modes, the check on automatic mode, the sandbox, rules, trust, an administrator's settings, the audit log. |
| [Project files and settings](https://locusagents.ai/code/configuration/) | The files a project checks in, and where Locus Code keeps its own. |
| **Automate** | |
| [Scripts, scoring and editors](https://locusagents.ai/code/automation/) | Running without the interface, scoring on a set of tasks, driving the engine from an editor. |
| [The protocol](https://locusagents.ai/code/protocol/) | What the client and the engine say to each other, for an editor or another client. |
| **Reference** | |
| [CLI reference](https://locusagents.ai/code/cli/) | Every command and option of `locus`. |
| [Slash commands](https://locusagents.ai/code/commands/) | Every `/` command, by task, and how to add your own. |
| [Settings](https://locusagents.ai/code/settings/) | Every key of `settings.json`, and every environment variable. |
| [Tools reference](https://locusagents.ai/code/tools-reference/) | Every tool the agent has, and what the permission gate counts it as. |
| [Troubleshooting](https://locusagents.ai/code/troubleshooting/) | What to check when it does not start, does not sign in, refuses a call or runs slowly. |

The pages are in this repository under [`docs/code/`](../docs/code/).

## How it is built

Locus Code is two programs that ship as one. They talk over the
[Agent Client Protocol](https://agentclientprotocol.com), so an editor that
speaks the protocol can drive the same engine.

| Part | Written in | What it does |
|---|---|---|
| The client, [`client/`](client/) | TypeScript | The interface in the terminal. It draws what the engine reports and returns the person's decisions. |
| The engine, [`src/locus_code/engine/`](src/locus_code/engine/) | Python | The agent loop of the Locus SDK, the tools, the permission gate, the saved sessions. Tools run here. |
| The Locus SDK | Python | The released `locus-sdk` package: its agent loop, coding harness, permission rules, admission gate, hooks, skills and MCP client. |

## Other ways to install

A release carries the same program in five kinds of file, and each gives you
the `locus` command. The one command at the top installs the first on macOS
and Linux, and the second on Windows.

| File of a release | Install it with | It needs |
|---|---|---|
| `locus-code-<version>-<platform>.tar.gz` | `sh install.sh`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-windows-x64.zip` | `install.cmd`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-installer.tar.gz` | `sh install.sh`, after unpacking | Python 3.11 or later, or [uv](https://docs.astral.sh/uv/) |
| `locus-code-<version>.tgz` | `npm install -g` | Node.js 22 or later, and Python 3.11 or later or uv |
| `locus_code-<version>-py3-none-any.whl` | `pipx install` | Python 3.11 or later |

- The download with everything inside exists for `macos-arm64`, `macos-x64`,
  `linux-x64`, `linux-arm64` and `windows-x64`. On a Linux built on musl,
  such as Alpine, install the wheel.
- On the last three routes the interface needs Node.js 22 or later on the
  machine: in a Windows console, 22.17 or later, or 24.2 or later. Without
  it, one prompt at a time still works: `locus -p "..."`.
- Every route installs two commands, `locus` and `locus-code`. The Locus SDK
  installs a `locus` of its own, and in a project's Python environment that
  one is found first. From `locus-sdk` 6.11.2 it hands every line that is
  not one of its subcommands to Locus Code. An earlier one keeps such a line
  to itself; `locus-code` starts Locus Code on every route.

[Install](https://locusagents.ai/code/install/) has each route step by step,
with the variables each one reads.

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

## Limits in this version

- On Windows there is no sandbox for shell commands: the permission rules
  and the questions are what a command passes. The download is built for
  x64; Windows 11 on ARM runs it, Windows 10 on ARM does not.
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

On GitHub, Locus Code has a pipeline of its own, apart from the SDK's:

| Workflow | Runs for | What it does |
|---|---|---|
| `Locus Code` (`locus-code.yml`) | a pull request or a push to `main` that changes this folder, its pages under `docs/code/`, or the SDK source the engine runs on | the client's checks and end-to-end run, the engine's lint, type check and tests, and for a pull request the download on five kinds of machine |
| `Locus Code release` (`locus-code-release.yml`) | a published release tagged `locus-code-v<version>` | checks the tag against the version in the tree, runs the same checks on the tagged commit, builds the downloads and attaches them with their checksums |

A pull request that changes only Locus Code does not run the SDK's unit
matrix, integration tests, notebooks or image (`scripts/ci_changes.py`
decides).

`python scripts/release.py --check` builds the release files into `dist/`,
installs each in a scratch folder and runs it. With `--standalone` it also
builds the download with everything inside, for the machine it runs on, and
tries it on a `PATH` that has no Python and no Node.js.

### Cutting a release

A release of Locus Code is a GitHub release whose tag is
`locus-code-v<version>`, cut from `main`:

1. Set the version in `pyproject.toml`, `src/locus_code/__init__.py`, the two
   `package.json` files, `install.sh` and `install.ps1`.
   `python scripts/release.py` stops when they disagree. The npm and pipx install lines of the pages name the
   release too; `tests/docs/test_locus_code_install_lines.py` lists the ones
   left behind.
2. Merge that, then publish the release:
   `gh release create locus-code-v<version> --target main --latest=false`.
   `--latest=false` keeps the repository's latest release the SDK's own.
3. Publishing starts the `Locus Code release` workflow. It builds the
   download on each kind of machine, tries it there, and attaches the
   downloads, the wheel, the npm package and the installer with their
   `SHA256SUMS`. The one-line installers fetch from that release.
4. Its last job runs the install line on each kind of machine against the
   release it has just filled. A release whose install line fails ends red.

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
