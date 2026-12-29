---
description: "The Agent Client Protocol as Locus Code speaks it: what the TypeScript client and the Python engine say to each other, for an editor or another client."
---

# The protocol between the client and the engine

Locus Code is two processes. The **engine** is Python: the agent loop, the
tools, the workspace, permissions, sessions. The **client** is TypeScript: the
terminal interface. They speak the [Agent Client Protocol](https://agentclientprotocol.com)
(ACP), protocol version 1: JSON-RPC 2.0, one message per line, over the
engine's standard input and output. Standard error is the engine's log.

The client starts the engine as a child process and is the ACP *client*; the
engine is the ACP *agent*. Any other ACP client (an editor) can start the same
engine with `locus acp`.

This page is the contract: which ACP messages are used, what goes in them, and
the extensions under the `locus` key. Everything not listed here is unused and
must be ignored when received.

## Over a socket

`locus acp --port <port>` speaks this protocol over a WebSocket of the
machine instead: `ws://127.0.0.1:<port>/acp`, one JSON-RPC message in each
text frame, no newline framing. A frame that is not a JSON object is
answered with a parse error (`-32700`) and the connection holds. A
connection has to carry `Authorization: Bearer <token>` and no `Origin`;
any other is refused with HTTP 403 before it is accepted. The token and the
address are in `~/.locus/serve/<port>.json`:
`{"url": "ws://127.0.0.1:8765/acp", "token": "...", "pid": 4242}`.
[An engine that is already running](editors.md#an-engine-that-is-already-running)
says who may connect.

Three things hold on a socket only:

- **A session is open in one connection.** `session/load` and
  `session/resume` of a session another connection has open are answered
  with `-32602`.
- **A turn outlives its connection for a while.** When the connection that
  sent `session/prompt` closes, the turn goes on, and its answer has nobody
  to go to. `session/request_permission` and `_locus/ask_user` are not sent
  until a client takes the session up. `session/load` then replays the
  conversation, sends a `tool_call` for each call still running and the
  message being written, and answers with `turnRunning: true` in the status.
  The requests that waited are sent after that.
- **`_locus/turn_ended`.** A notification to the client that took up a
  running turn, when the turn ends:
  `{"sessionId": "...", "stopReason": "end_turn"}`, with `error` when the
  turn failed. It stands for the answer to `session/prompt` that the first
  client would have had.

## Rules

- **Tools run in the engine.** The client advertises no `fs` and no `terminal`
  capability and is never asked to read a file or run a command.
- **Unknown is ignored.** An unknown `sessionUpdate` kind, an unknown `_meta`
  key or an unknown extension notification is skipped without an error. An
  unknown extension *request* is answered with JSON-RPC `-32601`.
- **Extensions are namespaced.** Extra data rides in `_meta.locus` of a
  standard object. Extra methods are named `_locus/<name>`.
- **Choices are data.** The engine sends the options of a permission request
  with their ids and labels. The client shows them and returns the chosen id;
  it does not assume a fixed set.
- **Text is Markdown** in agent messages and plain text everywhere else.

## Handshake

`initialize` from the client:

```json
{"protocolVersion": 1,
 "clientCapabilities": {"fs": {"readTextFile": false, "writeTextFile": false}, "terminal": false,
                        "_meta": {"locus": {"askUser": true, "secretInput": true, "wake": true}}},
 "clientInfo": {"name": "locus-code-cli", "title": "Locus Code", "version": "1.5.2"}}
```

The engine answers with `protocolVersion: 1`, `agentInfo`
(`name: "locus-code"`), and `agentCapabilities`:

- `loadSession: true`
- `promptCapabilities: {image: true, embeddedContext: true}`
- `sessionCapabilities: {list: {}, resume: {}, close: {}}`
- `_meta.locus: {"engine": "<version>", "sdk": "<locus-sdk version>"}`

## Sessions

| Method | Params | Result |
|---|---|---|
| `session/new` | `cwd`, `mcpServers: []` | `sessionId`, `modes`, `configOptions`, `_meta.locus` (the status object, below) |
| `session/load` | `sessionId`, `cwd`, `mcpServers: []` | `modes`, `configOptions`, `_meta.locus`; the engine first replays the conversation as `session/update` notifications |
| `session/resume` | `sessionId`, `cwd` | as `session/load`, with no replay |
| `session/list` | `cwd` (optional), `cursor` (optional) | `sessions: [{sessionId, cwd, title, updatedAt, _meta.locus: {model, turns}}]`, newest first, only sessions with at least one turn, at most 200 at a time. `nextCursor` is set when there are more, and is sent back as `cursor` |
| `session/close` | `sessionId` | `{}`, or `_meta.locus.farewell`: lines for the terminal once the interface is gone (a worktree that is kept, and how to go back to it) |
| `session/set_mode` | `sessionId`, `modeId` | `{}`; a `current_mode_update` follows |
| `session/set_config_option` | `sessionId`, `configId`, `value` | `configOptions`; a `config_option_update` follows |
| `session/cancel` (notification) | `sessionId` | stops the running turn; the pending `session/prompt` answers `stopReason: "cancelled"` |

`session/new`, `session/load` and `session/resume` accept
`_meta.locus: {"model": "...", "mode": "..."}` in the request. For a new
session these replace the configured defaults. A saved session keeps its own
model and mode unless the request names others.

### Errors

| Code | When | Where the text is |
|---|---|---|
| `-32602` | a request names a session the engine does not hold, a model it cannot use, a mode that is not offered, an option or a value that is not known, or a `cwd` that is not a folder | `error.data.message`; `error.message` is only `Invalid params` |
| `-32002` | `session/load` or `session/resume` names a session that is not saved | `error.data.uri`, as `session:<id>`; only `session` when the id is not in the form of an id |
| `-32600` | `session/prompt` for a session whose turn is still running | `error.data.message` |
| `-32601` | an extension request that is not known | `error.data.method` |

For a model the engine cannot use, the message says what is missing.

### Choices

`configOptions` holds up to three choices, each a select:

| `id` | `category` | Values |
|---|---|---|
| `model` | `model` | the models the machine can use |
| `effort` | `thought_level` | the levels the current model takes, and `default` |
| `suggestions` | `_suggestions` | `off`, the models `model` offers, then the small models of the session's provider |

Each entry of `options` is `{value, name, description}`. For `model`, `value`
is a model string such as `oci:openai.gpt-oss-120b`.

`effort` is absent on a model without the setting, and is sent again with
every change of model. Its current value is the level in force, or `default`
where no level is sent. Setting it to `default` forgets the choice. After a
change the engine says what now holds in a `notice`. A value that is not a
level, and a change where the administrator set the level, are answered with
`-32602`.

`suggestions` is the model that guesses the person's next message
(`_locus/suggestion`), or `off`. Until the person chooses, it is a small
model of the session's provider, or `off` where that provider has none. The
choice is kept for later sessions, `off` included. Its `description` says
what a guess costs; a client shows it with the list. A model that cannot be used, and a change
where a settings file sets `promptSuggestions`, are answered with `-32602`.

Around the response to `session/new`, `session/load` or `session/resume` the
engine sends `available_commands_update` and one notice for each settings
problem. They can arrive before the response. For `session/new` they then
carry a `sessionId` the client has not been given yet: keep them, and do not
drop an update because its session is not known.

**Modes** (`modes.availableModes`, ids are stable):

| id | name | Meaning |
|---|---|---|
| `default` | Ask before changes | reads run; edits and commands ask |
| `accept-edits` | Accept edits | reads and file edits run; commands ask |
| `plan` | Plan | reads and read-only commands run; file changes and other commands are refused; fetches and MCP tools ask |
| `auto` | Auto | everything runs except what a deny rule, an ask rule, the never-run list or the check on automatic mode holds |
| `bypass` | Bypass permissions | nothing asks first; the never-run list, deny and ask rules and hooks still apply |

`bypass` is in `availableModes` only when the person turned it on: with the
launch flag, or in their own settings file. `session/set_mode` to it puts an
acceptance question to the person the first time, and is refused when the
mode is not offered.

A `deny` rule refuses in every mode. An `ask` rule asks, and an `allow` rule
runs the call without a question. `plan` mode is the exception to both: a
file change or a command that is not read-only is refused there whatever the
rules say.

Some calls are put to the person whatever the mode says: a change to a file
that decides what is run later asks in `accept-edits` and `auto`, and a
command line too long to read asks in `bypass` as well.
[Permissions](permissions.md#modes) lists them.

## A turn

`session/prompt` carries `prompt`: content blocks in the order typed.

- `{"type": "text", "text": "..."}`
- `{"type": "resource_link", "uri": "file:///abs/path", "name": "rel/path"}`
  for an `@` file mention; the engine reads the file.
- `{"type": "resource", "resource": {"uri": "...", "text": "..."}}` for text
  the client already holds.

- `{"type": "image", "mimeType": "image/png", "data": "<base64>"}` for a
  picture. The text names it `[Image #n]`, with `n` its place among the image
  blocks; the engine adds a label the text lacks.

A picture is PNG, JPEG, GIF or WebP, at most 5 MB, and a message carries at
most ten. The engine goes by the bytes, not by `mimeType`.

- A picture it cannot send is left out and reported in a warning notice, and
  the rest of the message runs.
- When the status object's `vision` is `false` the model cannot see
  pictures: none is sent, and a notice says so.
- A replayed session sends the labels in the user text and no picture data.
- A `resource_link` to a picture file is attached as a picture.

A prompt whose text starts with `/<command>` runs the engine command of that
name (see `available_commands_update`). `/compact [instructions]`,
`/rename <title>`, `/fork [title]`, `/memory` and `/trust` are engine commands as well.
`/fork` saves the conversation so far under a new session id, named in the
notice it sends; the session it was run in continues.

The result is `{"stopReason": ..., "usage": {inputTokens, outputTokens,
totalTokens, cachedReadTokens}}`.

| `stopReason` | When |
|---|---|
| `end_turn` | the agent finished, or the turn failed |
| `cancelled` | `session/cancel`, or the person declined a request without feedback |
| `max_turn_requests` | the turn reached its limit of model calls, or the session its spending limit |

| `max_tokens` | the context window is exhausted |

When the turn failed, `_meta.locus.error` holds the message and a notice with
severity `error` is sent before the response.

While the turn runs the engine sends `session/update` notifications:

| `sessionUpdate` | Fields | Notes |
|---|---|---|
| `agent_message_chunk` | `content: {type: "text", text}`, `messageId` | text deltas; chunks with one `messageId` are one message |
| `agent_thought_chunk` | same | model reasoning, shown dimmed |
| `user_message_chunk` | same | only during `session/load` replay |
| `tool_call` | `toolCallId`, `title`, `kind`, `status`, `rawInput`, `locations`, `content` | a call was requested; `status` is `pending` |
| `tool_call_update` | `toolCallId`, any of `status`, `title`, `content`, `locations` | `in_progress` when the call is admitted, then `completed` or `failed`; `content` replaces what was there |
| `plan` | `entries: [{content, status, priority}]` | the agent's task list; replaces the previous one; empty clears it |
| `usage_update` | `used`, `size`, `cost: {amount, currency}` | context tokens in use, window size (`0` when unknown), session cost (absent when the model has no price) |
| `current_mode_update` | `currentModeId` | |
| `config_option_update` | `configOptions` | |
| `available_commands_update` | `availableCommands: [{name, description, input: {hint}}]` | engine commands for the `/` menu |
| `session_info_update` | `title`, `updatedAt` | |

`kind` is one of `read`, `edit`, `delete`, `move`, `search`, `execute`,
`think`, `fetch`, `switch_mode`, `other`.

A call that is refused, by a rule, by the mode or by the person, ends at
`failed` with the reason as its summary. A command stopped by
`session/cancel` ends at `failed` with the summary `Interrupted`.

Tool call `content` entries:

- `{"type": "content", "content": {"type": "text", "text": "..."}}`: output,
  already capped by the engine.
- `{"type": "diff", "path": "/abs/path", "oldText": "..." | null, "newText": "..."}`:
  a file change. `oldText: null` is a new file.

`_meta.locus` on `tool_call` and `tool_call_update`:

| Key | Type | Meaning |
|---|---|---|
| `tool` | string | the tool's name (`bash`, `edit`, `read`, `task`, `mcp__<server>__<tool>`, ...) |
| `summary` | string | one line for the result row, e.g. `120 lines`, `exit 1 · 2.3s`, `+4 −1` |
| `parentToolCallId` | string | set on calls made inside another call: the `task` call of the subagent that made them, or the `run_code` call of the program that made them |
| `agent` | string | the subagent's name, with `parentToolCallId`; absent on a program's calls |
| `durationMs` | number | on the final update |
| `isError` | boolean | the tool reported a failure the model can read |
| `live` | boolean | `true` on an update of a command that is still running: `content` is the end of what it has printed so far |

A command that runs longer than half a second sends `tool_call_update`
notifications while it runs, with `status: "in_progress"` and
`_meta.locus.live`. Each `content` replaces the one before it, and the final
update replaces it with the result. The engine sends them only on a
connection with a person watching, and keeps none of them in the transcript.

`_meta.locus` on `usage_update`: `{"tokens": {"input", "output", "cached", "total"}}`
(session totals).

### Notices

`session/update` with `sessionUpdate: "notice"` and `severity`
(`info`, `warning`, `error`), `title`, `description` reports something outside
the conversation: a retry, a compaction, a hook's message, a settings problem,
a failed turn. Show it in the transcript as a status line.

## Permission

When a call needs a decision the engine sends the request
`session/request_permission`:

```json
{"sessionId": "...",
 "toolCall": {"toolCallId": "...", "title": "Bash(npm test)", "kind": "execute", "status": "pending",
              "rawInput": {"command": "npm test"}, "locations": [],
              "content": [{"type": "content", "content": {"type": "text", "text": "npm test"}}],
              "_meta": {"locus": {"tool": "bash", "reason": "runs a command", "rule": "Bash(npm test:*)"}}},
 "options": [
   {"optionId": "allow_once", "kind": "allow_once", "name": "Yes"},
   {"optionId": "allow_always", "kind": "allow_always", "name": "Yes, and don't ask again for npm test commands in this session"},
   {"optionId": "reject_once", "kind": "reject_once", "name": "No, and tell the agent what to do instead"}]}
```

- `_meta.locus.reason` says why the call is asked for.
- `_meta.locus.rule` is the `allow` rule that `allow_always` adds for the
  session. It is absent where that option adds no rule.
- For a file change, `allow_always` accepts edits for the rest of the
  session, and `content` holds the `diff` entries of what would be written.
- For a saved workflow, the text in `content` is the file that would run,
  under its path and its arguments.
- `title`, `rawInput` and the text in `content` are sent for a person to
  read. A character a terminal would not draw as written, such as a carriage
  return or an escape character, is sent as a visible mark, so a client
  shows all of what would run. The same holds for `title` and `rawInput` of
  a `tool_call`. The call runs with its arguments as they are.

The client answers `{"outcome": {"outcome": "selected", "optionId": "..."}}`,
or `{"outcome": {"outcome": "cancelled"}}`.

- With a rejection the client may add `_meta.locus.feedback`: text the model
  is given as the reason. The turn continues.
- A rejection without feedback, or `cancelled`, ends the turn with
  `stopReason: "cancelled"`.
- `allow_always` is absent when a rule in the settings says `ask`, and on a
  call that is asked for every time.
- The engine asks one question at a time.
- `session/cancel` while a request is pending withdraws it: the client
  answers `cancelled` and closes the prompt.

**Plan approval** uses the same request. When the agent leaves plan mode the
tool is `exit_plan_mode`, `kind` is `switch_mode`, the content is the plan as
Markdown, and the options are:

| `optionId` | `kind` | Effect |
|---|---|---|
| `plan_accept_edits` | `allow_always` | approve; continue in `accept-edits` |
| `plan_default` | `allow_once` | approve; continue in `default` |
| `plan_keep` | `reject_once` | stay in plan mode; `feedback` says what to change |

## Extension methods

Requests the **client** sends (all take `sessionId`):

| Method | Params | Result |
|---|---|---|
| `_locus/status` | | the status object |
| `_locus/files` | `query`, `limit` | `{"files": ["rel/path", ...]}` for `@` completion, best match first |
| `_locus/shell` | `command` | `{"exitCode", "output", "timedOut"}`; the `!` prefix: runs in the workspace on the person's behalf and is added to the conversation |
| `_locus/compact` | `instructions?` | `{"before", "after", "compacted"}`: token counts, and whether a summary replaced the conversation. When it is too short to gain from one, `compacted` is `false`, the counts are equal and `reason` says why |
| `_locus/audit` | | `{"records": [...], "verified": true, "path": "/abs/audit.jsonl"}`: the session's permission decisions as an array of records, and whether the chain is intact. `damaged` is added when there are logs that were set aside: their names. `signedBy` and `signed` are added where the log is signed: the key's id, and how many records carry its signature |

The status object:

```json
{"model": "oci:openai.gpt-oss-120b", "mode": "default", "cwd": "/abs", "branch": "main",
 "worktree": null, "goal": null,
 "workspace": "your machine, in the project directory", "sandbox": null,
 "turnRunning": false, "contextUsed": 1234, "contextSize": 1047576,
 "vision": true,
 "costUsd": 0.0123, "budget": "$5.00 ($4.99 left), set by this session",
 "fallback": "anthropic:claude-sonnet-5-5 · answered 2 calls",
 "observationPack": "on · 5 outputs archived, 586 KB not sent again, 0 read back",
 "telemetry": "traces to http://localhost:4318 · names, timings and token counts only",
 "tokens": {"input": 0, "output": 0, "cached": 0, "total": 0},
 "tools": ["read", "..."], "instructions": ["AGENTS.md"], "skills": ["..."],
 "title": "...", "sessionId": "...", "engine": "1.5.2", "problems": [],
 "administrator": null, "effort": "medium",
 "autoCheck": "on, oci:meta.llama-3.3-70b-instruct · 12 looked at, 1 held, 0.14 s each",
 "answerCheck": "on, oci:meta.llama-3.3-70b-instruct · 9 checked, 1 flagged, 1.4 s each · says so under the answer",
 "promptSuggestions": "on, oci:meta.llama-3.3-70b-instruct · 7 guessed, 6 shown, 3 used · 2,540 of 100,000 tokens",
 "examples": ["review my changes to src/auth/login.py", "explain how src/session.py works"],
 "signedIn": [{"name": "openai", "label": "OpenAI", "source": "stored",
               "detail": "key ending 1a2b"}]}
```

`worktree` is `null` in a main checkout and outside git; in a git worktree it
is a line for a person, `"<name>, a worktree of <repository>"`. `goal` is
`null` without a goal; with one it is the goal and where it stands, also a
line for a person.

`sandbox` is `null` when the agent's shell commands run as they are; with
the sandbox on it is a line for a person, such as
`"on (the macOS sandbox), no network"`.

`costUsd` is `null` when no price is known for the model, and `0` when it
has one and nothing was spent yet. `problems` lists what the engine could
not load from the settings.

`turnRunning` says whether a turn is at work. A client that has just taken
the session up shows it so; see [Over a socket](#over-a-socket).

`budget` is an empty string without a spending limit; with one it is a line
for a person: the limit, what is left of it and who set it.

`fallback` is an empty string where no model is asked when the session's
own does not answer; else it is a line for a person: those models in order,
and how many calls they answered.

`telemetry` is an empty string while no traces are sent; else it is a line
for a person: the collector, and whether content is recorded. It holds no
credential.

`observationPack` is an empty string while the observation pack is off;
else it is a line for a person: how many tool results were archived, how
much was not sent again, and how many were read back.

`administrator` is `null` on a machine without an administrator's settings
file; with one it is a line for a person: the file, and what it sets.

`effort` is how hard the model thinks: a level, `default` where none is
sent, and `null` on a model without the setting.

`autoCheck` is a line for a person about the check on automatic mode: off
and why, resting, or on with the model that looks and what it has looked
at. A client shows it while the mode is `auto`.

`answerCheck` is a line for a person about the check of an answer against
what the tools returned. It reads off and why, resting, or on. When on, it
names the model that checks, how many answers it has checked and flagged,
and what a finding leads to. A client shows it in every mode.

`promptSuggestions` is a line for a person about the guess at their next
message (`_locus/suggestion`): off and why, resting, or on with the model
that guesses, how many guesses it made, showed and the person used, whether
fewer are made because they went unused, and the tokens the session has
spent on guesses of the most it may.

`examples` are messages for the empty prompt before the first turn, read from
the project's git when the session opens or moves: uncommitted changes, the
branch, the files changed most often lately. Before the folder is trusted
they come from the name of the branch alone. No model is asked. A client
shows them in place of its own examples; the list is empty outside a git
repository.

`signedIn` lists the model providers the machine can reach. `source` says
how: `stored` (a sign-in made with `/login`), `environment` (a key in the
environment), `settings` or `oci config`. A key is never part of it.

Requests the **engine** sends:

| Method | Params | Result |
|---|---|---|
| `_locus/ask_user` | `sessionId`, `toolCallId`, `questions: [{question, header, multiSelect, options: [{label, description}]}]` | `{"answers": ["<label or text>", ...]}`, one answer for each question in order, or `{"cancelled": true}` |
| `_locus/typed` | `sessionId` | `{"messages": ["<text>", ...]}`: what the person sent while the turn ran, oldest first; empty when nothing waits |

The engine sends `_locus/ask_user` only to a client that declared
`clientCapabilities._meta.locus.askUser`. Without it the agent is not given
the `ask_user` tool.

A question does not always hold the turn. The agent may ask without waiting:
the request stays open while tool calls and text keep arriving, and it may
still be open when `session/prompt` returns. The client keeps the dialog up
and answers when the person does. An answer given while a turn runs reaches
the agent in that turn. One given afterwards is followed by a `_locus/wake`,
when the client declared `wake`. `{"cancelled": true}` sets the question
aside at any time.

A question may carry `"secret": true`: what is typed in answer is a secret,
an API key asked for by `/login`. A client that takes such a question:

- shows how much was typed and nothing of what;
- keeps the answer out of its logs, its history and its transcript;
- returns it in `answers` like any other.

The engine sends one only to a client that declared
`clientCapabilities._meta.locus.secretInput`. To any other, `/login` answers
with a notice that names the terminal command instead.

A question with an empty `options` list is its text field: there is nothing
to choose, and the client opens the field at once. `toolCallId` is empty when
the question does not belong to a tool call.

Notifications the **client** sends:

| Method | Params |
|---|---|
| `_locus/waiting` | `sessionId`, `count` |

Notifications the **engine** sends:

| Method | Params |
|---|---|
| `_locus/wake` | `sessionId`, `wakeId`, `title`, `withdrawn?` |
| `_locus/moved` | `sessionId`, `cwd` |
| `_locus/suggestion` | `sessionId`, `text` |

`_locus/moved` says the session now works in another folder: it moved into
a git worktree, or back. From then on `cwd` is the folder paths are shown
against and `@` completion reads. An `available_commands_update` follows
when the commands of the new folder differ, and the status object carries
the new `cwd`, `branch` and `worktree`.

`_locus/suggestion` is a guess at the person's next message. It comes after
the `session/prompt` response of a turn the person typed that ended on the
agent's answer. Only an engine attached to an interactive client sends it,
by the model of the `suggestions` option, and none while that option is
`off`. None is sent in plan mode, or after a turn that failed, was stopped,
or was started by a wake.

Where the person has not chosen the model, the first such turn sends a
`notice` in its place: which model will guess, what a guess costs and how to
turn the guesses off. That model is asked nothing in that turn, and the
guesses start with the turn after. The notice is sent once and kept for
later sessions.

The client shows the guess in the empty prompt in place of an example, puts
it into the prompt on Tab or the right arrow, never sends it by itself, and
drops it when the next turn starts.

### Messages sent while a turn runs

The client keeps what the person sends while a turn runs, and the agent
reads it at its next step:

1. The client sends `_locus/waiting` with the number of messages the agent
   can read this way: plain text at the head of its queue. It sends the
   number again when it changes, `0` included.
2. After the next tool call the engine sends `_locus/typed`. The client
   answers with those messages, takes them out of its queue and shows them
   in the conversation where they were read.
3. The engine adds them to that tool call's result, marked as the person's
   words, and records each as a user message: a `session/load` replays it
   as a `user_message_chunk` at that place.

- A turn that ends without a tool call asks for nothing. The messages stay
  with the client, which sends them as the next `session/prompt`.
- The count is kept for the running turn only. One sent between turns is
  not used.
- A client that never sends `_locus/waiting` is never asked.
- A request the client does not answer within ten seconds counts as no
  message, and the turn goes on.

### Turns the engine asks for

The protocol lets only the client start a turn. A loop, a scheduled prompt
and background work that ended need one nobody typed, so the engine asks:

1. The engine sends `_locus/wake` with a `wakeId` and a `title` that says
   what it is for (`Loop w1 (every 5m)`).
2. The client starts the turn when nothing else is running and the person's
   own queued messages have gone first. It sends `session/prompt` with an
   empty `prompt` and `_meta.locus.wake` set to the `wakeId`.
3. The engine runs the turn. What started it arrives as a `notice`, and its
   prompt, if it has one, as a `user_message_chunk`: the client adds no line
   of its own.

- `"withdrawn": true` takes a wake back: the schedule was ended before its
  turn began. The client drops it.
- A `session/prompt` that names a wake the engine no longer holds ends at
  once with `end_turn` and shows nothing. One that arrives while another
  turn runs ends the same way, and the wake is sent again when that turn is
  over.
- A wake belongs to its session and is not kept across `session/load`. The
  schedules behind it are: a session loaded by a client that declares `wake`
  takes them up again, and says so in a `notice`.

The engine sends `_locus/wake` only to a client that declared
`clientCapabilities._meta.locus.wake`. Without it the `/loop` command and
the scheduling tools are not offered, and finished background work waits for
the person's next message.
