---
description: "Hooks in Locus Code: programs the engine runs at fixed points of a session. A first hook, where hooks are set, worked examples, and why one does not run."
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

[Hooks reference](hooks-reference.md) lists every event, the JSON a hook
receives and how it answers.

## What a hook can do

| To | Use the event |
|---|---|
| refuse a tool call, change its arguments or put it to you | `PreToolUse` |
| react to a tool call that ran: format, lint, add a note for the agent | `PostToolUse` |
| keep the agent working until a check passes | `Stop` |
| keep a subagent working until a check passes | `SubagentStop` |
| be told when the session waits for you: a sound, a message on your phone | `Notification` |
| hold back a message, or add context to it | `UserPromptSubmit` |
| give a session context when it opens | `SessionStart` |
| save the conversation, or say what a summary must keep, before it is compacted | `PreCompact` |
| run something when the session closes | `SessionEnd` |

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

REFUSE = 2  # the exit code that refuses the call
GENERATED = ".lock"
MARKERS = ("*** Add File: ", "*** Update File: ", "*** Delete File: ", "*** Move to: ")

event = json.load(sys.stdin)
given = event.get("tool_input") or {}
paths = [str(given.get("path", ""))]
# apply_patch names its files inside the patch text, one on each marker line.
for line in str(given.get("input", "")).splitlines():
    for marker in MARKERS:
        if line.startswith(marker):
            paths.append(line[len(marker) :].strip())
if any(path.endswith(GENERATED) for path in paths):
    print("lock files are generated, do not edit them", file=sys.stderr)
    sys.exit(REFUSE)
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

SEND_BACK = 2  # the exit code that sends the turn back to the agent
SHOWN = 2000  # how much of the end of the test output the agent is given

event = json.load(sys.stdin)
if event.get("stop_hook_active"):
    sys.exit()  # it was sent back once already: let the turn end
done = subprocess.run(
    ["python3", "-m", "pytest", "-q"], capture_output=True, text=True, check=False
)
if done.returncode != 0:
    print("the tests fail:\n" + (done.stdout + done.stderr)[-SHOWN:], file=sys.stderr)
    sys.exit(SEND_BACK)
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

### Be told when the session waits for you

```json
{
  "hooks": {
    "Notification": [
      {"hooks": [{"type": "command", "command": "python3 ~/.locus/hooks/tell.py"}]}
    ]
  }
}
```

```python
import json
import subprocess
import sys

event = json.load(sys.stdin)
# On macOS: a notification with what the session asks.
script = "display notification (item 1 of argv) with title \"Locus Code\""
subprocess.run(["osascript", "-e", f"on run argv\n{script}\nend run", event["message"]], check=False)
```

The hook runs when a call needs your approval and when the agent asks you a
question. The question does not wait for it.

## When a hook does not run

| What you see | What to check |
|---|---|
| Nothing happens | the session was started after the file was saved; the folder is trusted (`/trust`); the matcher names the tool the agent used. An event name that is not one of the table above is reported when the session starts |
| It runs for the wrong tools | the matcher has to match the whole tool name: `edit` does not match `multi_edit` |
| It does not run for some file changes | the matcher names all five tools that change a file, `apply_patch` among them |
| A `Notification` hook does not run | nobody was asked: the call ran without a question, as in automatic mode, or the run has no interface (`-p`) |
| The hook's block is ignored | the event is one where a block changes nothing: `SessionStart`, `PreCompact`, `Notification`, `SessionEnd` |
| A problem with the settings is reported | `hooks` is an object of events, each a list of entries with `hooks` in them |

Run a hook by hand to see what it does: pipe a sample event into it and look
at the exit code.

```bash
echo '{"hook_event_name": "PreToolUse", "tool_name": "write", "tool_input": {"path": "deps.lock"}}' \
  | python3 .locus/hooks/guard.py; echo "exit $?"
```
