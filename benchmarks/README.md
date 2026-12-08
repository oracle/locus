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

`compare/run.py` runs the same three operations in six frameworks: build an
agent with one tool, run one model turn, run a tool call and the turn after
it. The model is a scripted double in each, built the way that framework's
own tests build one, so what is timed is the framework. Every adapter also
asserts that the final text is the scripted one and that the tool ran exactly
once. Each framework gets its own environment from `uv`, at the newest release
it resolves.

```bash
python benchmarks/compare/run.py            # all six, three repeats; needs uv
python benchmarks/compare/run.py --json
```

CPython 3.12.12 · macOS arm64 · median of three runs · 2026-12-08

| framework | version | cold import | build agent, 1 tool | one model turn | tool call + turn |
| --- | --- | ---: | ---: | ---: | ---: |
| **Locus** | 6.8.6 | **174.8 ms** | 0.023 ms | **0.232 ms** | **0.542 ms** |
| LangGraph | 1.2.25 | 382.2 ms | 0.591 ms | 0.736 ms | 1.569 ms |
| OpenAI Agents SDK | 0.26.2 | 376.7 ms | 0.044 ms | 0.786 ms | 1.852 ms |
| PydanticAI | 2.79.0 | 358.3 ms | 0.213 ms | 1.348 ms | 2.524 ms |
| Google ADK | 2.16.0 | 303.1 ms | **0.011 ms** | 1.482 ms | 2.284 ms |
| CrewAI | 1.15.50 | 905.2 ms | 0.025 ms | 5.152 ms | 7.603 ms |

Cold import covers what a minimal tool-using agent needs from each framework,
in fresh processes; some frameworks import lazily, and their top-level module
alone says little.

**What this shows.** Locus imports in about half the time of the next
framework and runs a turn in about a third of it. Google ADK builds an agent
faster.

**What it does not show.** Against a real model every figure here is under
one percent of a run: a framework does not make an agent faster in any way a
person would notice. Overhead is felt in a CLI, a serverless cold start and a
test suite, and it says nothing about whether an agent finishes the job; that
is what `workload.py` is for.

**Who measured it.** The Locus project, which has a stake in the outcome, on
one machine. That is the reason the adapters are short and in this directory:
read them, run them on your own hardware, and if one does a framework a
disservice, a pull request that fixes it is welcome. CrewAI draws a panel on
the console for every run, which its figures include; that is its default.
