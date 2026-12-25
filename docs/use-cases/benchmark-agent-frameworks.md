---
title: Benchmark an AI agent framework
description: "Benchmark Python AI agent frameworks: overhead of eight frameworks with the model held still, then time, tokens, cost and correctness on six tasks."
---

# Benchmark an AI agent framework

Choosing an agent framework on published numbers is hard: the tables
disagree, the tasks are rarely public, and a real model's latency hides
whatever the framework adds. Two measurements settle it, and the repository
carries both as plain scripts you can run, read and port to another
framework.

| Measurement | Question it answers | Model |
|---|---|---|
| Overhead | What does the framework itself cost per turn, per tool call, per import? | Replaced by a double that answers at once |
| Workload | How long, how many tokens, what cost, and was the answer right? | A real one, or an offline stand-in |

## Overhead: hold the model still

Against a provider, one call takes hundreds of milliseconds and a framework
can hide almost any overhead inside it. Replace the model with
[`ScriptedModel`](../concepts/testing.md), which returns a canned turn
immediately, and what is left is the framework: message assembly, the loop,
tool dispatch, events.

```bash
pip install locus-sdk
git clone https://github.com/oracle/locus && cd locus
python benchmarks/framework_overhead.py
```

It reports the median, the 95th percentile and the interquartile range for
building an agent, one model turn, a tool call with its turn, and the time
to the first streamed event, plus the cold import and the peak heap. The
numbers for the current release, and the one the project would rather not
have, are in
[`benchmarks/README.md`](https://github.com/oracle/locus/blob/main/benchmarks/README.md).

## Workload: tasks with a right answer

Overhead says the runtime is thin. It does not say the agent finishes the
job. The workload is six tasks over data generated from a fixed seed, so
every machine has the same rows and nothing is downloaded:

| Task | What it exercises |
|---|---|
| `revenue` | Load the data, then calculate |
| `support-gap` | The same figure for two groups, both reported |
| `two-filters` | Two filters one after the other, then a calculation |
| `flaky-tool` | A tool that fails three times before it answers |
| `mixed-columns` | A JSON column and a free-text column, each with its own tool |
| `trip` | Five agents in a chain, each given the notes of those before it |

Every expected answer is computed from the data in plain Python, never by a
model. A run is correct only when every expected number and id is in the
final text, within half a percent for a number.

```bash
python benchmarks/workload.py
```

With no model named, a stand-in plays each task correctly with no network.
That proves the harness and times the framework; its token counts are
fixtures. To measure a model, name it:

```bash
python benchmarks/workload.py --model oci:openai.gpt-5.5 --runs 5
python benchmarks/workload.py --model ollama:qwen3 --task flaky-tool --json
```

Those runs make real calls, billed to whoever owns the credential, so start
with a small `--runs`. Each task reports the share of correct runs, the
median time, the mean tokens and model calls, and the cost per thousand
runs. The cost is blank for a model with no registered price, never zero;
[register what you are billed](agent-cost-control.md) to fill it in.

## Read one run in code

The same figures are on every result, so a benchmark of your own agent needs
no harness:

```python
result = await agent.arun("What percentage of all customers churned?")
print(result.text)
print(result.metrics.iterations, result.metrics.tool_calls, result.metrics.tool_errors)
print(result.metrics.total_tokens, result.metrics.duration_ms, result.metrics.cost_usd)
```

## Compare frameworks

The repository runs the overhead measurement on eight frameworks. Each gets
its own environment and a scripted model in place of the real one:

```bash
python benchmarks/compare/run.py
```

Measured on 25 December 2026: CPython 3.12.12, macOS arm64, the median of three runs,
the model replaced by a scripted double.

| Framework | Version | Cold import | Build agent, 1 tool | One model turn | Tool call + turn |
|---|---|---:|---:|---:|---:|
| Locus | 6.13.0 | 201.7 ms | 0.024 ms | 0.267 ms | 0.756 ms |
| Anthropic SDK tool runner | 2.25.0 | 1550.3 ms | 0.017 ms | 0.340 ms | 0.693 ms |
| LangGraph | 1.3.6 | 535.3 ms | 0.634 ms | 0.857 ms | 2.338 ms |
| OpenAI Agents SDK | 0.30.0 | 517.0 ms | 0.045 ms | 0.980 ms | 2.451 ms |
| Google ADK | 2.17.1 | 383.7 ms | 0.011 ms | 1.275 ms | 2.553 ms |
| PydanticAI | 2.84.0 | 460.2 ms | 0.235 ms | 2.297 ms | 4.145 ms |
| CrewAI | 1.15.54 | 748.4 ms | 0.029 ms | 7.479 ms | 10.311 ms |
| Claude Agent SDK | 0.2.205 | 447.7 ms | 0.005 ms | 216.655 ms | 238.787 ms |

The table is a record of that day. The command installs the newest release
of each framework, so the versions move: run it for today's figures, on your
own hardware.

Three notes on reading it:

- **Cold import** is what a minimal tool-using agent needs from the
  framework, measured in fresh processes.
- **The Anthropic SDK row is its tool runner**, a loop over the Messages API
  with no agent object. Its client is built once, and the runner is built
  for each run.
- **The Claude Agent SDK runs its loop in a separate process**, which
  `query()` starts for each run, so its turns include starting that process.
  With one session kept open, a model turn takes 4.03 ms and a tool call
  with its turn 10.7 ms.

Against a real model, a framework that runs in the caller's process adds
under one percent to a run. Overhead is felt in a CLI, a serverless cold
start and a test suite.

The table is measured by the Locus project, which has a stake in the
outcome, so the adapters are short and public: run them on your own
hardware, and send a pull request if one does a framework a disservice. The
method is in
[`benchmarks/README.md`](https://github.com/oracle/locus/blob/main/benchmarks/README.md#against-other-frameworks).

For a comparison of your own, on overhead or on the workload:

- **The tasks are not Locus code.** The data, tools, prompts and checks in
  `benchmarks/workload.py` are ordinary Python functions. Two functions,
  `_agent` and `run_task`, are the Locus part; replace them to run another
  framework on identical work.
- **One model, one provider, for every framework.** The model is most of
  the time and all of the tokens' price, so a comparison across models
  measures the models.
- **Report correctness with cost.** A framework that is cheaper because it
  stopped retrying the flaky tool is not cheaper.
- **Give each framework its own defaults.** Retries, parallel tool calls
  and prompt scaffolding differ; say which were changed and why.
- **Publish the runs.** `--json` writes every figure for a run, with the
  versions, so a result can be checked rather than believed.

If you maintain an independent benchmark and want Locus in it, the workload
and the adapters are meant to be lifted. Open an
[issue](https://github.com/oracle/locus/issues) if a task or tool needs to
change to match yours.

## Go further

- [Testing AI agents](testing-ai-agents.md): the doubles that hold the model
  still, and evals with a judge in CI
- [Control AI agent costs](agent-cost-control.md): budgets, prices and the
  cost on every result
- [Benchmark the router](../how-to/router-benchmark.md): how reliably a
  model's goal picks the right multi-agent shape
- [Multi-agent workflows](multi-agent-workflows.md): the shapes beyond a
  chain
