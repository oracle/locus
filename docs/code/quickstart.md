---
description: "Install Locus Code, connect a model and use it in your own project: explore the code, make a first change, build an agent on the SDK, work with Git."
---

# Quickstart

This quickstart takes you from nothing installed to a working session in your
own project: installing Locus Code, connecting a model the first time it
starts, and using it for the everyday work of a codebase.

## Before you begin

You need three things:

- A terminal on macOS, Linux or Windows.
- A code project to work in.
- A model to connect: an Oracle Cloud profile for OCI Generative AI, an API
  key of a hosted provider, or the URL and key of an endpoint of your own.

## Step 1: Install Locus Code

=== "macOS, Linux"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

    The download brings its own Python and Node.js, is checked against the
    release's checksums and needs no administrator. To move to a newer
    release, run the same command again.

=== "Windows"

    In PowerShell:

    ```powershell
    irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
    ```

    The download brings its own Python and Node.js, is checked against the
    release's checksums and needs no administrator. The agent's commands run
    in Git Bash where Git for Windows is installed, and in PowerShell where
    it is not.

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.0.0/locus-code-1.0.0.tgz
    ```

    It needs Node.js 22 or later, and Python 3.11 or later or
    [uv](https://docs.astral.sh/uv/). On Windows it needs Node.js 22.17 or
    later, or 24.2 or later. The first `locus` sets the engine up once, in
    about a minute.

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v1.0.0/locus_code-1.0.0-py3-none-any.whl
    ```

    It needs Python 3.11 or later. The interface needs Node.js 22 or later
    on the machine: on Windows, 22.17 or later, or 24.2 or later.

To confirm the install, open a new terminal and run:

```bash
locus --version
```

It prints the version of Locus Code and of the Locus SDK under it.
[Install](install.md) has every route step by step, with updating, pinning
and removing.

<figure class="locus-term" data-seconds="22.7" data-end="../img/start-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Install and first start</b></div>
<picture>
<source srcset="../img/start-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/start-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/start-poster.png" width="992" height="834" loading="lazy" alt="A terminal. The install line downloads Locus Code and prints where it was installed. locus --version prints the version of Locus Code and of the Locus SDK. locus then opens a welcome screen and a menu named Sign in that asks which provider to connect: OCI Generative AI, OCI Dedicated AI Cluster, Anthropic, OpenAI, OpenRouter, Another endpoint, Other.">
</picture>
<figcaption>The install line, the version and the first start, recorded.</figcaption>
</figure>

If the shell does not find `locus`, the folder the installer put it in is not
on your `PATH`. Run the line the installer printed, then open a new terminal.
[Troubleshooting](troubleshooting.md#starting) has the other cases.

## Step 2: Start your first session

Locus Code works in the folder it is started in. Start it in a project:

```bash
cd your-project
locus
```

The first time, no model is connected yet. Locus Code says so, shows the ways
to connect one and walks you through the one you choose: the arrow keys
move, Enter chooses, and Esc steps back to the ways to connect. Nothing is
stored until a sign-in works.

With an Oracle Cloud profile, the sign-in asks for the profile, the region
that serves the models, the compartment and the model:

<figure class="locus-term" data-seconds="18.6" data-end="../img/oci-signin-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Sign in with Oracle Cloud</b></div>
<picture>
<source srcset="../img/oci-signin-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/oci-signin-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/oci-signin-poster.png" width="992" height="652" loading="lazy" alt="A terminal. After locus login oci, a dialog named OCI profile lists the profile locus-code, browser sign-in, us-ashburn-1, and New browser sign-in. The profile locus-code is chosen and checked. A dialog named Models region offers us-chicago-1 first, where most Generative AI models are. The compartment is answered with The tenancy. A dialog named Model offers four models, and openai.gpt-oss-120b is chosen. Then: Connected OCI Generative AI with the profile locus-code. Sessions start on oci:openai.gpt-oss-120b.">
</picture>
<figcaption>A recorded Oracle Cloud sign-in. One dialog is left out: the compartment dialog shows the account's OCID.</figcaption>
</figure>

With an API key that is three steps: choose the provider, paste the key,
press Enter.

<figure class="locus-term" data-seconds="15.2" data-end="../img/connect-key-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Connect a model with an API key</b></div>
<picture>
<source srcset="../img/connect-key-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/connect-key-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/connect-key-poster.png" width="978" height="694" loading="lazy" alt="A terminal. In the Sign in menu the fourth row, OpenAI, is chosen. A dialog named API key asks to paste the key, says it is not shown and is stored on this machine only, and shows dots as the key is pasted. Then: Connected OpenAI, stored in the credentials file, readable by you only. The interface opens with the model openai:gpt-4.1, the mode Ask before changes and the project folder.">
</picture>
<figcaption>A recorded sign-in. The key goes into a field that does not show it.</figcaption>
</figure>

| You have | Choose |
|---|---|
| An Oracle Cloud profile in `~/.oci/config` | OCI Generative AI |
| An endpoint of a Dedicated AI Cluster in Oracle Cloud | OCI Dedicated AI Cluster |
| An API key of OpenAI, Anthropic or OpenRouter | that provider |
| An API key of another provider | the provider's name, typed: it is not in the menu |
| A gateway, a proxy or a local server | Another endpoint: its URL and a key |

After that, `locus` opens the interface directly, with a banner that names
the model, the permission mode and the folder. `/login` adds another sign-in
at any time, and [Connect a model](connect.md) takes each provider step by
step.

!!! tip "Look around first"

    `locus --model demo:coder` starts the built-in demo model. It needs no
    account, reacts to keywords and calls the real tools.

## Step 3: Ask your first question

Start with the project itself. Type a request and press Enter:

```text
what does this project do?
```

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>A first question</b></div>
<img class="locus-term__screen" src="../img/first-question.png" width="992" height="652" loading="lazy" alt="A Locus Code session on gemini-2.5-pro. The agent says it sees a few files and reads README.md first: eight lines that name the project orders-service and say it prices an order line, quantity times unit price, plus tax. Its answer: this project is a service that calculates the price of an order line, including tax. It appears to be a Python project, and it uses pytest for testing and ruff for linting and formatting. The AGENTS.md file suggests that it is set up for automated development with an AI agent.">
<figcaption>The answer to a first question, in a small project that prices orders. The agent read the README and the source first.</figcaption>
</figure>

Then go a level down:

```text
how are the tests run?
```

```text
where is the main entry point, and what calls it?
```

```text
explain the folder structure
```

Locus Code reads the files it needs as it goes. You do not have to hand it
context, and reading never asks for permission.

In a project with no `AGENTS.md`, `/init` writes one: the agent's notes on
how the project is built and tested, read at the start of every session.

## Step 4: Make your first code change

Ask for a small change:

```text
add a --version option to the command-line entry point
```

Locus Code finds the file, proposes the change and shows its diff. It waits
for your answer before the file changes:

- **Yes** approves this one call.
- The answer below it also stops the question for calls like it, for the
  rest of the session.
- **No, and tell the agent what to do instead** declines and takes a line of
  direction. Esc cancels the call.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>A change waits for your answer</b></div>
<img class="locus-term__screen" src="../img/first-change.png" width="992" height="652" loading="lazy" alt="A Locus Code session. A dialog named Edit file shows the change to pricing.py as a diff, 21 additions and 1 removal. In green: a constant NO_DISCOUNT, a typed table VOLUME_DISCOUNTS that holds the three tiers (500 units at 0.15, 100 units at 0.10, 50 units at 0.05), and the first line of a function volume_discount_rate. It asks: Do you want to proceed? 1. Yes. 2. Yes, and accept edits for the rest of this session. 3. No, and tell the agent what to do instead.">
<figcaption>Asked for volume discounts in three tiers, Locus Code shows the edit as a diff and waits.</figcaption>
</figure>

Steps 3 and 4 in one session, from the start screen to the tests and the linter
passing:

<figure class="locus-term" data-seconds="151.8" data-end="../img/first-session-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>A first session</b></div>
<picture>
<source srcset="../img/first-session-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/first-session-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/first-session-poster.png" width="992" height="652" loading="lazy" alt="A Locus Code session on oci:google.gemini-2.5-pro, from its start screen: a question about the project and its answer, then a request for volume discounts with tests at the boundaries. The changes to pricing.py and to the tests are shown as diffs and approved. The tests run and three fail on totals the agent had worked out wrongly; it corrects them and the seven tests pass. The linter finds the imports of the test file out of order and the agent has it fix them. The tests, the linter and the formatter pass, and the agent sums up what it changed.">
</picture>
<figcaption>A recorded session on <code>oci:google.gemini-2.5-pro</code>, started with <code>locus -m</code>. The waits on the model are cut.</figcaption>
</figure>

Shift+Tab moves between the permission modes:

| Mode | What it means |
|---|---|
| Ask before changes | the default: file changes are asked for, and so are commands that do more than read |
| Accept edits | file changes run; commands are still asked for |
| Plan | nothing changes until you approve the plan |
| Auto | nothing is asked; a second look holds what a person would want to see first |

[Permissions](permissions.md) has the rules behind each mode.

## Step 5: Build an agent on the SDK

Locus Code knows the SDK it runs on. Describe an agent, and it builds one on
the SDK from the SDK's own guide and source, then runs it:

```text
Build a Locus agent in agent.py with an order-status lookup tool on
oci:openai.gpt-oss-120b, then run it: where is order A-1042?
```

This step needs two things the earlier ones did not:

- **A Python environment with `locus-sdk` in the project.** With
  `locus-sdk` 6.11.2 or later in the environment, `locus` goes on starting
  Locus Code. With an earlier one, type `locus-code`.
- **The model's sign-in in the environment of your shell.** The agent that is
  written runs as a program of its own, and does not use the sign-in that
  `locus login` stored. [One request, one agent](building-agents.md#one-request-one-agent)
  says what to set.

[Building agents on the SDK](building-agents.md) shows the file that request
produces and what to ask for next: guardrails, several agents, memory, an
evaluation.

## Step 6: Use Git with Locus Code

Git is a conversation too:

```text
what files have I changed?
```

```text
commit my changes with a descriptive message
```

```text
create a new branch called feature/quickstart
```

```text
show me the last 5 commits
```

A Git command that changes something is shown before it runs and waits for
your answer, like any other command. One that only reads, such as
`git status` or `git log`, runs without a question. `locus -w` starts a
session in a git worktree of its own, on its own branch.

## Step 7: Fix a bug or add a feature

Describe the problem the way you would to a colleague:

```text
the export fails on an empty input: find out why and fix it
```

```text
add input validation to the sign-up form, with a test for each rule
```

Locus Code finds the code, makes the change, and runs the tests when the
project has them. Enter, while a turn runs, sends a message the agent reads
at its next step; Esc interrupts the turn.

## Step 8: Try other everyday work

```text
refactor the retry logic into one function and keep the tests green
```

```text
write unit tests for the parser
```

```text
update the README with the install steps
```

`/review` reviews the uncommitted changes, and `/rewind` returns the
conversation and the files to before a turn.

## Essential commands

### Shell commands

| Command | What it does | Example |
|---|---|---|
| `locus` | starts the interface in this folder | `locus` |
| `locus "task"` | starts with a first request | `locus "fix the failing test"` |
| `locus -p "query"` | one prompt, one answer, no interface | `locus -p "list the public functions with no test"` |
| `locus -c` | continues the most recent session of this folder | `locus -c` |
| `locus -r` | resumes a saved session, chosen from a list | `locus -r` |
| `locus -m <model>` | starts on another model | `locus -m oci:google.gemini-2.5-pro` |
| `locus login` | adds a sign-in | `locus login` |
| `locus doctor` | checks what Locus Code runs on | `locus doctor` |

### Session commands

| Command | What it does |
|---|---|
| `/help` | lists every command and key |
| `/model`, `/effort` | changes the model, or how hard it thinks |
| `/init` | writes `AGENTS.md`, the agent's notes on the project |
| `/review` | reviews the uncommitted changes |
| `/rewind` | goes back to before a turn: the conversation and the files |
| `/clear`, `/resume` | starts a new session, or resumes an earlier one |
| `/exit` | quits |

`@` mentions a file and `!` runs a shell command in the workspace.
[The interface and sessions](interface.md) lists every key and command.

## Tips for a first week

- **Say what done looks like.** "Raise the retry limit to 5 and add a test
  for it" gets further than "fix the retries".
- **Let it look before it changes.** Ask how something works first, or start
  in Plan mode, where nothing changes until you approve the plan.
- **Work in steps.** One request for the change, one for the tests, one for
  the commit.
- **Check it in.** `AGENTS.md` and the project's settings are files a team
  shares: [Project files and settings](configuration.md).

## What's next

- [Common tasks](workflows.md): recipes for understanding a codebase,
  fixing a bug, writing tests and reviewing a change.
- [Building agents on the SDK](building-agents.md): what Locus Code knows
  about the SDK, and the agents it builds.
- [Working with the agent](working.md): background work, subagents, saved
  teams and workflows, loops and goals.
- [Permissions](permissions.md): modes, rules, the sandbox, an
  administrator's settings, the audit log.
- [Scripts, scoring and editors](automation.md): Locus Code in a pipeline,
  with JSON answers.
- [Slash commands](commands.md): every `/` command, and how to add your own.
- [Skills](skills.md): teach it a procedure it loads when a task calls for
  it.

## Getting help

- **In Locus Code**: `/help` lists the commands and keys, and `locus doctor`
  says what is missing from an install.
- **Documentation**: every page of this section is in the sidebar.
- **Community**: [GitHub Discussions](https://github.com/oracle/locus/discussions)
  for questions, [issues](https://github.com/oracle/locus/issues) for
  defects.
