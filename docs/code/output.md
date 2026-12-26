---
description: "Output formats of a Locus Code run without the interface: text, the result object of json, the events of stream-json, and the exit status."
---

# Output formats

What a run with `-p` prints, and how it ends. `--output-format` chooses the
format.

| Format | Standard output | Standard error |
|---|---|---|
| `text` (the default) | the answer | a note for each tool call as it ends; `--quiet` leaves the notes out |
| `json` | one [result object](#the-result-object) when the run ends | |
| `stream-json` | [one event per line](#one-event-per-line) as each thing happens, and the result object last | |

With `--json-schema`, the text format prints the value alone, and the result
object carries it as `structuredOutput`. See
[An answer in a shape you name](automation.md#an-answer-in-a-shape-you-name).

## Exit status

| Exit status | Meaning |
|---|---|
| `0` | the run ended without an error. This includes a run in which calls were refused, and one that stopped at the step limit or ran out of context |
| `1` | the run failed: an error, an answer that does not match the schema, a goal that was not met, or the [spending limit](models.md#a-spending-limit) reached before the work was done |
| `2` | nothing ran: the command line was refused, no model is connected or the named model cannot be used, or `-r` names a session that does not exist |
| `130` | the run was interrupted |

`locus code eval` has statuses of its own, under
[Options](eval.md#options).

## The result object

`--output-format json` prints one object when the run ends:

```json
{"type": "result", "result": "`calc.py` has 2 lines. ...", "stopReason": "end_turn",
 "isError": false, "error": null, "sessionId": "f6a6328df4b84345ac9d587515594f77",
 "model": "demo:coder",
 "usage": {"inputTokens": 5155, "outputTokens": 30, "totalTokens": 5185},
 "costUsd": null}
```

| Key | Meaning |
|---|---|
| `result` | the agent's answer, as text. For a command that only reports, such as `/mcp list`, what it reported |
| `stopReason` | why the turn ended: `end_turn`, `cancelled`, `max_turn_requests` at the step limit or the spending limit, `max_tokens` when the conversation no longer fits the model |
| `isError`, `error` | whether the run failed, and with what |
| `sessionId` | the session, to go on with `-r` |
| `model` | the model the run was on |
| `effort` | the level the model ran at; only on a model that has the setting |
| `usage` | `inputTokens`, `outputTokens` and `totalTokens` of the run |
| `costUsd` | what the session has cost; `null` for a model without a price |
| `budget` | the [spending limit](models.md#a-spending-limit): `maxCostUsd`, `maxTokens`, and `reached`, which is `true` when no further model call would start; only when the session has a limit |
| `answeredBy` | how many calls each [fallback model](models.md#when-the-model-does-not-answer) answered, by model; only when one did |
| `structuredOutput` | the answer as a value; only with `--json-schema` |
| `produced` | the artifacts, findings and sources the run recorded; only when there are some |
| `goal` | `met` and `reason`; only when a goal was checked |
| `answerCheck` | what the answer says that the tool results do not back; only when the check found something |

## One event per line

`--output-format stream-json` prints an event as each thing happens, one JSON
object per line, and the result object last.

| `type` | Carries |
|---|---|
| `init` | `sessionId`, `model`, `mode`, `cwd`, and `effort` on a model that has the setting |
| `text` | a piece of the answer: `messageId`, `text` |
| `thought` | a piece of the model's reasoning: `messageId`, `text` |
| `tool` | a tool call as it moves from `pending` to `in_progress` to `completed` or `failed`: `id`, `tool`, `title`, `status`, `summary`, `isError`, and `parent` for a subagent's call |
| `plan` | the task list: `entries`, each with `content` and `status` |
| `mode` | the permission mode, when it changes |
| `notice` | `severity`, `title`, `description` |
| `result` | the result object |
