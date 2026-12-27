---
description: "Hooks reference for Locus Code: every event, the JSON a hook receives on standard input, and how its exit code and output answer."
---

# Hooks reference

## Events

| Event | When it runs | What a block does |
|---|---|---|
| `SessionStart` | a session opens or is resumed | nothing; what the hook prints is given to the agent as context for the first turn |
| `UserPromptSubmit` | you send a message, before the model sees it. It also runs for the task the agent hands to a subagent | your message is not sent, and the reason is shown to you |
| `PreToolUse` | before a tool call | the call does not run, and the agent is told why |
| `PostToolUse` | after a tool call | the reason is added to the result the agent reads |
| `Stop` | the agent is about to end its turn | the agent is sent back to work with the reason |
| `SubagentStop` | a subagent is about to hand in its answer | the subagent is sent back to work with the reason |
| `PreCompact` | before the conversation is summarized: by `/compact`, or by the agent itself when the conversation nears the model's context window | nothing; the context the hook answers with is added to what the summary is told to keep |
| `Notification` | the session waits for you: a call needs your approval, or the agent asked you a question | nothing |
| `SessionEnd` | the session closes | nothing |

- A `Stop` hook can send the agent back three times in one turn. After that
  the turn ends. A `SubagentStop` hook can send a subagent back three times
  in one task.
- `Stop` runs for the agent you talk to and `SubagentStop` for the subagents
  it starts, those working in the background included. Neither runs for the
  other's answers.
- `PreCompact` steers the summary with `additionalContext` in its answer, as
  in `{"hookSpecificOutput": {"additionalContext": "keep every failing test
  name"}}`. Plain text it prints is not used.
- Nothing waits for a `Notification` hook: the question is on the screen
  while the hook runs. It does not run where nobody is asked, as for a call
  that automatic mode lets through or a run with `-p`.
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
| `SubagentStop` | the same two, and `agent_type`: the kind of subagent, such as `explore`. `session_id` is the session's |
| `PreCompact` | `trigger`: `manual` for `/compact`, `auto` when the agent compacts by itself; and `custom_instructions`: what was typed after `/compact` |
| `Notification` | `notification_type`: `permission_prompt` or `question`; and `message`: one line on what you are asked |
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

A command line that holds a character a terminal does not show as written
is refused whatever a hook says. A hook's `"allow"` does not answer the
question before text is typed into a command that runs outside the sandbox
either: that one is yours.
