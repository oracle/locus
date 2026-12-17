# The wire between the client and the engine

Locus Code is two processes. The **engine** is Python: the agent loop, the
tools, the workspace, permissions, sessions. The **client** is TypeScript: the
terminal interface. They speak the [Agent Client Protocol](https://agentclientprotocol.com)
(ACP), protocol version 1: JSON-RPC 2.0, one message per line, over the
engine's standard input and output. Standard error is the engine's log.

The client starts the engine as a child process and is the ACP *client*; the
engine is the ACP *agent*. Any other ACP client (an editor) can start the same
engine with `locus-code acp`.

This page is the contract: which ACP messages are used, what goes in them, and
the extensions under the `locus` key. Everything not listed here is unused and
must be ignored when received.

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
                        "_meta": {"locus": {"askUser": true}}},
 "clientInfo": {"name": "locus-code-cli", "title": "Locus Code", "version": "0.1.0"}}
```

The engine answers with `protocolVersion: 1`, `agentInfo`
(`name: "locus-code"`), and `agentCapabilities`:

- `loadSession: true`
- `promptCapabilities: {image: false, embeddedContext: true}`
- `sessionCapabilities: {list: {}, resume: {}, close: {}}`
- `_meta.locus: {"engine": "<version>", "sdk": "<locus-sdk version>"}`

## Sessions

| Method | Params | Result |
|---|---|---|
| `session/new` | `cwd`, `mcpServers: []` | `sessionId`, `modes`, `configOptions`, `_meta.locus` (the status object, below) |
| `session/load` | `sessionId`, `cwd`, `mcpServers: []` | `modes`, `configOptions`, `_meta.locus`; the engine first replays the conversation as `session/update` notifications |
| `session/resume` | `sessionId`, `cwd` | as `session/load`, with no replay |
| `session/list` | `cwd` (optional) | `sessions: [{sessionId, cwd, title, updatedAt, _meta.locus: {model, turns}}]`, newest first, only sessions with at least one turn |
| `session/close` | `sessionId` | `{}` |
| `session/set_mode` | `sessionId`, `modeId` | `{}`; a `current_mode_update` follows |
| `session/set_config_option` | `sessionId`, `configId`, `value` | `configOptions`; a `config_option_update` follows |
| `session/cancel` (notification) | `sessionId` | stops the running turn; the pending `session/prompt` answers `stopReason: "cancelled"` |

`session/new`, `session/load` and `session/resume` accept
`_meta.locus: {"model": "...", "mode": "..."}` in the request. For a new
session these replace the configured defaults. A saved session keeps its own
model and mode unless the request names others.

A request that names a model the engine cannot use is answered with
`-32602` and a message that says what is missing.

After the response to `session/new`, `session/load` or `session/resume` the
engine sends `available_commands_update` and one notice for each settings
problem.

**Modes** (`modes.availableModes`, ids are stable):

| id | name | Meaning |
|---|---|---|
| `default` | Ask before changes | reads run; edits and commands ask |
| `accept-edits` | Accept edits | reads and file edits run; commands ask |
| `plan` | Plan | reads and read-only commands run; nothing is changed |
| `auto` | Auto | everything runs except what a deny rule, an ask rule or the never-allow floor stops |

A rule from the settings is honoured in every mode: `deny` refuses, `ask`
asks, `allow` runs.

**Config options**: one select option, `id: "model"`, `category: "model"`;
`options` are `{value, name, description}` with `value` a model string such as
`oci:openai.gpt-4.1`.

## A turn

`session/prompt` carries `prompt`: content blocks in the order typed.

- `{"type": "text", "text": "..."}`
- `{"type": "resource_link", "uri": "file:///abs/path", "name": "rel/path"}`
  for an `@` file mention; the engine reads the file.
- `{"type": "resource", "resource": {"uri": "...", "text": "..."}}` for text
  the client already holds.

Image blocks are not accepted; the `image` prompt capability is `false`.

A prompt whose text starts with `/<command>` runs the engine command of that
name (see `available_commands_update`). `/compact [instructions]` and
`/trust` are engine commands as well.

The result is `{"stopReason": ..., "usage": {inputTokens, outputTokens,
totalTokens, cachedReadTokens}}`.

| `stopReason` | When |
|---|---|
| `end_turn` | the agent finished, or the turn failed |
| `cancelled` | `session/cancel`, or the person declined a request without feedback |
| `max_turn_requests` | the iteration, time or cost budget ran out |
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
| `parentToolCallId` | string | set on calls made by a subagent: the `task` call they belong to |
| `agent` | string | the subagent's name, with `parentToolCallId` |
| `durationMs` | number | on the final update |
| `isError` | boolean | the tool reported a failure the model can read |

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
 "toolCall": {"toolCallId": "...", "title": "Bash(npm test)", "kind": "execute",
              "rawInput": {"command": "npm test"},
              "content": [{"type": "content", "content": {"type": "text", "text": "npm test"}}],
              "_meta": {"locus": {"tool": "bash", "reason": "runs a command", "rule": "Bash(npm test)"}}},
 "options": [
   {"optionId": "allow_once", "kind": "allow_once", "name": "Yes"},
   {"optionId": "allow_always", "kind": "allow_always", "name": "Yes, and don't ask again for npm test"},
   {"optionId": "reject_once", "kind": "reject_once", "name": "No, and tell the agent what to do instead"}]}
```

For a file change, `content` holds the `diff` entries of what would be written.

The client answers `{"outcome": {"outcome": "selected", "optionId": "..."}}`,
or `{"outcome": {"outcome": "cancelled"}}`.

- With a rejection the client may add `_meta.locus.feedback`: text the model
  is given as the reason. The turn continues.
- A rejection without feedback, or `cancelled`, ends the turn with
  `stopReason: "cancelled"`.
- `allow_always` is absent when a rule in the settings says `ask`.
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
| `_locus/audit` | | `{"records": [...], "verified": true, "path": "/abs/audit.jsonl"}`: the session's permission decisions as an array of records, and whether the chain is intact |

The status object:

```json
{"model": "oci:openai.gpt-4.1", "mode": "default", "cwd": "/abs", "branch": "main",
 "workspace": "host shell", "contextUsed": 1234, "contextSize": 1047576,
 "costUsd": 0.0123, "tokens": {"input": 0, "output": 0, "cached": 0, "total": 0},
 "tools": ["read", "..."], "instructions": ["AGENTS.md"], "skills": ["..."],
 "title": "...", "sessionId": "...", "engine": "0.1.0", "problems": []}
```

`costUsd` is `null` when the model has no price. `problems` lists what the
engine could not load from the settings.

Requests the **engine** sends:

| Method | Params | Result |
|---|---|---|
| `_locus/ask_user` | `sessionId`, `toolCallId`, `questions: [{question, header, multiSelect, options: [{label, description}]}]` | `{"answers": {"<question>": "<label or text>"}}` or `{"cancelled": true}` |

The engine sends `_locus/ask_user` only to a client that declared
`clientCapabilities._meta.locus.askUser`. Without it the agent is not given
the `ask_user` tool.
