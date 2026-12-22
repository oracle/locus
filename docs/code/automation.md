---
description: "Run Locus Code without the interface in a script or a pipeline, score it on a set of tasks, and drive its engine from an editor."
---

# Scripts, scoring and editors

Running without the interface, scoring Locus Code on a set of tasks, and
driving the engine from an editor.

## Without the interface

```bash
locus -p "summarize what this package does"
git diff | locus -p "review this diff"
locus -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- `--output-format json` prints one result object; `stream-json` prints one
  event per line. The result object carries `produced` when the run recorded
  artifacts, findings or sources, and `effort`, the level the model ran at,
  on a model that has the setting.
- The exit status is `0` on success, `1` when the run failed and `130` when it
  was interrupted.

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

1. A new folder is made and the case's starting files are copied into it.
2. A session works on the case's prompt there, with nobody attending.
3. The case's check files are copied in and its check commands run.
4. The folder and the session's records are removed.

The session never sees the check files, so it cannot write its answer to fit
them.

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
that speaks the Agent Client Protocol. [protocol.md](protocol.md) is
the contract.
