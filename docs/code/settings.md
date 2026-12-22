---
description: "Every Locus Code setting: the settings files and which one wins, each key of settings.json with its values, the administrator's keys, the environment variables."
---

# Settings

Locus Code reads its settings from JSON files. This page lists every key and
every environment variable. The pages linked from each row explain the
feature behind it.

## Settings files

| File | Applies to | Checked in |
|---|---|---|
| `~/.locus/settings.json` | you, in every project | no |
| `.locus/settings.json` | the project, for the whole team | yes |
| `.locus/settings.local.json` | you, in this project | no; keep it out of version control |
| the [administrator's file](permissions.md#settings-an-administrator-enforces) | everybody on the machine | written by the administrator |

How the files combine:

- For a single value, such as `model`, a later file in the table wins.
- Permission rules add up across the files, and a `deny` in any of them
  holds.
- Hooks, MCP servers, provider settings, environment variables and prices
  are tables that each file adds to.
- A feature's options, such as `memory` or `sandbox`, are merged key by key.
- A single setting or a feature that the administrator's file names, such as
  `sandbox` or `memory`, is read from that file alone, with all of its
  options. Your own value for it is not used.
- The administrator's rules, hooks, MCP servers, environment variables,
  provider settings and prices are added to everybody's.
- `model` and `defaultMode` in the administrator's file say where a session
  starts. [Settings an administrator enforces](permissions.md#settings-an-administrator-enforces)
  says how they are held.

A project's two files travel with a repository. Until you trust the folder
with `/trust`, they can only make the agent more careful: their `deny` and
`ask` rules are in force, and the rest is held back and reported. See
[Trust](permissions.md#trust).

`locus doctor` lists the files that were read, and any problem in them. A
file that is not valid JSON is reported and left out.

## An example

```json
{
  "model": "oci:openai.gpt-5.5",
  "models": ["anthropic:claude-sonnet-5-5"],
  "defaultMode": "accept-edits",
  "permissions": {
    "allow": ["Bash(npm test)", "Bash(git diff:*)"],
    "ask": ["Edit(infra/**)"],
    "deny": ["Read(.env)"]
  },
  "env": {"NODE_ENV": "test"},
  "sandbox": {"enabled": true, "network": {"allow": ["pypi.org", "registry.npmjs.org"]}},
  "memory": {"every": 6}
}
```

## Model and mode

| Key | Value | Effect |
|---|---|---|
| `model` | `"provider:model"` | the model a session starts on. `--model` and `LOCUS_CODE_MODEL` come first. See [Models](models.md#models) |
| `models` | a list of `"provider:model"` | more models offered by `/model`, besides the one in use |
| `defaultMode` | `"default"`, `"accept-edits"`, `"plan"`, `"auto"` | the [permission mode](permissions.md#modes) a session starts in. `"bypass"` counts only in your own `~/.locus/settings.json` |
| `shell` | `"bash"`, `"powershell"` | the shell the agent's commands run in, when it is not the system's usual one. See [The shell commands run in](permissions.md#the-shell-commands-run-in) |
| `providers` | an object by provider prefix | arguments for a provider's models, such as `{"oci": {"profile": "...", "region": "...", "compartment_id": "..."}}`. They come before a stored sign-in |
| `prices` | an object by model | what a model costs in USD per million tokens, where the list price is unknown or is not what you pay: `{"oci:openai.gpt-5.5": {"input": 1.25, "output": 10}}`, with `cacheRead` and `cacheWrite` when known. See [Cost](models.md#cost) |
| `reasoning` | an object | `{"effort": "low" \| "medium" \| "high" \| "xhigh" \| "max" \| "default"}` is how hard the model thinks; `{"show": false}` does not ask for the reasoning; `{"carry": false}` does not send a step's reasoning back with the next step. See [Reasoning](models.md#reasoning) |

## Permissions

| Key | Value | Effect |
|---|---|---|
| `permissions.allow` | a list of rules | calls that run without a question |
| `permissions.ask` | a list of rules | calls that are always put to you |
| `permissions.deny` | a list of rules | calls that are refused, in every mode |
| `permissions.allowBypass` | `true` | offers the bypass-permissions mode. Read from your own `~/.locus/settings.json` only |
| `permissions.disableBypass` | `true` | the bypass-permissions mode cannot be chosen. Any file may say so |
| `sandbox` | `true`, `false` or an object | the [sandbox for shell commands](permissions.md#sandbox-for-shell-commands). `true` turns it on as it comes. An object sets options, and turns it on only with `"enabled": true` among them: `enabled`, `network`, `local`, `allowWrite`, `denyRead`, `allowRead`, `excluded`, `allowUnsandboxed`, `autoAllow` |
| `autoMode` | `false` or an object | the [check on automatic mode](permissions.md#the-check-on-automatic-mode): `model`, `rules`, `holdAt`, `timeout` |

[Rules](permissions.md#rules) shows the rule grammar.

## What a session adds

| Key | Value | Effect |
|---|---|---|
| `hooks` | an object by event | programs run at lifecycle events. See [Hooks](hooks.md) |
| `mcpServers` | an object by server name | the MCP servers to connect: a `command` or a `url` each, and `"oauth": true` for one that is signed in to in the browser. `/mcp add` writes the entry, and keeps a token you type out of the file. See [MCP servers](mcp.md) |
| `env` | an object of strings | environment variables for the commands the agent runs and for hooks |
| `toolSearch` | `true`, `false` or `{"above": 12}` | when MCP tools are loaded on demand instead of all at once. See [Many tools](mcp.md#many-tools) |

## Features

Each of these takes `false` to turn the feature off, or an object of
options. `"docs": false` is the exception: the lookup stays, and keeps to the
guide shipped with the SDK.

| Key | Options, with the value when left out | Feature |
|---|---|---|
| `memory` | `extract`: `true` or `false` (`true`). `every`: turns between two looks, 1 to 100 (`6`). `model`: `"provider:model"` (the session's model) | the [notes kept between sessions](memory.md#notes-between-sessions) |
| `webSearch` | `model`: `"provider:model"` (chosen by the session's provider) | [web search](tools.md#web-search) |
| `browser` | `connect`: the address of a browser that is running (none). `headless`: `true` or `false` (`true`). `allowedDomains`: a list of hosts (none) | the [browser tools](tools.md#browser) |
| `docs` | `online`: `true` or `false` (`true`). `url`: the address of the site (`https://locusagents.ai/`) | the lookup of the [Locus documentation](tools.md#knowledge-of-locus) |
| `advisor` | `model`: `"provider:model"` (none: the tool is offered only when one is named) | the [second opinion](tools.md#a-second-opinion) from another model |
| `lsp` | an object by language (`python`, `typescript`, `go`, `rust`, `c`), each `{"command": [...]}` or `false` (the usual server found on the `PATH`) | the [language servers](tools.md#code-intelligence) |
| `media` | `image`, `speech`, `video`: who makes each kind | [pictures, speech and video made for you](tools.md#pictures-speech-and-video-made-for-you) |
| `programs` | `timeout`: seconds, at most 3600 (`600`). `workflowTimeout`: seconds, at most 3600 (`3600`). `unconfined`: `true` or `false` (`false`) | [programs that call tools](working.md#programs-that-call-tools) and saved workflows |
| `wake` | `background`: `true` or `false` (`true`) | turns nobody typed: [loops, schedules](working.md#loops-and-scheduled-prompts) and going on when background work ends |
| `goal` | `model`: `"provider:model"` (the session's model). `checks`: 1 to 50 (`10`) | [`/goal`](working.md#goals) |
| `answerCheck` | `mode`: `"notice"` or `"revise"` (`"notice"`). `model`: `"provider:model"`. `timeout`: seconds, 2 to 60 (`12`) | the [check of an answer](working.md#a-check-of-the-answer) against what the tools returned |

## Keys only the administrator's file can set

| Key | Value | Effect |
|---|---|---|
| `allowedModels` | a list of `"provider:model"` patterns with `*`, or a provider's name for all of its models | the only models a session may use |
| `permissions.managedRulesOnly` | `true` | only the administrator's `allow` rules count, and a "don't ask again" answer is not offered |
| `permissions.disableModes` | a list of `"accept-edits"`, `"plan"`, `"auto"`, `"bypass"` | modes nobody can choose |

One of these in any other file is reported and not used. See
[Settings an administrator enforces](permissions.md#settings-an-administrator-enforces).

## Environment variables

### A session

| Variable | Effect |
|---|---|
| `LOCUS_CODE_MODEL` | the model to use when `--model` is not given |
| `LOCUS_CODE_EFFORT` | the effort level to start at when `--effort` is not given |
| `LOCUS_CODE_HOME` | where settings and sessions are kept, instead of `~/.locus` |
| `LOCUS_CODE_TRUST` | `1` trusts the folder for this run, without recording it |
| `LOCUS_CODE_SHELL` | `bash` or `powershell`: the shell the agent's commands run in, for this start. It comes before `"shell"` in the settings |
| `LOCUS_CODE_POWERSHELL` | the full path of the PowerShell to use, when it is not on `PATH` |
| `LOCUS_CODE_GIT_BASH` | on Windows, the full path of the `bash.exe` of Git for Windows, when it is not where its installer puts it |
| `LOCUS_CODE_COMMAND` | set by Locus Code itself: it hands a command to the shell in this variable, and the shell removes it before the command runs. Setting it does nothing |
| `LOCUS_CODE_LOG` | the level of the engine's log: `DEBUG`, `INFO`, `WARNING` or `ERROR`. With `-p` the log goes to standard error, at `ERROR` when unset. In the interface it is kept only with `--debug`, at `WARNING` when unset. See [Debug logs](troubleshooting.md#debug-logs) |
| `LOCUS_CODE_EDIT_TOOLS` | the editing tools the model is given: `replace`, `patch` or `both` |
| `LOCUS_CODE_OFFLINE` | `1` keeps the Locus documentation to the guide shipped with the SDK |
| `LOCUS_CODE_NO_SANDBOX` | `1` leaves programs that call tools without their sandbox, so `run_code` is offered only with `"programs": {"unconfined": true}` |
| `LOCUS_CODE_IN_SANDBOX` | `1` says the session runs in a container made for it, which lets an administrator account use the bypass-permissions mode |
| `LOCUS_CODE_DEMO_DELAY` | seconds the stand-in model `demo:coder` waits between pieces of text; `0` for a script |

Without `LOCUS_CODE_EDIT_TOOLS` the choice follows the model: models that
write patches well get both sets, the others get the replace set.

### The interface

| Variable | Effect |
|---|---|
| `LOCUS_CODE_NODE` | the `node` binary that runs the interface |
| `LOCUS_CODE_CLIENT` | the built interface to run, a `cli.js`, in place of the one in the package |
| `LOCUS_CODE_THEME` | `light` or `dark`, when the terminal's background is guessed wrong |
| `NO_COLOR` | any value turns colour and text styling off |

### Model providers

| Variable | Effect |
|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and the other providers' key variables | a key in the environment is used in place of the stored sign-in for the same provider |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY` | not passed on to the commands the agent runs; `env` in the settings passes one on purpose |
| `OCI_PROFILE`, `LOCUS_OCI_PROFILE` | the Oracle Cloud profile to use; with one set, a session can start on OCI Generative AI without a stored sign-in. `LOCUS_OCI_PROFILE` is read first |
| `OCI_REGION`, `LOCUS_OCI_REGION` | the region that serves the models. `LOCUS_OCI_REGION` is read first |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in; without it, the profile's tenancy |
| `OCI_AUTH_TYPE` | `security_token` for a profile that signs in through the browser; `api_key` when unset |
| `OCI_CONFIG_FILE` | the OCI configuration file `locus login oci` reads, in place of `~/.oci/config` |

### Installing

The installer's variables (`LOCUS_CODE_VERSION`, `LOCUS_CODE_PREFIX`,
`LOCUS_CODE_BIN`, `LOCUS_CODE_DOWNLOADS`, `LOCUS_CODE_NO_MODIFY_PATH`,
`LOCUS_CODE_INSTALL_SH`) and the npm package's (`LOCUS_CODE_PYTHON`,
`LOCUS_CODE_ENGINE`) are on the [Install](install.md) page.
