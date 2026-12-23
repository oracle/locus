---
title: Build it with Codex
description: "OpenAI Codex with the SDK: a skill that teaches it the SDK, locus codex to start it sandboxed, a first-agent specification, and a gateway to run it on OCI."
---

# Build it with Codex

[OpenAI Codex](https://developers.openai.com/codex) builds on the SDK. Four
pieces make that work, and this page covers each:

- **The skill.** [`.agents/skills/locus/`](https://github.com/oracle/locus/tree/HEAD/.agents/skills/locus)
  is what Codex reads to use the SDK in any project: a `SKILL.md` with the
  shape of the SDK and the rules, and five reference files with every option.
  It is placed in a project, or installed once for the machine
  [as a Codex plugin](#as-a-codex-plugin).
- **`locus codex`.** The command puts the skill where Codex looks and starts
  Codex with the sandbox settings the skill's recipes need.
- **Codex on OCI Generative AI.** [`examples/codex-on-oci/`](https://github.com/oracle/locus/tree/HEAD/examples/codex-on-oci)
  runs Codex's own model on OCI, so neither Codex nor the agent it builds
  needs an account outside Oracle Cloud.
- **The scenarios.** [`codex/scenarios/`](https://github.com/oracle/locus/tree/HEAD/codex/scenarios)
  is a series of tasks Codex builds from the skill alone, each with an
  automatic check: the proof that the skill produces correct applications,
  from a first gated tool to work across OCI tenancies.

In a clone of the repository there is a fifth: [`codex/`](https://github.com/oracle/locus/tree/HEAD/codex)
holds a specification and the prompt that drives Codex through a first agent,
a controlled action and the rogue-agent challenge, each step with a
checkpoint a person can follow by hand.

## How the pieces fit

{{ locus_diagram codex-on-locus }}

| You want to | Use |
|---|---|
| Codex to build or change something with the SDK in your own project | [`locus codex run "…"`](#in-your-project); the skill is placed for you |
| the skill in every project on a machine, without placing it in each | [the plugin](#as-a-codex-plugin) |
| Codex itself to run on OCI Generative AI, with no other account | [the gateway](#codex-on-oci-generative-ai), then `locus codex run --codex-profile oci "…"` |
| to watch Codex do the Quickstart and the first controlled action | [a clone and `codex/PROMPT.md`](#a-first-agent-in-a-clone) |
| proof that Codex builds correct applications on the SDK from the skill | [`python codex/scenarios/run.py`](#scenarios) |

Codex learns the SDK from the skill, not from the web: the skill is in the
wheel, placed next to the project, and checked against the installed SDK by
the repository's tests. The model Codex thinks with and the model the agent
it writes calls are separate choices: Codex's own model is OpenAI or OCI
through the gateway; the agent's model is whatever `oci:`, `openai:` or
`anthropic:` id the task names, with the credential read from the
environment or from `~/.oci/config`, never from code.

## Requirements

<dl class="locus-facts" markdown="block">
<div markdown="block"><dt>Codex</dt><dd>The Codex CLI (<code>npm install -g @openai/codex</code>), signed in or pointed at OCI below</dd></div>
<div markdown="block"><dt>Python</dt><dd>3.11–3.14</dd></div>
<div markdown="block"><dt>SDK</dt><dd><code>pip install "locus-sdk[oci]"</code>, or the extra for your provider</dd></div>
<div markdown="block"><dt>Provider</dt><dd>OCI Generative AI, OpenAI, Anthropic, or none</dd></div>
<div markdown="block"><dt>Credential</dt><dd>An OCI profile, a key in the environment, or none</dd></div>
</dl>

## In your project

```bash
pip install "locus-sdk[oci]"
locus codex run "Build a support agent with an order lookup and a gated refund tool, with tests"
```

`locus codex run` installs the skill into `.agents/skills/locus` of the
current directory, unless `~/.agents/skills/locus` already holds it, adds a
section to `AGENTS.md`, and starts Codex with `-s workspace-write`
and `-c sandbox_workspace_write.network_access=true`: writes inside the
project, network for `pip` and the model. Without a prompt it opens an
interactive session. `--exec` runs non-interactively, `--codex-profile NAME`
selects a Codex profile such as the OCI one below, and anything after `--`
goes to Codex.

To place the skill without starting Codex:

| Command | Effect |
|---|---|
| `locus codex init` | `.agents/skills/locus` in the current project and a section about the SDK in its `AGENTS.md` |
| `locus codex init DIR` | the same, in `DIR` |
| `locus codex init --home` | `~/.agents/skills/locus`, for every project on the machine |
| `locus codex path` | where the bundled copy is, for a copy or a symlink by hand |

Codex chooses a skill by its name, so it loads this one when the task or the
project points at Locus; the section in `AGENTS.md` does that for a project.
After `init --home` a project has no such section: name Locus in the task, or
name the skill itself with `$locus` in the prompt, which always loads it.

A second `init` writes nothing a file does not need; files of yours in the
skill directory are kept.

## As a Codex plugin

The skill also installs as a Codex plugin. One install covers the machine:
every project Codex opens there has the skill, and nothing is written into
any of them.

Codex installs plugins from marketplaces. A marketplace is a catalogue of
plugins, a JSON file in a Git repository, and this repository carries one:
[`.agents/plugins/marketplace.json`](https://github.com/oracle/locus/blob/HEAD/.agents/plugins/marketplace.json)
lists a single plugin, `locus-sdk`. Codex reads the catalogue from the
repository on GitHub, so adding the repository is all it takes: installing
needs no account and no sign-in.

### Before you install

| You need | Why |
|---|---|
| Codex CLI 0.142.0 or later | It reads this plugin's manifest. `codex --version` prints yours; `npm install -g @openai/codex@latest` updates it |
| `git` on the `PATH` | Codex clones the repository with it |
| HTTPS access to `github.com` | The repository is public |

### Install

```bash
codex plugin marketplace add oracle/locus
codex plugin add locus-sdk@oracle-locus
```

| Command | What it does |
|---|---|
| `codex plugin marketplace add oracle/locus` | Clones `github.com/oracle/locus` and registers its catalogue under the name the catalogue gives itself, `oracle-locus` |
| `codex plugin add locus-sdk@oracle-locus` | Installs the plugin `locus-sdk` from the marketplace `oracle-locus` and enables it |

Both commands write to Codex's own directory, `~/.codex`, and nowhere else.

Four names appear in these commands and in Codex afterwards:

| Name | What it names |
|---|---|
| `oracle/locus` | the repository on GitHub |
| `oracle-locus` | the marketplace |
| `locus-sdk` | the plugin |
| `locus-sdk:locus` | the skill inside the plugin, as Codex lists it |

### Check the install

```bash
codex plugin list -m oracle-locus
```

The line for `locus-sdk@oracle-locus` reads `installed, enabled`. Recent
Codex releases print the plugin's version next to it, which is the version
of the SDK the skill describes. `-m` keeps the listing to this marketplace.

### Use it

Start a new Codex session: a plugin's skill becomes available in the
sessions started after the install.

The plugin writes nothing into a project, so no `AGENTS.md` section tells
Codex that the project is built on the SDK. Codex picks a skill when the
task matches its name, so name it in the task:

| In the task | What Codex does |
|---|---|
| the skill by name, `$locus-sdk:locus` | loads the skill before it starts work; this always loads it |
| the SDK by name, such as "use the Locus SDK" | matches the task to the skill and reads it |
| neither | decides from the task alone, and may build it without the SDK |

```bash
codex -s workspace-write -c sandbox_workspace_write.network_access=true \
  '$locus-sdk:locus Build a support agent with an order lookup and a gated refund tool, with tests'
```

The single quotes matter: inside double quotes the shell replaces `$locus`
with nothing. In an interactive session, type `$loc` and choose
`locus (locus-sdk)` from the list; Codex inserts the name for you.

The two settings before the task are
[the sandbox settings](#the-codex-sandbox), which `locus codex run` passes
on its own. With the plugin you start Codex yourself, so you pass them.

The plugin teaches Codex the SDK and does not install it. The project still
needs `pip install "locus-sdk[oci]"`, or the extra for your provider.

### Update or remove

```bash
codex plugin marketplace upgrade oracle-locus
codex plugin remove locus-sdk@oracle-locus
codex plugin marketplace remove oracle-locus
```

| Command | What it does |
|---|---|
| `codex plugin marketplace upgrade oracle-locus` | Fetches the repository again and brings the installed plugin up to date with it |
| `codex plugin remove locus-sdk@oracle-locus` | Uninstalls the plugin |
| `codex plugin marketplace remove oracle-locus` | Removes the marketplace from Codex |

`upgrade` is the whole update: there is no second command to run. Start a
new session afterwards.

### The plugin or `locus codex init`

| | `locus codex init` | The plugin |
|---|---|---|
| Covers | one project, or all of them with `--home` | every project on the machine |
| The skill comes from | the `locus-sdk` installed in the project | this repository |
| It describes | the release that is installed | the SDK on the `main` branch |
| Codex lists it as | `locus` | `locus-sdk:locus` |
| Named in a task with | `$locus` | `$locus-sdk:locus` |
| Tells Codex the project uses the SDK | a section in the project's `AGENTS.md` (not with `--home`) | nothing; name it in the task |
| Refreshed by | upgrading `locus-sdk`, then `locus codex init` | `codex plugin marketplace upgrade` |

Keep `locus codex init` for a project pinned to an older release: its skill
describes the SDK that is installed.

The two can be installed together. Codex then lists both skills, `locus`
and `locus-sdk:locus`. `locus codex run` places the project's copy whether
or not the plugin is installed, so with the plugin alone, start Codex
with the command under [Use it](#use-it).

### If it does not work

| You see | Cause | Do |
|---|---|---|
| `Error: missing plugin.json` from `codex plugin add`, or no `codex plugin` command at all | Codex is older than 0.142.0 | `npm install -g @openai/codex@latest` |
| `failed to run git clone`, `No such file or directory` | `git` is not on the `PATH` | Install `git`, then add the marketplace again |
| `git clone` of the repository `failed with status exit status: 128` | `git` could not fetch the repository; Codex prints the status and not git's own message | `git ls-remote https://github.com/oracle/locus.git` shows the message. Once it answers, run the command again |
| ``plugin `locus-sdk` was not found in marketplace `oracle-locus` `` | The marketplace was not added first | `codex plugin marketplace add oracle/locus`; `codex plugin marketplace list` shows what Codex has |
| Codex builds the task without the SDK | The task names neither the skill nor the SDK, or the session predates the install | Start a new session and put `$locus-sdk:locus` in the task |

## The Codex sandbox

`-s workspace-write` lets Codex write inside the project, which is where
`.venv` and the files it creates go, and nowhere else.
`-c sandbox_workspace_write.network_access=true` lets `pip` reach PyPI and
the agent reach the model; without it the sandbox has no network.
`locus codex run` passes both. To make the network setting permanent:

```toml
# ~/.codex/config.toml
[sandbox_workspace_write]
network_access = true
```

`codex exec` starts read-only, so the same two flags apply there too.

## Credentials

On OCI no secret enters the environment. The SDK reads the profile you name
from `~/.oci/config`, the OCI SDK signs each request with the key file that
profile points to, and the skill tells the agent to list the file's section
names and read nothing else from it. For OpenAI or Anthropic, export the key
in the shell that starts Codex: Codex passes its environment to the commands
it runs, which is how a program finds `OPENAI_API_KEY`, and the skill
forbids any command whose output would show it.

## Codex on OCI Generative AI

Codex speaks the Responses API and authenticates with a bearer token. OCI's
OpenAI-compatible endpoint serves chat completions and authenticates with an
OCI request signature. `examples/codex-on-oci/` is the piece between the
two: a LiteLLM gateway on loopback that translates Responses to chat
completions and signs every call with an OCI CLI profile. Nothing from
`~/.oci` leaves the machine, and Codex never holds an OCI credential.

```bash
cd examples/codex-on-oci
python3 -m venv .venv && .venv/bin/pip install "litellm[proxy]" a2a-sdk oci

export LITELLM_MASTER_KEY="sk-$(openssl rand -hex 32)"     # the gateway's own key
OCI_PROFILE=DEFAULT OCI_REGION=us-chicago-1 \
  .venv/bin/litellm --config config.yaml --host 127.0.0.1 --port 4000
```

The three packages are the LiteLLM proxy, the A2A SDK its proxy imports at
start-up, and the OCI SDK that signs the requests.

In a second shell with the same `LITELLM_MASTER_KEY` exported, install the
Codex profile and use it:

```bash
cp examples/codex-on-oci/oci.config.toml ~/.codex/
locus codex run --codex-profile oci "Build a support agent with a gated refund tool, with tests"
```

`codex -p oci` is the same without the `locus` wrapper. The profile sets
`openai.gpt-5.5` as the model; `-m` picks any other chat model id the region
serves, because the gateway's one route is a wildcard. The agent Codex writes
does not go through the gateway: it calls OCI Generative AI directly with
`model="oci:<id>"` and the same profile, as every program built with the SDK does. The
example's README has the files, a `curl` to check the gateway, and what to
change for a shared deployment.

## What the skill teaches

`SKILL.md` is the spine. It is short enough to read whole, and it carries:

- what the SDK is, and the rule that matters most: a tool with a side effect
  runs only through `gate_tool()` or `admit()`
- the working procedure: confirm the install, find the provider from the
  environment, read the reference, write the agent and an offline test, gate
  every side effect, never show a credential
- the install matrix and a first agent
- the gate, a policy kept in a file, the tool-call judge and signed tool calls
- holding for a person and resuming, in code and from a terminal
- typed answers, termination and streaming
- how to pick a multi-agent shape
- memory, persistence and RAG
- the coding harness and its backends
- offline tests with the model doubles, and evaluation suites that gate a build
- running and serving an agent from the command line
- known behaviour, and the rules

The references carry the depth, one file per area:

{{ locus_codex_references }}

Every Python snippet in the skill is checked against the installed SDK by
the repository's tests, the same check the documentation pages get. The same
tests measure the skill against the SDK: every package, every command of
`locus`, every install extra, every provider prefix and every option of
`Agent` has to be named in it, so a feature added to the SDK without the
skill fails the build.

## A first agent in a clone

```bash
git clone https://github.com/oracle/locus.git
cd locus
codex -s workspace-write -c sandbox_workspace_write.network_access=true "$(cat codex/PROMPT.md)"
```

Codex then:

1. runs the preflight of the specification and shows you the table: Python,
   the clone, write access, the network, and the provider's prerequisite;
2. confirms the provider: OCI Generative AI when `~/.oci/config` exists,
   otherwise OpenAI or Anthropic from the key in the environment, otherwise
   offline; and asks, in one message, for anything it could not detect, such
   as which OCI profile to use;
3. creates `.venv`, installs the SDK from the clone with the provider's extra,
   and writes `first_agent.py` and `controlled_refund.py` under
   `out/first-agent/`, the files from the [Quickstart](quickstart.md) and the
   [first controlled action](first-controlled-action.md);
4. runs the first agent (one live call), the controlled action and the
   rogue-agent challenge, checking each against the output the specification
   expects;
5. ends with a report: provider, versions, the three results, and where the
   files are.

If a check fails that only you can fix, such as an expired OCI session, Codex
tells you what to run in your own terminal and waits for `done`.

| File | Role |
|---|---|
| `AGENTS.md` | Loaded automatically from the repository root: the credential rule, what the agent may write, where things are |
| `.agents/skills/locus/` | The skill, discovered from the repository root like in any project |
| `codex/SPEC.md` | The specification: inputs, preflight, every step with its checkpoint, acceptance, known behaviour, the report |
| `codex/PROMPT.md` | The prompt: read the files above, run the steps, report |
| `codex/scenarios/` | The scenario series: a task and a check per directory, and the runner |

Without a conversation, put your answers in an operator-context block and
pipe both into a non-interactive session:

```bash
cat > operator-context.md <<'EOT'
Operator context. PROVIDER=oci, OCI_PROFILE=DEFAULT, OCI_REGION=us-chicago-1.
Use the default model. If a check fails, report it and stop.
EOT
{ cat operator-context.md; echo; cat codex/PROMPT.md; } | codex exec \
  -s workspace-write -c sandbox_workspace_write.network_access=true -
```

`PROVIDER=offline` runs the controlled action and the rogue-agent challenge
with no credential and skips the live call. A non-interactive session cannot
answer approval requests, so the run has to fit inside the sandbox; the flags
above are enough for every command the specification issues.

## Scenarios

[`codex/scenarios/`](https://github.com/oracle/locus/tree/HEAD/codex/scenarios)
is a series of tasks Codex builds from the skill alone. Each one is a prompt
and an automatic check that runs in the project Codex built.

{{ locus_codex_scenarios }}

```bash
python codex/scenarios/run.py --skip-live            # the offline series
python codex/scenarios/run.py --codex-profile oci    # Codex itself on OCI Generative AI
python codex/scenarios/run.py --only 13-policy-file-and-lint 16-oci-tenancies
```

The runner gives each scenario an empty directory and starts
`locus codex run --exec` there with the task. When Codex returns, the
scenario's checks run in that directory:

- the tests Codex wrote must pass;
- the behaviour the task asked for is exercised once more from outside, so a
  test that asserts nothing does not count.

Transcripts, reports and a summary table land under `out/scenarios/`.

The series is how a change to the SDK or to the skill is tried before a
release: `--locus-install "/path/to/checkout[oci]"` makes Codex install from
the checkout.

## What the agent never does

It never sees or shows a credential, installs nothing outside the project's
virtual environment, writes nothing outside the project, and makes live
model calls only where the task needs the answer. In a clone it never
modifies anything git tracks and fetches nothing from the web: the
specification is self-contained; `pip` and the model call are the only
network traffic.

## Next steps

- [Configure a model provider](configure-providers.md): the ids and the
  environment for every provider.
- [First controlled action](first-controlled-action.md): what the gate
  proves and what it does not.
- [Control-layer architecture](../concepts/control-layer.md): the
  enforcement boundary.
- [LiteLLM gateway](litellm-gateway.md): the same gateway in front of other
  providers, with virtual keys and budgets.
