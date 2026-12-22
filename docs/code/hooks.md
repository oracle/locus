---
description: "Hooks in Locus Code: programs the engine runs at lifecycle events, such as before a tool call or when the agent stops. Events, input, exit codes, JSON output."
---

# Hooks

A hook is a program the engine runs at a point in a session: before a tool
call, after one, when you send a message, when the agent is about to stop.
The event arrives as JSON on the program's standard input, and the program
answers with its exit code and, when it wants to say more, JSON on its
standard output.

Use a hook for what must happen every time, whatever the model decides:
format after every edit, refuse a change to a generated file, keep the agent
working until the tests pass.

## A first hook

This one formats the project after every file the agent writes or edits.
Put it in `.locus/settings.json`:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "edit|multi_edit|write",
        "hooks": [{"type": "command", "command": "ruff format --quiet ."}]
      }
    ]
  }
}
```

A project's hooks are held back until the folder is trusted: `/trust` puts
them in force. Hooks in your own `~/.locus/settings.json` always run.

## Where hooks are set

| File | Applies to |
|---|---|
| `~/.locus/settings.json` | you, in every project |
| `.locus/settings.json` | the project, shared with the team |
| `.locus/settings.local.json` | you, in this project |
| the administrator's settings file | everybody on the machine |

Hooks from every file add up. Under an event, each entry has a `matcher`
and a list of `hooks`:

| Key | Meaning |
|---|---|
| `matcher` | which tool the entry is for, on the tool events: a tool name, several joined with a bar, or a regular expression that has to match the whole name. Letter case is ignored. Empty or `*` matches every tool |
| `type` | `command` runs a program; `http` sends the event to an address |
| `command` | the command line, run in the project folder |
| `url`, `headers` | the address an `http` hook posts the event to, and the headers it sends |
| `timeout` | seconds before the hook is given up on; 60 when left out |

Tool names are the engine's own: `bash`, `read`, `edit`, `multi_edit`,
`write`, `apply_patch`, `web_fetch`, and `mcp__<server>__<tool>` for a tool
of an MCP server. The [tools reference](tools-reference.md) lists them all.

## Events

| Event | When it runs | What a block does |
|---|---|---|
| `SessionStart` | a session opens or is resumed | nothing; what the hook prints is given to the agent as context for the first turn |
| `UserPromptSubmit` | you send a message, before the model sees it | the message is not sent, and the reason is shown to you |
| `PreToolUse` | before a tool call | the call does not run, and the agent is told why |
| `PostToolUse` | after a tool call | the reason is added to the result the agent reads |
| `Stop` | the agent is about to end its turn | the agent is sent back to work with the reason |
| `PreCompact` | before `/compact` summarizes the conversation | nothing |
| `SessionEnd` | the session closes | nothing |

- A `Stop` hook can send the agent back three times in one turn. After that
  the turn ends.
- `PreCompact` runs for `/compact`. The compaction the agent does by itself
  in the middle of a turn has no hook.
- `SubagentStop` and `Notification` can be named in the settings and are not
  run in this version. The session says so when it starts.

## What a hook receives

Every hook gets a JSON object on standard input with these fields:

| Field | Value |
|---|---|
| `session_id` | the id of the session |
| `cwd` | the project folder |
| `hook_event_name` | the event |
| `permission_mode` | the mode the session is in: `default`, `accept-edits`, `plan`, `auto` or `bypass` |

Each event adds its own:

| Event | Fields |
|---|---|
| `SessionStart` | `source`: `startup` or `resume` |
| `UserPromptSubmit` | `prompt`: the message |
| `PreToolUse` | `tool_name`, `tool_input` (the arguments), `tool_use_id` |
| `PostToolUse` | the same three, and `tool_response`: what the tool returned |
| `Stop` | `last_assistant_message`, and `stop_hook_active`: `true` when a Stop hook already sent the agent back in this turn |
| `PreCompact` | `trigger`: `manual`, and `custom_instructions`: what was typed after `/compact` |
| `SessionEnd` | `reason`: `exit` |

A command hook also has two environment variables: `LOCUS_PROJECT_DIR`, the
project folder, and `LOCUS_HOOK_EVENT`, the event. The variables under `env`
in the settings are set too.

## How a hook answers

| Exit code | Meaning |
|---|---|
| 0 | success. Standard output that is a JSON object is read as the answer |
| 2 | a block. Standard error is the reason |
| anything else, a timeout or a crash | an error of the hook. It is reported and changes nothing |

On `SessionStart` and `UserPromptSubmit`, plain text on standard output is
context for the agent.

You are told when a hook did not simply pass:

| What you see | When |
|---|---|
| `A hook blocked this (PreToolUse)`, with the reason | a hook refused a call or blocked an event |
| `Hook failed (PostToolUse)`, with the exit code and what the hook printed to standard error | a hook ended with an error |

For more than yes or no, print a JSON object and exit 0:

| Key | Effect |
|---|---|
| `decision`: `"block"`, with `reason` | the same as exit 2 |
| `hookSpecificOutput.additionalContext` | text given to the agent with the event |
| `hookSpecificOutput.permissionDecision` | on `PreToolUse`: `"deny"` refuses the call, `"ask"` puts it to you, `"allow"` lets it through |
| `hookSpecificOutput.permissionDecisionReason` | the reason shown with that decision |
| `hookSpecificOutput.updatedInput` | on `PreToolUse`: the arguments the call runs with instead |

An `http` hook receives the same JSON as the body of a POST request, and its
response body is read like standard output. A status outside 200 to 299 is an
error of the hook.

### Hooks and permissions

A hook's `"allow"` does not override your rules. A `deny` or `ask` rule
still holds, and so does the list of commands that never run. A hook's
`"deny"` holds in every mode, bypass included.

## Examples

### Refuse a change to a generated file

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "write|edit|multi_edit",
        "hooks": [{"type": "command", "command": "python3 .locus/hooks/guard.py"}]
      }
    ]
  }
}
```

```python
import json
import sys

event = json.load(sys.stdin)
path = (event.get("tool_input") or {}).get("path", "")
if path.endswith(".lock"):
    print("lock files are generated, do not edit them", file=sys.stderr)
    sys.exit(2)
```

The call does not run. The agent reads "Refused by a PreToolUse hook: lock
files are generated, do not edit them" and goes on from there.

### Keep working until the tests pass

```json
{
  "hooks": {
    "Stop": [
      {"hooks": [{"type": "command", "command": "python3 .locus/hooks/tests_pass.py"}]}
    ]
  }
}
```

```python
import json
import subprocess
import sys

event = json.load(sys.stdin)
if event.get("stop_hook_active"):
    sys.exit(0)  # it was sent back once already: let the turn end
done = subprocess.run(["python3", "-m", "pytest", "-q"], capture_output=True, text=True)
if done.returncode != 0:
    print("the tests fail:\n" + done.stdout[-2000:], file=sys.stderr)
    sys.exit(2)
```

### Give every session a piece of context

```json
{
  "hooks": {
    "SessionStart": [
      {"hooks": [{"type": "command", "command": "git log --oneline -5"}]}
    ]
  }
}
```

What the command prints reaches the agent with the first message of the
session.

## When a hook does not run

| What you see | What to check |
|---|---|
| Nothing happens | the folder is trusted (`/trust`), and the event name is spelled as in the table above |
| It runs for the wrong tools | the matcher has to match the whole tool name: `edit` does not match `multi_edit` |
| "hooks are not run in this version" at the start | the settings name `SubagentStop` or `Notification` |
| The hook's block is ignored | the event is one where a block changes nothing: `SessionStart`, `PreCompact`, `SessionEnd` |
| A problem with the settings is reported | `hooks` is an object of events, each a list of entries with `hooks` in them |

Run a hook by hand to see what it does: pipe a sample event into it and look
at the exit code.

```bash
echo '{"hook_event_name": "PreToolUse", "tool_name": "write", "tool_input": {"path": "deps.lock"}}' \
  | python3 .locus/hooks/guard.py; echo "exit $?"
```
