---
description: "Locus Code for administrators: the managed settings file that holds for everybody on a machine, the three keys only it can set, and how it combines."
---

# For administrators

This page is for whoever sets up Locus Code for other people: the settings
that hold for everybody on a machine, and where the other pages cover
installing, signing in and keeping a record.

## The administrator's file

A file that only the administrator of a machine can write sets what holds for
everybody who runs Locus Code there. It is read last, in every folder, trusted
or not, and no flag or environment variable moves it.

| System | File |
|---|---|
| macOS | `/Library/Application Support/LocusCode/managed-settings.json` |
| Linux | `/etc/locus-code/managed-settings.json` |
| Windows | `C:\Program Files\LocusCode\managed-settings.json` |

```json
{
  "sandbox": true,
  "allowedModels": ["oci:*", "openai:gpt-5*"],
  "permissions": {
    "deny": ["Bash(curl *)", "Read(.env)"],
    "managedRulesOnly": true,
    "disableModes": ["auto", "bypass"]
  }
}
```

## What only this file can set

It takes the settings of any other file, and three that only it can set:

| Setting | Effect |
|---|---|
| `"allowedModels": [...]` | the only models a session may use: `provider:model` with `*`, or a provider's name for all of its models |
| `"permissions": {"managedRulesOnly": true}` | the only `allow` rules are this file's, and a "don't ask again" answer is not offered |
| `"permissions": {"disableModes": [...]}` | modes nobody can choose: `accept-edits`, `plan`, `auto`, `bypass` |

## How it combines with other files

- A setting it names replaces what every other settings file says: with
  `"sandbox": true` there, a person's `"excluded"` list is not used, and
  `/sandbox off` is refused. This holds for `sandbox`, `autoMode`,
  `answerCheck`, `memory`, `browser`, `webSearch`, `media`, `reasoning` and
  the other single settings.
- With `"sandbox": true` in it, a [workspace somewhere else](remote.md) is
  not offered: the sandbox does not confine a command that runs on another
  machine, and that machine can be this one.
- `"audit"` in it names the key every session's
  [audit log is signed with](audit.md#sign-the-log). A session that cannot
  use the key runs nothing.
- `"telemetry"` in it decides where [traces of sessions](telemetry.md) go
  on the machine: one collector for everybody, or none with
  `"telemetry": false`. A person's own setting is not used beside it.
- `"budget"` in it is the [spending limit](models.md#a-spending-limit) of
  every session on the machine: `/budget`, `--budget` and
  `LOCUS_CODE_BUDGET` do not change it. The limit is per session, not per
  person or per day.
- `model` and `defaultMode` in it say where a session starts, not where it
  stays. `--model`, `LOCUS_CODE_MODEL` and `/model` still choose another
  model, and `--mode` and Shift+Tab another mode. To hold them, use
  `allowedModels` and `disableModes`.
- Its rules, hooks, MCP servers and environment variables are added to
  everybody's. A `deny` or `ask` rule holds whoever wrote it, and its value
  of an environment variable wins.
- The model list covers every model a session calls: the one it talks to,
  the ones under `fallback` that are asked when it does not answer, a
  subagent's, the advisor, the one that searches the web, and the ones that
  make pictures, speech and video.
- `"fallback"` in it is the only list of such models: with
  `"fallback": false` there, no session sends its conversation to a second
  provider when the first fails.
- It also covers the models of the check on automatic mode and of the check
  of an answer. Where the list leaves out the model a check would use, that
  check is off and `/status` says so. Allow the model, or name an allowed
  one: in `autoMode.model` for the check on automatic mode, and in
  `answerCheck.model` for the check of an answer.

## A file with a mistake

- A file that cannot be used stops every session until it is corrected, and
  the message names the file and the error. This covers a file that is not
  valid JSON, a `sandbox`, `permissions` or price entry of the wrong type, a
  rule entry that is not text, and a mode or a model list that cannot be
  read.
- Another setting of the wrong type, such as `"memory": "yes"`, is dropped
  without a message. Check what the file sets with `/status` after every
  change.
- A rule written as text that cannot be read, such as `Bash(git diff`, does
  not stop sessions. It is left out, like a rule in any other file, and
  `/status` reports it.
- The agent's file tools refuse a change to the file or its folder, in every
  mode.

`/status` and `locus doctor` show the file and what it sets. One of the
three settings above in any other file is reported and not used.

## The rest of a rollout

| For | Page |
|---|---|
| one version on every machine | [Update, pin, uninstall](install.md#update-pin-uninstall) |
| the models people may use, and Oracle Cloud sign-in | [Connect a model](connect.md), `allowedModels` above |
| a proxy or a company network | [Troubleshooting](troubleshooting.md#behind-a-proxy-or-a-company-network) |
| commands confined by the system | [Sandbox](sandbox.md); `"sandbox": true` in this file holds it on |
| what a session sends, and where | [What leaves the machine](privacy.md) |
| a record of every permission decision | [Audit log](audit.md) |
