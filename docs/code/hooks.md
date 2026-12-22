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
        "matcher": "write|edit|multi_edit|apply_patch|notebook_edit",
        "hooks": [{"type": "command", "command": "ruff format --quiet ."}]
      }
    ]
  }
}
```

Settings are read when a session starts. Save the file, then start a new
session; `locus --continue` keeps the conversation.

- In a folder you have not trusted yet, the new session says that the
  folder's settings are partly held back. Review the file, then run `/trust`
  to put the hooks in force.
- Hooks in your own `~/.locus/settings.json` need no trust.
- A hook that passes shows nothing. To see this one work, ask for an edit
  that leaves a file badly formatted, and read the file afterwards. A hook
  that fails is reported as `Hook failed (PostToolUse)`.

## Where hooks are set

| File | Applies to |
|---|---|
| `~/.locus/settings.json` | you, in every project |
| `.locus/settings.json` | the project, shared with the team |
| `.locus/settings.local.json` | you, in this project |
| the administrator's settings file | everybody on the machine |

- **The project is the folder `locus` is started in.** Its `.locus/` folder
  is read from that folder only, not from the folders above it. In a
  repository, start `locus` at the top, where `.locus/` is. Instruction files
  are the exception: they are
  [read from the top of the repository down](memory.md#where-they-are-read-from).
- **A project's hooks, in either of its two files, are held back** until the
  folder is trusted with `/trust`.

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

Five tools change a file: `write`, `edit`, `multi_edit`, `notebook_edit` and
`apply_patch`. Which of them a session has depends on the model, so a hook on
file changes names all five.

- The first four carry the file in `tool_input.path`.
- `apply_patch` carries a patch in `tool_input.input`, with one line for each
  file that starts with `*** Add File:`, `*** Update File:`,
  `*** Delete File:` or `*** Move to:`.
- A command run with `bash` can change a file too. A matcher on the file
  tools does not see it.

## Events

| Event | When it runs | What a block does |
|---|---|---|
| `SessionStart` | a session opens or is resumed | nothing; what the hook prints is given to the agent as context for the first turn |
| `UserPromptSubmit` | you send a message, before the model sees it. It also runs for the task the agent hands to a subagent | your message is not sent, and the reason is shown to you |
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
- The tool events run for the calls a subagent makes as well as for the main
  agent's.

## What a hook receives

Every hook gets a JSON object on standard input with these fields:

| Field | Value |
|---|---|
| `session_id` | the id of the session. For the calls a subagent makes, the id of its task, which starts with `task_`. The `UserPromptSubmit` for the task a subagent is handed carries the session's id |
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
| `hookSpecificOutput.additionalContext` | on `SessionStart`, `UserPromptSubmit` and `PostToolUse`: text given to the agent with the event. On the other events it is not used |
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
        "matcher": "write|edit|multi_edit|apply_patch|notebook_edit",
        "hooks": [{"type": "command", "command": "python3 .locus/hooks/guard.py"}]
      }
    ]
  }
}
```

```python
import json
import sys

MARKERS = ("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")

event = json.load(sys.stdin)
given = event.get("tool_input") or {}
paths = [str(given.get("path", ""))]
# apply_patch names its files inside the patch text, one on each marker line.
for line in str(given.get("input", "")).splitlines():
    for marker in MARKERS:
        if line.startswith(marker):
            paths.append(line[len(marker) :].strip())
if any(path.endswith(".lock") for path in paths):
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
    print("the tests fail:\n" + (done.stdout + done.stderr)[-2000:], file=sys.stderr)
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
| Nothing happens | the session was started after the file was saved; the folder is trusted (`/trust`); the matcher names the tool the agent used. An event name that is not one of the table above is reported when the session starts |
| It runs for the wrong tools | the matcher has to match the whole tool name: `edit` does not match `multi_edit` |
| It does not run for some file changes | the matcher names all five tools that change a file, `apply_patch` among them |
| "hooks are not run in this version" at the start | the settings name `SubagentStop` or `Notification` |
| The hook's block is ignored | the event is one where a block changes nothing: `SessionStart`, `PreCompact`, `SessionEnd` |
| A problem with the settings is reported | `hooks` is an object of events, each a list of entries with `hooks` in them |

Run a hook by hand to see what it does: pipe a sample event into it and look
at the exit code.

```bash
echo '{"hook_event_name": "PreToolUse", "tool_name": "write", "tool_input": {"path": "deps.lock"}}' \
  | python3 .locus/hooks/guard.py; echo "exit $?"
```
