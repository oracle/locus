---
description: "The box runner (locus-runner) runs one agent's loop inside an NVIDIA OpenShell sandbox for one run, started and supervised by a gateway."
---

# The box runner

`python -m locus.runner` (also installed as `locus-runner`) is one agent's loop,
running inside a NVIDIA OpenShell sandbox for one run. A gateway starts
it as the sandbox's command. The gateway stays the control plane: it decides
every call, performs the tools a box must not, keeps the run's checkpoints and
writes every record. The runner holds no policy, no model key and no audit
chain of its own.

## Environment

| Variable | What it is |
| --- | --- |
| `LOCUS_ADMIT_URL` | The gateway's base URL, reachable from the box. |
| `LOCUS_ADMIT_TOKEN` | The box's workload token, sent as a bearer token. Never logged. |
| `LOCUS_RUN_ID` | The run this box serves. |
| `<model.api_key_env>` | The OpenShell placeholder of the model's key, named by the manifest. |
| `<mcp[].credential_env>`, `<api[].credential_env>` | Placeholders of MCP and API connector credentials, named by the manifest. |
| `SHIV_ROOT` | Where `locus-runner.pyz` unpacks itself (the image sets it). |
| `LOCUS_RUNNER_STATE` | Optional. A directory outside the workspace for [the runner's own files](#the-runners-own-files). |

A placeholder is not a credential: the sandbox's proxy swaps it for the real
value on its bound host and nowhere else.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The run finished, parked on a person, or the gateway said stop. |
| 2 | Refused: the manifest asks for a tool, a provider or a credential this runner does not have. |
| 1 | Error: no gateway configured or reachable, or the run failed. |

## What it does

1. `GET /internal/v1/runner/next` → `start`, `resume` or `stop`.
2. `GET /internal/v1/runner/manifest` → the `RunManifest`; one for another run
   is refused.
3. Builds the agent (`locus.runner.build_runtime`). Tools, by `runs`:
   - `box`: the harness tools over `/sandbox`; `ask_user` pauses the run for an
     answer; `task` starts a subagent in the same box, as a child run
     (`POST /internal/v1/runs/{id}/children`).
   - `gateway`: `POST /internal/v1/runs/{id}/tools/{name}`, admitted and
     performed by the gateway.
   - `mcp:<id>`: `tools/call` on that mount, from the box.
   - `api:<id>`: one operation of that API connector, from the box. The
     request is `locus.runner.api_request(connector, operation, arguments)`:
     the gateway computes the same request when it admits the call. A path
     with a `.` or `..` segment is refused, because an HTTP client resolves
     those away and would send another request than the one admitted.
4. Every call but the gateway's own is admitted first
   (`POST /v1/admit {run_id, call_id, tool, arguments}`). An MCP or API call
   carries the admission's one-shot decision token as `x-locus-decision`; the
   box guard checks it against the request on the wire.
5. Progress goes to `POST /internal/v1/runs/{id}/events` (`token`, `think`,
   `tool_start`, `tool_complete`, `harness.exec`, …), spooled to
   `/sandbox/.locus/events.jsonl` through outages.
6. It ends with `POST /internal/v1/runs/{id}/result`:

    ```json
    {"status": "done", "final_message": "...", "stop_reason": "complete",
     "usage_reported": {"prompt_tokens": 20, "completion_tokens": 40}}
    {"status": "parked",
     "waiting": {"kind": "approval", "call_id": "c5", "tool": "bash", "approval_id": "ap-1"}}
    {"status": "parked", "waiting": {"kind": "question", "call_id": "q1", "question": "..."}}
    {"status": "refused", "error": "..."}
    {"status": "error", "error": "..."}
    ```

   `usage_reported` is the runner's own count; the box guard's metered count is
   the one that bills and budgets.

## Holds and parking

A call the gateway holds for a person is waited on up to
`budgets.park_ttl_s` (default 600 s). Approved in time, it is asked about again
with its `approval_id` and runs. Still undecided, the run pauses there: the
agent's state is checkpointed with the gateway
(`PUT /internal/v1/runs/{id}/checkpoint`), what it waits for is written to
`/sandbox/.locus/parked.json` and reported, and the process exits 0.

When the decision comes the gateway starts the box again and `next` answers
`resume` with `{approval_id, decision}` (or `{answer}` for a question). The
runner restores the checkpoint and re-asks about the held call naming its
approval; the gateway admits only the exact call it approved. Which call was
held is read from that checkpoint, not from `parked.json`.

## The runner's own files

The runner keeps four files in `/sandbox/.locus`: the event spool
(`events.jsonl`), the number of the next event (`events.seq`), what a parked
run waits for (`parked.json`) and its log (`runner.log`). The workspace is the
one place every box keeps from one start to the next. It is also where the
agent's commands write, so the runner does not take these files at their word:

- `parked.json` is written for whoever inspects the box and is never read
  back.
- A runner sends the event batches it queued itself. The spool file is read
  once, by the next runner of the run, before it runs anything. Each batch is
  checked again; one that is not a batch of reportable events, numbered below
  the run's next event, is dropped.
- `events.seq` counts only when it is a regular file holding a plain number.

`LOCUS_RUNNER_STATE` names another directory for all four. Set it when the
box keeps a second directory across starts that the agent does not work in;
the files in the workspace are then not used at all.

Commands run as the same user as the runner. A directory outside the
workspace is therefore out of reach of the file tools, not of a command, and
the next event number is still taken from a file. What the gateway decided
and recorded itself never comes from these files.

## What a command cannot use

`bash` is admitted as a command, not as a model or connector call, so it must
not be able to make one:

- commands inherit the runner's environment **without** `LOCUS_ADMIT_TOKEN`
  and without any credential placeholder;
- once its runtime is built, the runner wipes the token and every placeholder
  out of its initial environment block (`/proc/<pid>/environ`) and
  `os.environ`, so a command running as the same user finds only empty values
  there; `LOCUS_RUNNER_HARDEN=non-dumpable` adds `prctl(PR_SET_DUMPABLE, 0)`
  for a sandbox that does not identify processes through `/proc` (see below).

The image runs as uid 10001 with no capabilities. The box guard still meters
every model call per run, whoever sends it.

## Getting it

- `locus-runner.pyz`, built with `scripts/build_runner_pyz.sh <wheel> <out>`,
  runs on any CPython 3.12 on linux x86_64: `python3 locus-runner.pyz`. It is
  not attached to GitHub releases; a gateway builds its own from the
  locus-sdk version it pins and hands it to the box.
- `ghcr.io/oracle/locus-runner:<version>`: `python:3.12-slim` with git,
  ripgrep and the `.pyz`; workspace `/sandbox`.

## Keeping the token and placeholders from commands

The runner stays dumpable, because NVIDIA OpenShell identifies the process behind every
DNS lookup and connection through `/proc/<pid>` and refuses one it cannot identify. Once
its runtime is built, before any command runs, it wipes its token and every placeholder
out of its initial environment block (`/proc/<pid>/environ`) and `os.environ`; commands
never inherit them. `LOCUS_RUNNER_HARDEN=non-dumpable` adds `prctl(PR_SET_DUMPABLE, 0)`
for a sandbox that does not identify processes that way.

The runner also writes its log to `/sandbox/.locus/runner.log` (no values), which its
gateway reads when a box ends without a report; with `LOCUS_RUNNER_STATE` set the log is
in that directory instead.
