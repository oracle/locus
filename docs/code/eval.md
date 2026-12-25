---
description: "Score Locus Code on a set of tasks: the eval command runs each case in a folder of its own, checks the result, and fails a build when the score drops."
---

# Scoring on a set of tasks

`locus code eval` runs Locus Code on a set of tasks and scores what it did.
Use it to compare two models, to see what a change of instructions or
settings costs, or to keep a pipeline from shipping a setup that got worse.

```bash
locus code eval --list                        # the suites that come with Locus Code
locus code eval locus-sdk --list              # the cases of one suite
locus code eval locus-sdk -m oci:openai.gpt-oss-120b
locus code eval ./evals --case fix-login --report report.json
locus code eval ./evals --baseline report.json --min-pass-rate 0.9
```

## How a case runs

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

## A suite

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

## The suite that comes with it

`locus-sdk` asks for what Locus Code is for: work on the Locus SDK.

| Case | The task | What is checked |
|---|---|---|
| `agent-with-tools` | build an agent with two tools of its own, and tests | the agent is run on a scripted model and must call both tools with the right results |
| `workflow-routing` | build a `StateGraph` that routes support tickets, and draw it | tickets it has not seen are routed, and the diagram names the steps |
| `sdk-knowledge` | say which parts of the SDK to use for memory, approval and evaluation | every import in the answer resolves against the installed SDK |
| `fix-a-tool` | fix an agent whose tool lets stock go negative | the tool refuses what it should, and leaves the stock as it was |

## Options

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
