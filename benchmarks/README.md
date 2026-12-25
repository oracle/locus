# Benchmarks

An agent framework should be a thin runtime. That is a claim, and claims about
performance are worth exactly as much as the numbers behind them, so this
directory measures Locus and publishes what it finds — including the number we
would rather not have.

## Method

Every measurement replaces the model with
[`locus.testing.ScriptedModel`](../src/locus/testing.py), a double that returns
a canned turn immediately. Against a real provider a single call costs hundreds
of milliseconds and a framework can hide almost any amount of overhead inside
it. With the model pinned at roughly zero, what remains **is** the framework:
message assembly, the loop, tool dispatch, hook fan-out, event construction.

Figures are per-operation medians over 500–2000 iterations with the interpreter
warmed first, reported with p95 and interquartile range so the spread is
visible rather than implied. Import cost is measured in a fresh subprocess,
because an import is paid once per process and timing it in-process measures a
dictionary lookup.

```bash
python benchmarks/framework_overhead.py           # table
python benchmarks/framework_overhead.py --json    # machine-readable
python benchmarks/framework_overhead.py --quick   # smoke run
```

## Results

`locus 2.10.0` · CPython 3.12.3 · Linux x86-64 · 2026-08-16

| operation | median | p95 | IQR |
| --- | ---: | ---: | ---: |
| `Agent(...)` — no tools | **0.263 ms** | 1.018 ms | 0.078 ms |
| `Agent(...)` — 1 tool | **0.257 ms** | 0.992 ms | 0.072 ms |
| `run_sync` — 1 model turn | **0.802 ms** | 1.782 ms | 0.335 ms |
| `run_sync` — tool call + turn | **3.357 ms** | 5.535 ms | 1.323 ms |
| `run()` — time to first event | **0.790 ms** | 1.657 ms | 0.392 ms |
| `import locus` — cold process | **255.9 ms** | — | — |

Peak Python heap for one agent doing one turn: **138 KiB**, of which 128 KiB is
still retained afterwards.

## Reading these

**The runtime is thin.** Sub-millisecond agent construction and a
sub-millisecond turn mean that against any real model — where a fast provider
answers in 300 ms and a reasoning model takes several seconds — Locus is well
under 1% of wall-clock. A full tool round trip at 3.4 ms is the most expensive
in-loop operation and is still noise beside inference.

**Import is not thin, and that is the honest weak spot.** 256 ms to
`import locus` is slow enough to be felt in a CLI, a serverless cold start, or
a test suite that spawns processes. Profiling with `python -X importtime`
attributes it roughly as:

```
270 ms  locus
252 ms    locus.core.config
169 ms      locus.core.command
 63 ms        pydantic          (54 ms pydantic_core, 33 ms asyncio)
```

About 63 ms is pydantic and effectively fixed — it is a core dependency and
every framework built on it pays the same. The remainder sits under
`locus.core.command`, and that part is ours. Deferring work there behind lazy
imports is the obvious lever, and this table exists partly so that improvement
is visible when it lands rather than asserted.

## A workload with a right answer

Overhead says the runtime is thin; it does not say an agent finishes the job.
`workload.py` is six tasks with an answer that is either right or wrong: five
tool-using analyses of a table generated from a fixed seed (a load and a
calculation, two groups compared, two stacked filters, a tool that fails
three times before it answers, a JSON column beside a free-text one) and a
five-agent chain that plans a trip. Every expected answer is computed from
the data in plain Python.

```bash
python benchmarks/workload.py                         # offline stand-in
python benchmarks/workload.py --model MODEL --runs 5  # a real model: real calls
python benchmarks/workload.py --json
```

Per task it reports the share of correct runs, the median time, the mean
tokens and model calls, and the cost per thousand runs (blank for a model
with no registered price). Without `--model` a stand-in plays every task
correctly with no network: that checks the harness and times the framework,
and its token counts are fixtures, not measurements.

The data, tools, prompts and checks are plain Python with no Locus in them.
Two functions, `_agent` and `run_task`, are the Locus part, so that someone
with no stake in the outcome can replace them and run another framework on
identical work.

## What is deliberately not measured

**Throughput and concurrency.** Both are dominated by the provider and by how
you deploy, so a number here would say more about the harness than about
Locus.

## Against other frameworks

`compare/run.py` runs the same three operations in eight frameworks: build an
agent with one tool, run one model turn, run a tool call and the turn after
it. The model is a scripted double in each, so what is timed is the
framework. Every adapter also asserts that the final text is the scripted one
and that the tool ran exactly once. Each framework gets its own environment
from `uv`, at the newest release it resolves.

Where a framework takes a model object, the double is built the way that
framework's own tests build one. The Anthropic SDK's double is a scripted
transport under its client. The Claude Agent SDK's is a scripted Messages API
on localhost, because its loop runs in a process of its own.

```bash
python benchmarks/compare/run.py            # all eight, three repeats; needs uv
python benchmarks/compare/run.py --json
```

Measured on 25 December 2026 · CPython 3.12.12 · macOS arm64 · median of three runs · the
model replaced by a scripted double

| framework | version | cold import | build agent, 1 tool | one model turn | tool call + turn |
| --- | --- | ---: | ---: | ---: | ---: |
| **Locus** | 6.13.1 | **181.8 ms** | 0.024 ms | **0.262 ms** | **0.633 ms** |
| Anthropic SDK tool runner | 2.25.0 | 959.0 ms | 0.016 ms | 0.331 ms | 0.666 ms |
| LangGraph | 1.3.6 | 486.9 ms | 0.608 ms | 0.778 ms | 1.924 ms |
| OpenAI Agents SDK | 0.30.0 | 467.7 ms | 0.045 ms | 0.968 ms | 2.219 ms |
| Google ADK | 2.17.1 | 342.5 ms | 0.011 ms | 1.002 ms | 1.927 ms |
| PydanticAI | 2.84.0 | 401.9 ms | 0.226 ms | 1.864 ms | 3.591 ms |
| CrewAI | 1.15.54 | 689.5 ms | 0.030 ms | 5.650 ms | 8.339 ms |
| Claude Agent SDK | 0.2.205 | 390.6 ms | **0.005 ms** | 182.547 ms | 198.677 ms |

Cold import covers what a minimal tool-using agent needs from each framework,
in fresh processes; some frameworks import lazily, and their top-level module
alone says little. A turn is timed over 1000 iterations: 300 for Google ADK,
200 for CrewAI and 30 for the Claude Agent SDK.

**What this shows.** Locus has the shortest cold import, about half the next
framework's, and the shortest model turn. The Anthropic SDK's tool runner is
close behind on a turn, and on a tool call with its turn the two are within
the spread of the three runs; both take well under half of the next
framework's time. The Claude Agent SDK, Google ADK and the Anthropic SDK
build what a run needs faster.

**Two rows are a different kind of thing.** The Anthropic SDK row is its tool
runner: a loop over the Messages API with no agent object, so its client is
built once and what is built for each run is the runner.

The Claude Agent SDK runs its loop in a separate process, which `query()`
starts for each run, so its turns include starting that process. With one
session kept open (`ClaudeSDKClient`), a model turn takes 3.23 ms and a
tool call with its turn 7.99 ms, over 30 consecutive turns.

**The table is a record of that day.** Each framework is installed at its
newest release, so the versions move: rerun the command for today's figures.

**What it does not show.** Against a real model, a framework that runs in the
caller's process adds under one percent to a run: it does not make an agent
faster in any way a person would notice. Overhead is felt in a CLI, a
serverless cold start and a test suite, and it says nothing about whether an
agent finishes the job; that is what `workload.py` is for.

**Who measured it.** The Locus project, which has a stake in the outcome, on
one machine. That is the reason the adapters are short and in this directory:
read them, run them on your own hardware, and if one does a framework a
disservice, a pull request that fixes it is welcome. CrewAI draws a panel on
the console for every run, which its figures include; that is its default.
