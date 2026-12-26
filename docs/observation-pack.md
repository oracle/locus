# ObservationPack: purpose, design and status

## Why we are building it

A locus-code benchmark run (14 real tasks, DeepSeek V4 Pro) passes the most
tasks of the harnesses we compared (60%), but sends about **5M input tokens per
run**. A large share of that is old tool output. A coding agent reads a 20 KB
file or a long test log once. Today that output then rides along in every
later request until compaction clears it. When compaction does clear it, the
bytes are gone, so the model has to run the tool again.

NVIDIA's SoL-Pi paper (arXiv 2609.20519, repo `NVlabs/SoL-Pi`,
`src/sol-pi/extensions/observation-pack/`, MIT) tested several harness
mechanisms. ObservationPack was the best single one in their ablation:
score 44.8 → 47.2 with 6% fewer tokens. It is also **lossless**: the model can
always get the exact bytes back. We ported the idea to Python in the SDK
(locus-sdk). Locus Code, which is built on the SDK, offers it behind a
setting that is off unless a person turns it on.

## What it does

1. **A large output goes whole, then as a stand-in.** A text tool output over
   10 KiB is sent in full for its first 2 model requests. After that, the
   request carries a short placeholder: an id, the size, about 1 KB of the
   first and last lines, and a hint to call `obs_recall`.
2. **Only the outgoing request changes.** The run's stored history and its
   checkpoints always keep the full output.
3. **The exact bytes are archived.** They go to an archive per session, as
   plain text: `<directory>/<session>/observation-pack/objects/<obs_id>.txt`.
   Beside each object, `<obs_id>.json` records what its id was made from.
   `swapped.txt` keeps the swaps across a restart, and `ledger.jsonl` logs
   what happened. [The archive on disk](#the-archive-on-disk) says where it
   lives and how it is protected.
4. **`obs_recall(id, offset | line)` reads them back.** It is registered
   automatically. It pages the exact bytes, up to 16 KB or 400 lines per call,
   and never splits a UTF-8 character. Every read is checked against the
   object's record first.
5. **It fails open.** Any error sends the full output instead.

### The archive on disk

The archive holds the session's tool outputs as **plain text**. It is not
encrypted, whatever encryption the checkpointer applies to the run's state.
Keep it where a file with that content may be: `directory=` chooses the
place.

Where it lives:

- Without a `directory`, archives go to a folder of the current user's own
  in the system's temp folder: `locus-observation-pack-<uid>`. On Windows the
  temp folder already belongs to one user, and the name has no suffix.
- That folder is created with mode `0700`. One that is open to group or
  others is closed. One that is a symbolic link, or belongs to another user,
  is refused.
- A `directory` you pass is used as it is, whether it is a real directory
  or a symbolic link to one. Its owner and mode are not checked, so pass one
  that only the current user can write to.
- A subagent's archive is a folder inside its parent's. Inside the default
  folder, the checks on that folder cover it too.

What the archive does in either place:

- Every folder it creates is `0700` and every file `0600`. These are POSIX
  modes; on Windows, access follows the rules of the folder the archive is
  in.
- Objects and records are written once, exclusively. An object that is
  already there is reused only after a check: against the output in hand,
  or, for an output that was cut on arrival, against its record.
- Inside `directory`, no folder and no file is used through a symbolic
  link. That covers the session's folders, the objects, the records,
  `swapped.txt` and `ledger.jsonl`.
- Every read is checked. `obs_recall` returns bytes only when they hash to
  the SHA-256 in the object's record, and the record's tool, call id and
  hash give the id that was asked for. Otherwise the call reports an error
  and returns nothing from the archive.
- An object without a record is not served. When a session is loaded, its
  output counts as not swapped: it is sent whole again, and the record is
  written the next time the same output is archived.

A folder or file that is refused does not fail the request. The output is
sent as it would be without the pack, and a ledger line that cannot be
written is dropped.

### The prompt-cache problem, and how it is handled

Providers charge about a tenth for the part of a request that is
byte-identical to the previous one. Our runs hit that cache about 92% of the
time, because history only grows at the end. Swapping an output for its
placeholder changes an earlier part of the request, so everything after it
loses the discount on that request. Doing that on every request would cost
more than it saves.

`SwapCostModel` therefore **batches and prices** swaps. A batch of due outputs
waits until both of these are true:

- together they free at least `min_batch_bytes` (32 KiB);
- `saved_tokens × cache_read_cost × horizon ≥ rewrite_tokens × (cache_write_cost − cache_read_cost)`.

Here `horizon` is the number of requests made so far (at least 4), capped at
the requests left before compaction is due.

The exception is a swap behind a part of the request that is changing anyway
(a compaction, or a sliding window). That swap costs nothing and goes
straight away. Once an output is swapped it stays swapped, so the new prefix
is stable. All prices and thresholds are config fields, so they can be tuned
from benchmark logs.

Scripted runs, one 13 KB read per step, cost weighted with cached input at 0.1:

| Run | Cache breaks | Cost vs. no pack |
|---|---|---|
| 40 steps, 1M window | 12 (38 if every output were swapped on its own) | −42% |
| 60 steps, 128k window | 19, and no compactions (2 without the pack) | −28% |
| 40 steps, 30k window | swaps ride on compaction | about +1% |

### How it works with compaction (ContextCompactor, #86)

- **Compaction triggers later.** The trigger measures the request as it is
  actually sent, so outputs that are already swapped no longer push the run
  towards compaction.
- **Clearing old output is lossless.** Stage-1 clearing replaces an old
  output with a one-line stub that names its archive id. It falls back to the
  old lossy stub only if archiving fails.
- **Summaries keep the ids.** A summary ends with a "Recallable tool outputs"
  list of the ids it folded in, and the next summary carries that list
  forward.

### Mechanism ledger

The pack records into Action Fusion's per-run `MechanismLedger` as
`observation_pack`, with one of these outcomes:

| Outcome | When |
|---|---|
| `swap` | once per swap batch |
| `placeholders` | once per request that sent any, with the bytes not resent |
| `recall` | each `obs_recall` call |
| `cleared_recallable` | an output compaction cleared into a recallable stub |
| `archived_on_arrival` | an output too large to send whole, archived when it came in |
| `fail_open` | something failed and the full output was sent |

Each row carries the `session`, and the `agent` name when the pack belongs to
a named agent such as a subagent. Per-session counters are also available from
`agent.observation_pack.stats(thread_id)`.

## Where things are

| Piece | Location |
|---|---|
| Mechanism | `src/locus/memory/observation_pack.py` (SoL-Pi MIT notice in the header and in `THIRD_PARTY_LICENSES.txt`) |
| Config | `ObservationPackConfig` in `src/locus/agent/config.py`; <code>AgentConfig(observation_pack=True &#124; ObservationPackConfig(...))</code>, off by default in the SDK |
| Request transform | `_get_model_response` in `src/locus/agent/runtime_loop.py` |
| Compaction hooks | `src/locus/memory/compaction.py` (`archive=` on `compact`) |
| Tests | `tests/unit/test_observation_pack.py`; prefix-break bounds in `tests/unit/test_cache_prefix.py`; the archive's protection in `tests/unit/test_hardening_observation_pack.py` |
| Locus Code wiring | `locus-code/src/locus_code/engine/session/observing.py`; off by default; on with `"observationPack": true` in the settings; the archive is in the session's folder, `obs_recall` is behind the permission gate, and `/status` has an `observationPack` line |

## Status

### Whole outputs past the cap, and subagents

**1. Nothing lost to the per-result cap.**

- With the pack on, `max_tool_result_length` (32,000 chars) no longer cuts
  output before the pack sees it. An output up to `max_inline_chars`
  (default 128,000 chars) goes whole.
- That limit is never more than an eighth of a known context window and never
  less than the old cap.
- A larger output is archived whole when it arrives
  (`ObservationPack.intake`) and sent cut around a marker. The marker gives
  the archive id and the byte offset of the cut, so `obs_recall` reads exactly
  what was left out.
- Later placeholders and compaction stubs for that output point at the
  archived original, not at the cut copy.
- The old cap still applies when the pack is off, when archiving fails, when
  the output contains images, or when an explicit `tool_result_store` is
  configured.

**2. Subagents get the pack too.**

- A subagent started by a run that has the pack (the `task` tool,
  `run_subagent`, `Subagent`) gets the parent's settings and `obs_recall`.
- Its archive lives in its own namespace under the parent's session:
  `<session>/subagents/<task>/observation-pack/`.
- Its ledger rows are attributed with `agent=<subagent name>` and its own
  session.
- A caller that passes `observation_pack=` explicitly keeps its own choice.
- How it reaches the subagent: the parent's settings ride on the
  parent-run context (`enter_parent_run(observation_pack=...)`), and
  `_build_child` in `src/locus/agent/subagent.py` picks them up.

Locus Code builds subagents through the SDK, so a subagent gets its own
archive and the SDK's `obs_recall` for it. The session's own `obs_recall`
reads the session's archive and is not handed to subagents. The inline
limit comes from the SDK config.

### Not started

- **A real benchmark ablation.** Run the 14 tasks with
  `"observationPack": true` in the settings and without it, then compare input tokens,
  cache hits, cost and pass rate.
- **Tuning.** Adjust `min_batch_bytes`, `cache_read_cost` /
  `cache_write_cost`, `horizon_requests` and `max_inline_chars` once those
  benchmark logs exist. The ledger rows and `stats()` give the numbers needed.
