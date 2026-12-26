---
description: "Every Locus Code setting: the settings files and which one wins, each key of settings.json with its values, and the keys only an administrator can set."
---

# Settings

Locus Code reads its settings from JSON files. This page lists every key.
The pages linked from each row explain the feature behind it.

## Settings files

| File | Applies to | Checked in |
|---|---|---|
| `~/.locus/settings.json` | you, in every project | no |
| `.locus/settings.json` | the project, for the whole team | yes |
| `.locus/settings.local.json` | you, in this project | no; keep it out of version control |
| the [administrator's file](administrators.md) | everybody on the machine | written by the administrator |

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
  starts. [Settings an administrator enforces](administrators.md)
  says how they are held.

A project's two files travel with a repository. Until you trust the folder
with `/trust`, they can only make the agent more careful: their `deny` and
`ask` rules are in force, and the rest is held back and reported. See
[Trust](security.md#trust).

`locus doctor` lists the files that were read, and any problem in them. A
file that is not valid JSON is reported and left out.

## An example

```json
{
  "model": "oci:openai.gpt-oss-120b",
  "models": ["openai:gpt-4.1"],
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
| `prices` | an object by model | what a model costs in USD per million tokens, where the list price is unknown or is not what you pay: `{"oci:openai.gpt-oss-120b": {"input": 0.15, "output": 0.6}}`, with `cacheRead` and `cacheWrite` when known. See [Cost](models.md#cost) |
| `budget` | an object | the most a session may spend: `{"maxCostUsd": 5}` in US dollars, `{"maxTokens": 2000000}` in tokens sent and received, or both. No model call starts past it. `/budget` and `--budget` hold over it for one session. See [A spending limit](models.md#a-spending-limit) |
| `reasoning` | an object | `{"effort": "low" \| "medium" \| "high" \| "xhigh" \| "max" \| "default"}` is how hard the model thinks; `{"show": false}` does not ask for the reasoning; `{"carry": false}` does not send a step's reasoning back with the next step. See [Reasoning](models.md#reasoning) |

## Permissions

| Key | Value | Effect |
|---|---|---|
| `permissions.allow` | a list of rules | calls that run without a question |
| `permissions.ask` | a list of rules | calls that are always put to you |
| `permissions.deny` | a list of rules | calls that are refused, in every mode |
| `permissions.allowBypass` | `true` | offers the bypass-permissions mode. Read from your own `~/.locus/settings.json` only |
| `permissions.disableBypass` | `true` | the bypass-permissions mode cannot be chosen. Any file may say so |
| `sandbox` | `true`, `false` or an object | the [sandbox for shell commands](sandbox.md). `true` turns it on as it comes. An object sets options, and turns it on only with `"enabled": true` among them: `enabled`, `network`, `local`, `allowWrite`, `denyRead`, `allowRead`, `excluded`, `allowUnsandboxed`, `autoAllow` |
| `autoMode` | `false` or an object | the [check on automatic mode](auto-mode.md): `model`, `rules`, `holdAt`, `timeout` |

[Rules](permission-rules.md) shows the rule grammar.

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
| `webSearch` | `model`: `"provider:model"` (chosen by the session's provider; on OCI Generative AI, the one named here) | [web search](tools.md#web-search) |
| `browser` | `connect`: the address of a browser that is running (none). `headless`: `true` or `false` (`true`). `allowedDomains`: a list of hosts (none) | the [browser tools](tools.md#browser) |
| `docs` | `online`: `true` or `false` (`true`). `url`: the address of the site (`https://locusagents.ai/`) | the lookup of the [Locus documentation](tools.md#knowledge-of-locus) |
| `advisor` | `model`: `"provider:model"` (none: the tool is offered only when one is named) | the [second opinion](tools.md#a-second-opinion) from another model |
| `lsp` | an object by language (`python`, `typescript`, `go`, `rust`, `c`), each `{"command": [...]}` or `false` (the usual server found on the `PATH`, outside the project) | the [language servers](tools.md#code-intelligence) |
| `media` | `image`, `speech`, `video`: who makes each kind | [pictures, speech and video made for you](tools.md#pictures-speech-and-video-made-for-you) |
| `programs` | `timeout`: seconds, at most 3600 (`600`). `workflowTimeout`: seconds, at most 3600 (`3600`). `unconfined`: `true` or `false` (`false`) | [programs that call tools](tools.md#programs-that-call-tools) and saved workflows |
| `wake` | `background`: `true` or `false` (`true`) | turns nobody typed: [loops, schedules](schedules.md) and going on when background work ends |
| `goal` | `model`: `"provider:model"` (the session's model). `checks`: 1 to 50 (`10`) | [`/goal`](goals.md) |
| `answerCheck` | `mode`: `"notice"` or `"revise"` (`"notice"`). `model`: `"provider:model"`. `timeout`: seconds, 2 to 60 (`12`) | the [check of an answer](answer-check.md) against what the tools returned |
| `audit` | `signingKey`: an Ed25519 private key file (none). `keyId`: the name verifiers know the key by (made from the key). Unsigned when no key is named | a [signed audit log](audit.md#sign-the-log) |
| `telemetry` | `false`, or `otlpEndpoint`: an `http://` or `https://` address (none), `ociApm`: `true` or `false` (`false`), `serviceName` (`locus-code`), `content`: `true` or `false` (`false`). Off when no collector is named | [traces of your sessions](telemetry.md) at a collector you name |
| `observationPack` | `true`, or `enabled`: `true` with `thresholdBytes`: 2,048 to 1,048,576 (`10240`) and `fullSends`: 0 to 20 (`2`). Off when left out | [old tool results sent as placeholders](context.md#old-results-as-placeholders) the agent reads back |
| `fallback` | `false`, or `models`: a list of `"provider:model"`, asked in order (none). `after`: seconds a model may take to start answering, 5 to 600 (no limit) | the [models asked when yours does not answer](models.md#when-the-model-does-not-answer) |
| `promptSuggestions` | `false`, or `model`: `"provider:model"` (none: a small model of your provider, or what `/suggest` chose). `timeout`: seconds, 2 to 30 (`8`). `maxTokens`: 5,000 to 2,000,000 (`100000`) | the [suggested next message](suggestions.md); a file that sets it holds over `/suggest` |

## Keys only the administrator's file can set

| Key | Value | Effect |
|---|---|---|
| `allowedModels` | a list of `"provider:model"` patterns with `*`, or a provider's name for all of its models | the only models a session may use |
| `permissions.managedRulesOnly` | `true` | only the administrator's `allow` rules count, and a "don't ask again" answer is not offered |
| `permissions.disableModes` | a list of `"accept-edits"`, `"plan"`, `"auto"`, `"bypass"` | modes nobody can choose |

One of these in any other file is reported and not used. See
[For administrators](administrators.md).

## Environment variables

Every variable Locus Code reads has a page of its own:
[Environment variables](env.md).
