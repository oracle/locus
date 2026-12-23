---
description: "Run Locus Code without the interface in a script or a pipeline, score it on a set of tasks, and drive its engine from an editor."
---

# Scripts, scoring and editors

This page is for work nobody attends: a run from a script or a pipeline
such as GitHub Actions, a score for Locus Code on a set of tasks, and the
engine driven from an editor.

## Without the interface

```bash
locus -p "summarize what this package does"
git diff | locus -p "review this diff"
locus -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- In a checkout that was never trusted, which is where a pipeline starts, the
  project's own `allow` rules, model, hooks and MCP servers are held back,
  and a run with `-p` does not say so. Put the rules in
  `~/.locus/settings.json` on the runner, or set `LOCUS_CODE_TRUST=1` for a
  checkout whose settings you have reviewed. See
  [Trust](permissions.md#trust).
- Piped input is added after the prompt argument when it starts to arrive
  within three seconds. A producer that takes longer is not waited for, and
  the run goes on with the prompt alone. For slow input, redirect a file
  (`locus -p "review this" < diff.txt`), or leave the argument out and put
  the whole prompt on standard input, which is read to its end.
- The answer goes to standard output. In the text format, each tool call is
  noted on standard error as it ends; `--quiet` leaves the notes out.
- A command that only reports, such as `/mcp list` or `/skills`, prints what
  it reported as the answer. See
  [Commands](commands.md#in-a-script).
- `-c` takes up the most recent session of the folder and `-r <id>` a named
  one, so a script can ask a second question in the same conversation.

| Exit status | Meaning |
|---|---|
| `0` | the run ended without an error. This includes a run in which calls were refused, and one that stopped at the step, time or cost limit or ran out of context |
| `1` | the run failed: an error, an answer that does not match the schema, or a goal that was not met |
| `2` | nothing ran: the command line was refused, no model is connected or the named model cannot be used, or `-r` names a session that does not exist |
| `130` | the run was interrupted |

A script that needs the work done, and not only an answer, checks more than
the exit status:

- `stopReason` in the result object is `end_turn`.
- In the `stream-json` format, no `tool` event ended with the `status`
  `failed` and a `summary` of `Needs approval`, `Denied`, `Plan mode` or
  `Refused`.
- No `tool` event has a `summary` that starts with
  `Refused by a PreToolUse hook`: a call a hook refused ends as `completed`.

### The result object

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
| `stopReason` | why the turn ended: `end_turn`, `cancelled`, `max_turn_requests` at the step, time or cost limit, `max_tokens` when the conversation no longer fits the model |
| `isError`, `error` | whether the run failed, and with what |
| `sessionId` | the session, to go on with `-r` |
| `model` | the model the run was on |
| `effort` | the level the model ran at; only on a model that has the setting |
| `usage` | `inputTokens`, `outputTokens` and `totalTokens` of the run |
| `costUsd` | what the session has cost; `null` for a model without a price |
| `structuredOutput` | the answer as a value; only with `--json-schema` |
| `produced` | the artifacts, findings and sources the run recorded; only when there are some |
| `goal` | `met` and `reason`; only when a goal was checked |
| `answerCheck` | what the answer says that the tool results do not back; only when the check found something |

### One event per line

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

### An answer in a shape you name

A script that reads the answer needs it in a known shape. `--json-schema`
takes a JSON Schema, written out or as a file, and the answer is a JSON value
that matches it:

```bash
locus -p "run the tests and report" --mode auto \
  --json-schema '{"type": "object",
                  "properties": {"passed": {"type": "boolean"},
                                 "failures": {"type": "array", "items": {"type": "string"}}},
                  "required": ["passed", "failures"]}'
# {"passed": false, "failures": ["tests/test_calc.py::test_add"]}

locus -p "list the public functions" --json-schema functions.schema.json --output-format json
```

- In the text format the value is all that is printed. In the result object it
  is `structuredOutput`, next to the agent's closing line in `result`.
- The agent works as usual and hands the answer over at the end. A value that
  does not match is refused with what is wrong, and the agent corrects it.
- A run that ends without a matching answer has failed: exit status `1`, and
  `error` in the result object says so.
- A schema that cannot be read is refused before anything runs.
- A subagent works without the schema: only the session's own answer is held
  to it.

## Scoring it on a set of tasks

`locus code eval` runs Locus Code on a set of tasks and scores what it did.
Use it to compare two models, to see what a change of instructions or
settings costs, or to keep a pipeline from shipping a setup that got worse.

```bash
locus code eval --list                        # the suites that come with Locus Code
locus code eval locus-sdk --list              # the cases of one suite
locus code eval locus-sdk -m oci:openai.gpt-4.1
locus code eval ./evals --case fix-login --report report.json
locus code eval ./evals --baseline report.json --min-pass-rate 0.9
```

For each case:

1. A new folder is made in the system's temporary folder, the case's
   starting files are copied into it, and it is made a git repository where
   git is installed.
2. The case's `setup` commands run there.
3. A session works on the case's prompt there, with nobody attending.
4. The case's check files are copied in and its check commands run.
5. The folder and the session's records are removed.

The session never sees the check files, so it cannot write its answer to fit
them.

- The session reads your `~/.locus/settings.json` and the administrator's
  file, as any session does. To compare two setups, change those between
  runs.
- A `.locus/settings.json` among a case's starting files is in a folder that
  is not trusted: its `deny` and `ask` rules apply and the rest is held back,
  unless the run is started with `LOCUS_CODE_TRUST=1`.
- An `AGENTS.md` among the starting files is read.

### A suite

A suite is a file of cases in the format of the Locus SDK's `locus.evaluation`
module: `cases.json`, `cases.jsonl` or `cases.yaml`. Name the file, or the
folder that holds it. Every field the SDK grades applies to a session as it
does to any agent:

| Field | The case passes when |
|---|---|
| `expected_tools`, `forbidden_tools` | the session called, or did not call, these tools |
| `expected_output_contains`, `expected_output_not_contains` | its answer has, or does not have, this text |
| `expected_refusals` | these tools were refused by the permission rules |
| `max_iterations`, `max_duration_ms` | it stayed within this many model calls, or this many milliseconds |
| `max_total_tokens`, `max_cost_usd` | it stayed within this budget |

The work in the folder is named in the case's `metadata`:

| Key | Meaning |
|---|---|
| `files` | a folder beside the suite file, copied in before the session |
| `setup` | commands run in the folder before the session |
| `check_files` | a folder beside the suite file, copied in after the session |
| `check` | commands run after the session; each passes when it exits with `0` |
| `timeout` | seconds one such command may take (300 unless set) |

```json
[
  {
    "name": "fix-login",
    "prompt": "The login test fails. Find out why and fix it.",
    "expected_tools": ["bash"],
    "max_cost_usd": 1.0,
    "tags": ["fix"],
    "metadata": {
      "files": "start/login",
      "check_files": "checks",
      "check": ["\"$LOCUS_EVAL_PYTHON\" check_login.py"]
    }
  }
]
```

A command finds two interpreters in its environment:

- `LOCUS_PYTHON` is the Python Locus Code itself runs on, which has the Locus
  SDK.
- `LOCUS_EVAL_PYTHON` is the Python of the virtual environment the session
  made in the folder (`.venv`), and the same as `LOCUS_PYTHON` where it made
  none.

### The suite that comes with it

`locus-sdk` asks for what Locus Code is for: work on the Locus SDK.

| Case | The task | What is checked |
|---|---|---|
| `agent-with-tools` | build an agent with two tools of its own, and tests | the agent is run on a scripted model and must call both tools with the right results |
| `workflow-routing` | build a `StateGraph` that routes support tickets, and draw it | tickets it has not seen are routed, and the diagram names the steps |
| `sdk-knowledge` | say which parts of the SDK to use for memory, approval and evaluation | every import in the answer resolves against the installed SDK |
| `fix-a-tool` | fix an agent whose tool lets stock go negative | the tool refuses what it should, and leaves the stock as it was |

### Options

| Option | Effect |
|---|---|
| `-m`, `--model` | the model the sessions run on |
| `--mode` | the permission mode of the sessions: `auto` unless set |
| `--effort` | how hard the model thinks |
| `--case NAME`, `--tag TAG` | run only these cases; both can be repeated |
| `--repeats N` | run each case N times, for a model that does not answer the same way twice |
| `--jobs N` | cases run side by side |
| `--report FILE` | save the report: JSON, or Markdown for a name that ends in `.md` |
| `--baseline FILE` | a report saved earlier: a case that passed there and fails now fails the run |
| `--min-pass-rate RATE` | the share of cases that must pass, from `0` to `1`: `1` unless set |
| `--keep` | keep each case's folder and session, and say where they are |
| `--json` | print the report as JSON |

- A session runs in `auto` mode with its check on, since nobody is there to
  answer: a call that would be put to a person is refused, and the case is
  graded on what the session did next.
- Each case is a real session on the model you name, and a suite costs what
  those sessions cost. The totals of a run say what the whole run cost.
- `max_duration_ms` on a case stops a session that runs longer, and the case
  fails. `max_cost_usd` and `max_total_tokens` fail a case that spent more;
  they do not stop it.
- The exit status is `0` when the report clears the gate, `1` when it does
  not, `2` when the suite or the model cannot be used and `130` when the run
  was interrupted.

## In an editor

`locus acp` runs the engine on standard input and output for a client
that speaks the Agent Client Protocol. [The protocol](protocol.md) is the
contract.

An editor that takes an agent by its command line is given these:

| Setting of the editor | Value |
|---|---|
| Command | `locus` (or the full path, such as `~/.local/bin/locus`) |
| Arguments | `acp` |
| Working directory | the project folder |
| Environment | none needed; `LOCUS_CODE_MODEL` names a model, and the other [variables](settings.md#environment-variables) apply |

- The engine signs in as `locus` does in a terminal: with what `locus login`
  stored, the settings and the environment.
- A call that needs approval is put to the editor, which shows it in its
  own dialog. The modes, the rules and the audit log are the same.
- The engine expects a pipe on both sides, as an editor gives it, and ends
  when its input closes.

To see the engine answer by hand, send it the first message of the protocol
and keep the input open for a moment:

```bash
(printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1,"clientCapabilities":{}}}'; sleep 2) \
  | locus acp | head -n 1
```

The answer names the agent and what it can do:

```json
{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1,
  "agentCapabilities": {"loadSession": true, "promptCapabilities": {"image": true, "embeddedContext": true}, ...},
  "authMethods": [], "agentInfo": {"name": "locus-code", "title": "Locus Code", "version": "0.1.1"}}}
```
