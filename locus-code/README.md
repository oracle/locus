<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../docs/img/locus-code-logo-animated-dark.svg">
    <img src="../docs/img/locus-code-logo-animated.svg" alt="Locus Code" width="460">
  </picture>
</h1>

<p align="center">
  <strong>Describe the workflow. It builds the agents.</strong><br>
  <em>Locus Code is the coding agent of the Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK, in your terminal.<br>
  It reads a codebase, edits files, runs commands, and asks before it changes anything.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-Apple%20silicon%20%C2%B7%20Intel-blue.svg" alt="macOS: Apple silicon and Intel">
  <img src="https://img.shields.io/badge/Linux-x64%20%C2%B7%20ARM-blue.svg" alt="Linux: x64 and ARM">
  <img src="https://img.shields.io/badge/Windows-x64-blue.svg" alt="Windows: x64">
  <img src="https://img.shields.io/badge/status-generally%20available-brightgreen.svg" alt="Status: generally available">
  <img src="https://img.shields.io/badge/License-UPL--1.0-green.svg" alt="License: UPL-1.0">
</p>

<p align="center">
  <a href="https://locusagents.ai/code/">Documentation</a> ·
  <a href="https://locusagents.ai/code/quickstart/">Quickstart</a> ·
  <a href="https://locusagents.ai/code/install/">Install</a> ·
  <a href="https://locusagents.ai/code/connect/">Connect a model</a> ·
  <a href="https://locusagents.ai/code/guides/">Guides</a> ·
  <a href="https://locusagents.ai/code/reference/">Reference</a> ·
  <a href="https://locusagents.ai/code/releases/">Release notes</a>
</p>

<p align="center">
  <picture>
    <source type="image/avif" srcset="../docs/code/img/locus-code-animated.avif">
    <img src="../docs/img/locus-code.gif" width="840" alt="A terminal session, shortened. Locus Code starts on oci:xai.grok-4.7 and is asked for an incident war room on the Locus SDK: three specialists read the logs, the metrics and the deploys in parallel, a commander names the root cause, and the rollback is held for a person. It reads the SDK guide, writes war_room.py, asks before each edit and each command, runs the program on the collected telemetry, and ends with the cause named and the rollback held.">
  </picture>
</p>

---

## Install

macOS and Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

Windows, in PowerShell:

```powershell
irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
```

The machine needs no Python and no Node.js, and nothing needs an
administrator: the download brings both and goes under your home folder. It
is compared with the release's checksums before anything from it runs.

When a newer release is out, Locus Code says so in one line as a session
opens, and `locus upgrade` installs it.

<details>
<summary><strong>With npm or pipx, a release by number, uninstall</strong></summary>

With npm, which needs Node.js 22 or later, and Python 3.11 or later or
[uv](https://docs.astral.sh/uv/):

```bash
npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.5.2/locus-code-1.5.2.tgz
```

With pipx, which needs Python 3.11 or later:

```bash
pipx install https://github.com/oracle/locus/releases/download/locus-code-v1.5.2/locus_code-1.5.2-py3-none-any.whl
```

- **Update:** `locus upgrade`, the way Locus Code was installed: the install
  line, npm or pipx. `locus upgrade --check` only says whether a newer
  release is out. Running the install line again upgrades too.
- **A release by number:** `... | sh -s -- --version <number>`. `--help`
  lists the rest.
- **Remove:** `... | sh -s -- --uninstall`.
- **On Windows** the options are `-Version <number>`, `-Uninstall` and
  `-Help`.
- On macOS and Linux the program goes into `~/.local/share/locus-code` and
  the command into `~/.local/bin/locus`. On Windows both go under
  `%LOCALAPPDATA%\Programs\locus-code`, and its `bin` folder is put on your
  `PATH`.
- Removing it leaves your sessions, settings and sign-ins in `~/.locus`.
- On Windows the options are given to the script run as a block:
  [Install](https://locusagents.ai/code/install/#update-pin-uninstall) has
  the line.
- Every route installs two commands, `locus` and `locus-code`.

[Install](https://locusagents.ai/code/install/) has each route step by step,
and [other ways to install](#other-ways-to-install) lists the files of a
release.

</details>

## Your first session

**1. Start it in a project.**

```bash
cd your-project
locus
```

<p align="center">
  <picture>
    <source type="image/avif" srcset="../docs/code/img/start-animated.avif">
    <img src="../docs/code/img/start-poster.png" width="840" alt="A terminal. The install line downloads Locus Code and prints where it was installed. locus --version prints the version of Locus Code and of the Locus SDK. locus then opens a welcome screen and a menu named Sign in that asks which provider to connect, OCI Generative AI first.">
  </picture>
</p>

**2. Connect a model.** The first start shows the ways to connect one and
walks you through the one you choose. With an Oracle Cloud profile, Locus
Code reads no key and stores none: it keeps the profile's name, the region,
the compartment and how the profile signs in.

<p align="center">
  <img src="../docs/code/img/oci-connected.png" width="840" alt="The end of the Oracle Cloud sign-in. The four answers, OCI profile, Models region, Compartment and Model, then: Connected OCI Generative AI. Stored in the credentials file, readable by you only. Sessions start on oci:openai.gpt-oss-120b. Other models: /model inside a session.">
</p>

**3. Ask.** Type a request and press Enter. Reading never asks. A file change
shows its diff, a command shows its line, and each waits for your answer.

```text
> what does this project do?
> Add volume discounts: 5% from 50 units, 10% from 100, 15% from 500. Test the boundaries.
```

<p align="center">
  <img src="../docs/code/img/first-change.png" width="840" alt="Locus Code shows the change to pricing.py as a diff in a dialog named Edit file: a constant NO_DISCOUNT and a typed table VOLUME_DISCOUNTS with the three tiers. Under it: Do you want to proceed? with three answers: Yes; Yes, and accept edits for the rest of this session; No, and tell the agent what to do instead.">
</p>

No account yet? The built-in demo model reacts to keywords and calls the real
tools, so you can look around first:

```bash
locus --model demo:coder
```

The [Quickstart](https://locusagents.ai/code/quickstart/) goes on from here:
a first change, an agent on the SDK, Git, and the commands worth knowing.

## Agents from one request

Locus Code knows the SDK it runs on. The SDK's guide and source are at hand,
matched to the version installed in the project, so it does not write Locus
code from memory. Name the parts you want and it builds on them, then runs
the result.

This is one request, made in a project that holds an on-call runbook and what
was collected during an incident:

```text
> Build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b:
  three specialists read the logs, the metrics and the deploys in parallel,
  a commander names the root cause, and the rollback is held for a person.
  Then run it on telemetry/.
```

What it wrote, in one file:

- three specialists that run side by side, each with one read-only tool;
- a commander that names the root cause from their evidence;
- a rollback behind the SDK's admission gate, which holds a production change
  for a person and records the hold in an audit trail.

Then it ran it. The last lines of the run:

```text
commander_stop interrupted
rollback_held approval_id=appr-c79f2e2a1cfe2a87-1 action=rollback asset=checkout-api
audit_chain_valid True
```

The rollback did not run: it waits for a person, with the commander's reason.
[Building agents on the SDK](https://locusagents.ai/code/building-agents/)
has the file as it was written and what to ask for.

## What it does

| | |
|---|---|
| **Codes with you** | Reads, searches, edits and writes files, runs shell commands, keeps a task list. Plans first when asked, and `/rewind` takes the conversation and the files back to before a turn. [Working with the agent](https://locusagents.ai/code/working/) · [Going back](https://locusagents.ai/code/rewind/) |
| **Asks first** | Shows the diff or the command line before it acts. In automatic mode a small model reads each command first, and a push, a deploy or a delete you did not ask for is put to you. [Permissions](https://locusagents.ai/code/permissions/) · [Automatic mode](https://locusagents.ai/code/auto-mode/) |
| **Keeps a record** | Runs the agent's commands in a sandbox when you turn it on, and writes each permission decision to a hash-chained audit log. [Sandbox](https://locusagents.ai/code/sandbox/) · [Audit log](https://locusagents.ai/code/audit/) |
| **Builds on the SDK** | Asked for an agent, a pipeline or a gate, it writes it on the Locus SDK from the SDK's own guide and source, and runs it. [Building agents on the SDK](https://locusagents.ai/code/building-agents/) |
| **Works like a team** | Delegates to subagents, several at once and in the background. `/team` and `/workflow` keep a team by name, `/loop` repeats a prompt, `/goal` works until a check says the condition holds. [Teams and workflows](https://locusagents.ai/code/teams/) · [Goals](https://locusagents.ai/code/goals/) |
| **Checks its own answer** | An answer that says "the tests pass" next to a run that failed gets a notice under it. [The check of an answer](https://locusagents.ai/code/answer-check/) |
| **Fits your project** | Loads project instructions, skills, commands of your own, hooks and MCP servers from files a team checks in. [Skills](https://locusagents.ai/code/skills/) · [Hooks](https://locusagents.ai/code/hooks/) · [MCP servers](https://locusagents.ai/code/mcp/) |
| **Remembers** | Saves every session and resumes it, keeps notes between sessions, and works in a git worktree of its own when several sessions share a repository. [Sessions](https://locusagents.ai/code/sessions/) · [Instructions and memory](https://locusagents.ai/code/memory/) |
| **Runs without you** | One prompt in a script or a pipeline, with the answer as JSON in a shape you name, and a score on a set of tasks that fails a pipeline when it drops. [Scripts and pipelines](https://locusagents.ai/code/automation/) · [Scoring on a set of tasks](https://locusagents.ai/code/eval/) |
| **Follows your administrator** | Rules nobody loosens, modes turned off, the models that may be used. [For administrators](https://locusagents.ai/code/administrators/) |

## Models

Locus Code runs on the models you connect, Oracle Cloud first. Several
sign-ins live side by side, and `/model` moves a session between them.

| You have | Connect it with |
|---|---|
| An Oracle Cloud account with Generative AI | `locus login oci` |
| A model of your own on a Dedicated AI Cluster | `locus login dedicated` |
| An OpenAI API key | `locus login openai` |
| An Anthropic API key | `locus login anthropic` |
| A key for OpenRouter or another hosted provider | `locus login openrouter` |
| Ollama, LM Studio, vLLM or llama.cpp on this machine | `locus login ollama` |
| A gateway, a proxy or a server at an address of its own | `locus login --url <address> --name <name>` |

A session signed in to OCI Generative AI starts on `oci:openai.gpt-oss-120b`.
The sign-in and the `/model` menu offer four models from Oracle's
[list of pretrained models](https://docs.oracle.com/en-us/iaas/Content/generative-ai/pretrained-models.htm):

- `oci:openai.gpt-oss-120b`
- `oci:google.gemini-2.5-pro`
- `oci:xai.grok-4.7`
- `oci:meta.llama-4-maverick-17b-128e-instruct-fp8`

Any other model id your account reaches can be typed. The models Oracle
serves differ by region, and an account reaches the ones its policies allow.
[Connect a model](https://locusagents.ai/code/connect/) has every way in step
by step, with a picture of each dialog.

## Run it

```bash
locus                                # the interface, in the folder you are in
locus "fix the failing test"         # start with this prompt
locus -c                             # continue the most recent session here
locus -m oci:google.gemini-2.5-pro   # another model for this run
locus --mode plan                    # change nothing until the plan is approved
locus -p "summarize the last commit" # one prompt, no interface, for scripts
locus upgrade                        # install the newest release
```

The [CLI reference](https://locusagents.ai/code/cli/) has every option, and
[slash commands](https://locusagents.ai/code/commands/) has what you type
inside a session.

`locus` is also the command of the Locus SDK, and the two share it. A line
that is not one of the SDK's subcommands starts Locus Code; `locus run`,
`locus serve` and the SDK's other commands stay the SDK's. `locus-code`
always starts Locus Code.
[One command, shared with the SDK](https://locusagents.ai/code/install/#one-command-shared-with-the-sdk)
has the table.

## Documentation

The documentation is on the site, under
[Locus Code](https://locusagents.ai/code/), in three parts.

### Get started

[Overview](https://locusagents.ai/code/overview/) · [Quickstart](https://locusagents.ai/code/quickstart/) · [Install](https://locusagents.ai/code/install/) · [Connect a model](https://locusagents.ai/code/connect/) · [Signing in, models and cost](https://locusagents.ai/code/models/) · [Common tasks](https://locusagents.ai/code/workflows/)

### Guides

The [Guides](https://locusagents.ai/code/guides/) page opens this part.

| Group | Pages |
|---|---|
| **Understand it** | [How Locus Code works](https://locusagents.ai/code/how-it-works/) · [Building agents on the SDK](https://locusagents.ai/code/building-agents/) · [Getting good results](https://locusagents.ai/code/best-practices/) |
| **Work with it** | [Working with the agent](https://locusagents.ai/code/working/) · [The interface](https://locusagents.ai/code/interface/) · [Sessions](https://locusagents.ai/code/sessions/) · [Worktrees](https://locusagents.ai/code/worktrees/) · [A workspace somewhere else](https://locusagents.ai/code/remote/) · [Long conversations](https://locusagents.ai/code/context/) · [Going back](https://locusagents.ai/code/rewind/) · [Instructions and memory](https://locusagents.ai/code/memory/) · [What the agent can reach](https://locusagents.ai/code/tools/) |
| **Longer work** | [Background work](https://locusagents.ai/code/background/) · [Goals](https://locusagents.ai/code/goals/) · [The check of an answer](https://locusagents.ai/code/answer-check/) · [Suggested next message](https://locusagents.ai/code/suggestions/) · [Loops and schedules](https://locusagents.ai/code/schedules/) · [Teams and workflows](https://locusagents.ai/code/teams/) |
| **Extend it** | [Skills](https://locusagents.ai/code/skills/) · [Subagents](https://locusagents.ai/code/subagents/) · [Commands of your own](https://locusagents.ai/code/custom-commands/) · [Hooks](https://locusagents.ai/code/hooks/) · [MCP servers](https://locusagents.ai/code/mcp/) |
| **Stay in control** | [Permissions](https://locusagents.ai/code/permissions/) · [Permission modes](https://locusagents.ai/code/permission-modes/) · [Automatic mode](https://locusagents.ai/code/auto-mode/) · [Sandbox](https://locusagents.ai/code/sandbox/) · [Security](https://locusagents.ai/code/security/) · [What leaves the machine](https://locusagents.ai/code/privacy/) · [Audit log](https://locusagents.ai/code/audit/) · [Traces of your sessions](https://locusagents.ai/code/telemetry/) · [For administrators](https://locusagents.ai/code/administrators/) · [Project files and settings](https://locusagents.ai/code/configuration/) |
| **Automate** | [Scripts and pipelines](https://locusagents.ai/code/automation/) · [Scoring on a set of tasks](https://locusagents.ai/code/eval/) · [In an editor](https://locusagents.ai/code/editors/) |

### Reference

The [Reference](https://locusagents.ai/code/reference/) page opens this part.

| Group | Pages |
|---|---|
| **Commands** | [CLI reference](https://locusagents.ai/code/cli/) · [Slash commands](https://locusagents.ai/code/commands/) · [Keyboard shortcuts](https://locusagents.ai/code/keys/) |
| **Configuration** | [Settings](https://locusagents.ai/code/settings/) · [Environment variables](https://locusagents.ai/code/env/) · [Permission rules](https://locusagents.ai/code/permission-rules/) · [Hooks reference](https://locusagents.ai/code/hooks-reference/) |
| **What it uses and writes** | [Tools reference](https://locusagents.ai/code/tools-reference/) · [Output formats](https://locusagents.ai/code/output/) · [Files and folders](https://locusagents.ai/code/files/) · [The protocol](https://locusagents.ai/code/protocol/) |
| **Help** | [Troubleshooting](https://locusagents.ai/code/troubleshooting/) · [Glossary](https://locusagents.ai/code/glossary/) · [Release notes](https://locusagents.ai/code/releases/) |

The pages are in this repository under [`docs/code/`](../docs/code/).

## How it is built

Locus Code is two programs that ship as one, built on the
[Locus SDK](../README.md). They talk over the
[Agent Client Protocol](https://agentclientprotocol.com), so an editor that
speaks the protocol can drive the same engine.

| Part | Written in | What it does |
|---|---|---|
| The client, [`client/`](client/) | TypeScript | The interface in the terminal. It draws what the engine reports and returns the person's decisions. |
| The engine, [`src/locus_code/engine/`](src/locus_code/engine/) | Python | The agent loop of the Locus SDK, the tools, the permission gate, the saved sessions. Tools run here. |
| The Locus SDK | Python | The released `locus-sdk` package: its agent loop, coding harness, permission rules, admission gate, hooks, skills and MCP client. |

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
- The Locus SDK installs a `locus` of its own, and in a project's Python
  environment that one is found first. From `locus-sdk` 6.11.2 it hands
  every line that is not one of its subcommands to Locus Code. An earlier
  one keeps such a line to itself; `locus-code` starts Locus Code on every
  route.
- On Windows the agent's commands run in Git Bash where Git for Windows is
  installed, and in PowerShell where it is not.

## Contributing

See [CONTRIBUTING.md](../CONTRIBUTING.md) for how to propose a change.
Locus Code is built and checked from this folder.

From a source checkout:

```bash
cd locus-code
python -m venv .venv
.venv/bin/pip install -e .

cd client
npm install
npm run bundle:py        # builds the client into the Python package
```

Check the result with `locus doctor`. Then the checks a pull request runs:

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
   `python scripts/release.py` stops when they disagree. The npm and pipx
   install lines of the pages name the release too;
   `tests/docs/test_locus_code_install_lines.py` lists the ones left behind.
2. Merge that, then publish the release:
   `gh release create locus-code-v<version> --target main --latest=false`.
   `--latest=false` keeps the repository's latest release the SDK's own.
3. Publishing starts the `Locus Code release` workflow. It builds the
   download on each kind of machine, tries it there, and attaches the
   downloads, the wheel, the npm package and the installer with their
   `SHA256SUMS`. The one-line installers fetch from that release.
4. Its last job runs the install line on each kind of machine against the
   release it has just filled. A release whose install line fails ends red.

## Security

Please do not report a vulnerability in a public issue. The
[security guide](../SECURITY.md) has the process for reporting one.
[Security](https://locusagents.ai/code/security/) describes what Locus Code
trusts, and [What leaves the machine](https://locusagents.ai/code/privacy/)
what is sent where.

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
