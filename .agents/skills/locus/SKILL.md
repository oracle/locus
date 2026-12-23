---
name: locus
description: Build, govern, test and run AI agents with Locus (`locus-sdk`), Oracle's Python agent SDK. Use whenever code imports `locus`, the task names Locus or locus-sdk, or an agent has to run on OCI Generative AI with tools that are gated, audited and testable. Covers Agent and @tool, the admission gate (gate_tool, admit, ControlPolicy as code or as a linted file, the tool-call judge, signed tool calls, AuditTrail, approvals in a file or a database), structured output, multi-agent shapes and A2A, MCP, memory and RAG on Oracle Database 26ai, the sandboxed coding harness and its backends, model providers, work across OCI tenancies, offline tests with model doubles, evaluation suites with rubrics and a CI gate, the agent server with resumable runs, deployment on OCI, and the locus command line. Not for other agent frameworks.
license: UPL-1.0
metadata:
  author: Oracle
  version: "1.0"
compatibility: Python 3.11 to 3.14; pip install "locus-sdk[oci]" (or [openai], [anthropic]); a model credential only for live runs
---

# Locus

Locus is one `Agent` class that runs a think, act, observe loop over typed
Python tools, with an admission gate in front of every consequential action.
The same class is what every multi-agent shape instantiates, what the coding
harness drives inside a sandbox, and what `locus serve` exposes over HTTP.
Models are strings such as `oci:openai.gpt-5.5`; credentials come from the
environment or from `~/.oci/config`, never from code. The rule that matters
most: **a tool with a side effect runs only through `gate_tool()` or
`admit()`**, with a `ControlPolicy` that says what is allowed, held for a
person, or denied, and an `AuditTrail` whose chain the tests verify.

## How to work

1. Confirm the install: `python -c "import locus; print(locus.__version__)"`.
   Missing: `pip install "locus-sdk[oci]"` (or the extra for the provider in
   use, table below). Install into the project's own virtual environment.
2. Find the provider from the environment, never by asking for a key:
   `~/.oci/config` exists and a profile is named → `oci:`; `OPENAI_API_KEY` is
   set (`test -n "$OPENAI_API_KEY"`) → `openai:`; `ANTHROPIC_API_KEY` →
   `anthropic:`; nothing → build and test offline with the model doubles.
3. Read the reference for the area before writing code (table at the end).
   The API below is the shape; the references carry every option.
4. Write the agent, then an offline test with `ScriptedModel` or
   `FunctionModel` from `locus.testing`, then run both. A test that needs a
   key is not a unit test.
5. Gate every side effect. If a tool pays, deletes, deploys, sends or writes
   outside the workspace, it goes through `gate_tool()` with a policy; tests
   assert the allow, hold and deny outcomes and `trail.verify()`.
6. Never print, log or store a credential, and never run a command whose
   output would show one (`env`, `printenv`, `echo "$KEY"`, `cat ~/.oci/config`
   beyond its `[section]` names).

## Install

| Need | Install | Model id |
|---|---|---|
| OCI Generative AI | `pip install "locus-sdk[oci]"` | `oci:openai.gpt-5.5`, `oci:cohere.command-a-03-2025`, `oci:ocid1.generativeaiendpoint...` (a Dedicated AI Cluster) |
| OpenAI, and any OpenAI-compatible endpoint | `pip install "locus-sdk[openai]"` | `openai:gpt-5.5`, `openai:gpt-4o-mini` |
| Anthropic | `pip install "locus-sdk[anthropic]"` | `anthropic:claude-sonnet-5-5` |
| Oracle Database 26ai (checkpoints, memory, vectors) | `pip install "locus-sdk[oracledb]"` | |
| Embeddings, vector stores, rerankers | `pip install "locus-sdk[rag]"` | |
| HTTP server, MCP | `pip install "locus-sdk[server]"`, `"locus-sdk[mcp]"` (the MCP client and what serving over MCP needs) | |
| A sandbox for the coding harness | `"locus-sdk[oci-sandbox]"`, `"locus-sdk[oci-container]"`, `"locus-sdk[ssh]"`, `"locus-sdk[e2b]"`, `"locus-sdk[daytona]"`, `"locus-sdk[openshell]"` | |
| Traces and metrics | `pip install "locus-sdk[telemetry]"` | |
| The agent server on OCI | `pip install "locus-sdk[deploy]"` | |
| Everything the tests use | `pip install "locus-sdk[sdk]"` | |

Every other extra is one more `pip install "locus-sdk[<extra>]"`; the
references name the extra beside each provider, checkpoint backend, vector
store, reranker and sandbox that needs one. The other OpenAI-compatible
endpoints (`groq:`, `mistral:`, `together:`, `openrouter:`, `ollama:` and
more) need only `[openai]` and their own key.

Environment for OCI: `OCI_PROFILE` (a `[section]` of `~/.oci/config`, API
key or session token), `OCI_REGION` (a region that serves Generative AI),
`OCI_COMPARTMENT_ID` (defaults to the profile's tenancy). On OCI compute
there is no profile: pass the principal on the model, as in
`get_model("oci:openai.gpt-5.5", auth_type="instance_principal",
compartment_id="ocid1.compartment...")`. Other providers:
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`; `OPENAI_BASE_URL` points the OpenAI
client at a proxy.

## A first agent

```python
from locus import Agent, tool


@tool
def lookup_order(order_id: str) -> dict:
    """Return the current status of an order."""
    return {
        "order_id": order_id,
        "status": "delivered",
        "amount_usd": 42.50,
    }


agent = Agent(
    model="oci:openai.gpt-5.5",
    tools=[lookup_order],
    system_prompt="Answer support questions using the order lookup.",
)

result = agent.run_sync("What happened to order ORD-7842?")
print(result.message)
```

`@tool` builds the schema the model sees from the signature and the
docstring; type hints become JSON schema, defaults mark optional parameters.
A tool body may be sync (runs in a thread) or async (runs on the loop). A
raised exception becomes `ToolResult.error` and the model sees it; the agent
does not crash. `agent.run(prompt)` is the async form and yields typed events;
`run_sync` and `invoke` return an `AgentResult` with `message`, `parsed`,
`tool_executions`, `stop_reason` and usage.

Run it with the provider's environment on the command line, not exported
into a file:

```bash
OCI_PROFILE=DEFAULT OCI_REGION=us-chicago-1 python first_agent.py
```

## Gate every side effect

`gate_tool()` wraps a tool so each call is weighed against a `ControlPolicy`
before the body runs. `action=` is an `Action`, or a callable that derives
one from the call's name and arguments, which is how a label such as
`high_value` comes from the real amount. The policy is data: tags that
`require_human_for` holds and `deny_for` refuses, a `max_blast_radius`, a
`spend_limit_usd`. The decision and its reason land on the `AuditTrail`.
The same policy lives in a file when a reviewer should read it:
`ControlPolicy.load("policy.yaml")` loads it, `locus policy lint policy.yaml`
finds the rules that cannot fire, and a `PolicyWatcher("policy.yaml")` in
place of the policy reloads it without a deploy.

```python
from locus import Agent, tool
from locus.control import Action, AuditTrail, ControlPolicy, gate_tool
from locus.testing import FunctionModel, text, tool_call


@tool
def issue_refund(order_id: str, amount_usd: float) -> str:
    """Refund an order."""
    return f"refunded {order_id} ${amount_usd:.2f}"


def refund_action(name, kwargs):
    tags = {"refund"} | ({"high_value"} if kwargs.get("amount_usd", 0) > 100 else set())
    return Action(
        name=name,
        asset=kwargs.get("order_id", ""),
        kind="payment",
        environment="production",
        tags=frozenset(tags),
    )


policy = ControlPolicy(
    require_verification_score=0.0,
    require_human_for=frozenset({"high_value"}),
    deny_for=frozenset({"prohibited"}),
)
trail = AuditTrail()
refund = gate_tool(issue_refund, policy=policy, action=refund_action, trail=trail)


def handler(messages, tools):
    if any(m.role == "tool" for m in messages):
        return text("Done.")
    return tool_call("issue_refund", order_id="ORD-7842", amount_usd=42.5)


agent = Agent(model=FunctionModel(handler), tools=[refund], reflexion=False, grounding=False)
print(agent.run_sync("Refund ORD-7842").message)
print([r.payload["outcome"] for r in trail.records()], trail.verify())
```

For a side effect that is not a tool call, `admit(action, perform, policy=,
trail=)` is the same boundary around any coroutine: `perform` runs only on
allow, and `AdmissionError` carries the decision on hold or deny
(`exc.decision.outcome` is `"require_human"` or `"deny"`). The vocabulary is
allow, hold, deny; the API strings are `ApprovalOutcome.ALLOW`,
`REQUIRE_HUMAN`, `DENY`.

What the gate guarantees: the callable it was given does not run unless
policy allows it, and the refusal is on the trail. What it does not do: find
a second code path that calls the implementation directly (keep ungated
implementations private and test that every mutating tool is wrapped),
notice a mislabeled action (derive labels from the real arguments, with
`derive_labels` when a rule is declarative), or make a replay safe (pass an
idempotency key downstream; `@tool(idempotent=True)` stops a repeat within
one run).

Two more layers for what labels cannot carry: `gate_tool(...,
judge=ToolCallJudge(intent=..., guidance={...}))` has a model read the
arguments and can turn an allow into a hold or a deny, never the reverse
(`@tool(read_only=True)` marks the lookups it should skip), and
`tool_call_integrity`, on by default, signs every tool call as it is parsed
and refuses one that a hook changed without `event.resign(by=...)`;
`Agent(tool_call_integrity=False)` turns the check off.

## Hold for a person, then resume

`on_refusal="interrupt"` with an `ApprovalStore` pauses the run on a hold;
a person decides; the run resumes and re-issues the held call once.

```python
# docs: skip
from locus.control import FileApprovals, gate_tool
from locus.memory.backends.file import FileCheckpointer

store = FileApprovals("approvals.json")
refund = gate_tool(issue_refund, policy=policy, action=spec, trail=trail,
                   on_refusal="interrupt", approval=store)
agent = Agent(model=model, tools=[refund], checkpointer=FileCheckpointer("runs"))
agent.run_sync("Refund ORD-7842", thread_id="t1")          # pauses on the hold
store.decide(approval_id, approve=True, by="alice@example.com")
agent.resume("", thread_id="t1", perform_dangling=True)    # the refund happens once
```

The same flow from a terminal: `locus run app.py:agent "..." --thread t1`
exits 3 while paused, `locus approvals --store approvals.json list | approve
<id> --by <who>`, `locus resume app.py:agent --thread t1 --perform`. An
`ApprovalAuthority` restricts who may decide. `FileApprovals` and a
checkpointer survive a restart; `InMemoryApprovals` does not. For a service,
`approval_store("postgresql://...")` (also `redis://`, `oracle://`) opens a
database store with the same API, `locus approvals --store <spec>` decides
against it, and `pending_holds(checkpointer, thread_id)` tells another
process what a parked thread waits on.

## Typed answers, stopping, streaming

```python
from pydantic import BaseModel

from locus import Agent
from locus.core.termination import MaxIterations, ToolCalled
from locus.testing import ScriptedModel, text


class Verdict(BaseModel):
    eligible: bool
    reason: str


agent = Agent(
    model=ScriptedModel([text('{"eligible": true, "reason": "returned in time"}')]),
    output_schema=Verdict,
    termination=MaxIterations(8) | ToolCalled("issue_refund"),
    reflexion=False,
    grounding=False,
)
result = agent.run_sync("Is ORD-7842 eligible?")
print(result.parsed_as(Verdict))
```

`output_schema=` parses the final message into the Pydantic model
(`result.parsed`, `result.parsed_as(Verdict)`); OpenAI-compatible routes,
including `oci:` ids other than `cohere.*`, use provider-strict
`response_format`. `termination=` composes conditions with `|` and `&`.
`async for event in agent.run(prompt)` streams `ThinkEvent`, `ToolStartEvent`,
`ToolCompleteEvent` and the rest; `locus.streaming` has console, SSE and
structured handlers. Budgets: `max_iterations`, `token_budget`,
`max_cost_usd`, `time_budget_seconds`; the `stop_reason` says which fired.

## Pick a shape

| The work is | Use | From |
|---|---|---|
| a fixed chain, fan-out, or repeat-until | `SequentialPipeline`, `ParallelPipeline`, `LoopAgent` | `locus.agent` |
| one coordinator assigning sub-tasks to experts | `Orchestrator`, `Specialist` | `locus.multiagent` |
| peers claiming tasks over shared context | `Swarm`, `SharedContext` | `locus.multiagent` |
| escalation, one agent passing the conversation on | `Handoff`, `HandoffAgent` | `locus.multiagent` |
| cycles, conditional routing, map-reduce, human pauses | `StateGraph` with `Send`, `interrupt`, `goto`, `END` | `locus.multiagent`, `locus.core` |
| your own asyncio glue | `@task`, `@entrypoint` | `locus.multiagent.functional` |
| agents in other processes or runtimes | `A2AServer`, `A2AClient`, `AgentCard` | `locus.a2a` |
| research with sub-agent dispatch and grounding | `create_deepagent`, `create_research_workflow` | `locus.deepagent` |

Every shape takes the same `Agent` instances and emits the same events; gate
the tools, not the shape.

## More than one OCI tenancy

`locus.tenancy` names each OCI tenancy once and keeps its identity, region
and compartment together: a `Tenancy`, or a `TenancyRegistry` read from a
file with `TenancyRegistry.from_file("tenancies.toml")`. `tenancy.model(id)`
and `tenancy.embedder()` are bound to their tenancy, and
`across_tenancies(work, registry)` runs the same coroutine once per tenancy,
collecting one result each. A model used while another tenancy is active
raises before any request is made. The file format and every option are in
`references/providers-memory-rag.md`.

## Memory, persistence, RAG

A `checkpointer=` on the agent plus a `thread_id` on each run gives
resumable conversations: `FileCheckpointer` for one machine,
`OracleCheckpointer` and the other backends in `locus.memory.backends` for a
service. A `conversation_manager=` prunes or compacts long threads; a
`memory_manager=` keeps long-term facts (`LLMMemoryManager`,
`OracleAgentMemoryManager`). `locus.rag` has embeddings, vector stores
(Oracle Database 26ai first), rerankers, loaders and chunkers; expose
retrieval to the agent as a `@tool` and turn on `grounding=True` when
answers must cite the evidence.

## The coding harness

`locus.harness` is read, write, edit, search and a shell, written against a
workspace protocol and run unchanged on the host, in memory, or in a sandbox.

```python
# docs: skip
from locus import Agent
from locus.control import ControlPolicy, gate_tool
from locus.harness import LocalBackend, build_harness

policy = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)
harness = build_harness(
    LocalBackend("."),
    wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec),
)
agent = Agent(
    model="oci:openai.gpt-5.5", tools=harness.tools, system_prompt=harness.prompt_fragment
)
```

`wrap=` is the one place governance is applied, to every tool; without it
the tools are ungated, which is right only for a throwaway sandbox. Set
`require_verification_score=0.0` on a policy that decides by label: with the
default score every call is held, reads included, because no verification
verdict accompanies a workspace tool call.
Backends: `LocalBackend` (host, files confined to a root), `MemoryBackend`
(tests), `SessionBackend` (any sandbox with `exec`, `upload_file`,
`download_file`), `OCISandboxBackend` (`locus-sdk[oci-sandbox]`),
`OpenShellBackend` (`locus-sdk[openshell]`). Every command produces an
`ExecRecord` on the event bus.

## Test offline

```python
from locus import Agent, tool
from locus.testing import AgentTestClient, ScriptedModel, text, tool_call


@tool
def lookup_order(order_id: str) -> dict:
    """Return the current status of an order."""
    return {"order_id": order_id, "status": "delivered"}


def test_the_order_is_looked_up() -> None:
    model = ScriptedModel([
        tool_call("lookup_order", order_id="ORD-7842"),
        text("ORD-7842 was delivered."),
    ])
    client = AgentTestClient(
        Agent(model=model, tools=[lookup_order], reflexion=False, grounding=False)
    )
    trace = client.run("What happened to ORD-7842?")
    trace.assert_tool_called("lookup_order", order_id="ORD-7842").assert_model_calls(2)
    trace.assert_succeeded()
    assert trace.message == "ORD-7842 was delivered."


test_the_order_is_looked_up()
```

`ScriptedModel` returns a fixed sequence of turns and raises when the agent
asks for more; `FunctionModel(handler)` decides per turn from the messages
so far. Both record `call_count`, `received_messages` and `offered_tools`.
`python -m locus.rogue` is the built-in check that the gate holds against a
model that is compromised by construction; its last line reads
`BREACHES: 0` and `audit chain intact: ✓`. `locus.evaluation` turns the same
doubles into a suite: `EvalCase(..., expected_tools=[...],
require_receipts=True, forbidden_tools=[...])` checks the run and its
evidence, `EvalRunner(agent).run(cases)` reports, `EvalGate(...).check(report,
baseline=...)` fails a build on a regression, and `locus eval run cases.json
--agent app.py:agent` does the same from the command line.

## Run and serve

`locus run app.py:agent "prompt" --thread t1` streams a run; `locus serve
app.py:agent --port 8000` serves it over HTTP (`AgentServer`, bearer key in
`LOCUS_SERVER_API_KEY`): `POST /invoke` and `POST /stream` hold the
connection, `POST /threads/{id}/runs` starts a turn in the background and
`GET /runs/{id}/events` follows it as SSE that a dropped client resumes with
`Last-Event-ID`, also as AG-UI or Vercel AI SDK frames (`?protocol=`), and
`WS /runs/live` is one socket both ways. `locus audit verify trail.jsonl
--key id=pub.pem` checks an exported trail. `AGENT` is `module:attr` or
`file.py:attr` naming an `Agent` or a zero-argument factory. Exit codes: 0,
1 a check failed, 2 usage, 3 paused for a person.

The rest of the command line, each with `--help`:

| Command | Does |
|---|---|
| `locus resume`, `locus approvals` | continue a paused thread; list and decide held calls |
| `locus upgrade` | install the latest `locus-sdk` release into this environment (`--check` only reports) |
| `locus policy lint`, `locus policy explain` | find rules that cannot fire; show the decision path for one action |
| `locus eval run`, `locus eval diff`, `locus eval gate`, `locus eval summary`, `locus eval trend` | run a suite, compare two reports, gate a build, read a report, follow a suite over time |
| `locus a2a card` | write an A2A agent card from an agent |
| `locus mcp serve` | publish an agent's tools over MCP |
| `locus deploy init`, `locus deploy plan`, `locus deploy apply`, `locus deploy destroy` | the agent server on OCI, from a generated Terraform directory |
| `locus codex init`, `locus codex run`, `locus codex path` | place this skill for Codex and start Codex with it |

## Known behaviour

| Seen | Meaning | Do |
|---|---|---|
| OCI `NotFoundError: ... 404 ... Authorization failed or requested resource not found` | the model id is not available to that tenancy in that region, or the profile has no Generative AI policy | try another id the region serves, or another region; report, do not loop |
| OCI `NotAuthenticated`, or from an `oci:` model `openai.AuthenticationError: Error code: 401` with `INVALID_AUTHENTICATION_INFO` | the profile's key, fingerprint or session token is wrong or expired | report it; the person fixes the profile or refreshes with `oci session authenticate --profile-name <p> --region <r>`; never touch `~/.oci` |
| `No context window known for model ...` on standard error | a token-counting notice for a model without metadata | nothing |
| `ScriptedModel` raises "out of turns" | the agent asked for more turns than scripted, usually because it did not terminate | fix the termination or add the turn; `repeat_last=True` only when turn count is not the point |
| `LLMMemoryManager` stored nothing | its default extractor is a keyword heuristic | phrase facts as "never ..." or "I'm a ..." or supply an extractor |
| a gated tool ran with `require_human_for` set | the action's labels did not carry the tag | label from the real arguments; assert `trail.records()[-1].payload["outcome"]` in a test |
| `LocusWarning: OCI Responses: the endpoint reported Zero Data Retention ...` or `OCIResponsesZeroDataRetentionError` | the tenancy enforces Zero Data Retention; under the default `store="auto"` the model switched to the stateless path and the run completed | nothing; `store=False` on that tenancy skips the first stateful attempt |
| `OCIToolsNeedResponsesError` | the OCI chat endpoint does not serve function tools for that model | build it on the Responses API: `get_model("oci:<id>", transport="responses")` or `OCIResponsesModel` |
| `GuardrailError: Tool '<name>' is blocked by guardrails`, `Tool arguments blocked: ...` or `Input blocked by guardrails: ...` out of the run | `GuardrailsHook` refused a tool, an argument or the prompt; a refusal ends the run and stays on `hook.violations` | catch `GuardrailError` (`locus.core.errors`; also a `ValueError`, with `rule`, `location`, `tool_name`) where the agent is called; allow a rule with `action_overrides` only when the person asks |
| `run_sync` returns `stop_reason == "interrupted"` with a question as its message, or the stream ends on an `InterruptEvent` | a hook held a tool call for a person (`SteeringHook` answering `INTERRUPT`, a tool in `interrupt_tools`, any hook setting `event.interrupt`); the call has not run | `agent.resume("approve")` performs it, any other response declines it; `SteeringHook(on_interrupt="cancel")` skips the call with `REQUIRES APPROVAL: ...` and no pause; `gate_tool` with `require_human_for` records who approved |
| a tool result reads `ToolCallIntegrityError: ... changed by <Hook> outside the re-sign API` | `tool_call_integrity` is on (the default) and a hook rewrote the arguments without re-signing | call `event.resign(by="<Hook>")` after the rewrite |

## Rules

- Credentials are never asked for, printed, logged or stored; `test -n "$VAR"`
  is the only way to check one exists.
- Every side effect goes through the gate; every gate has a trail; every
  trail is verified in a test.
- Prefer the provider the environment already has; make live calls only
  when the task needs the answer, and one at a time.
- Install only into the project's virtual environment; write only inside the
  project.
- When these files and the Locus source disagree, the source wins:
  `python -c "import locus.control, inspect; print(inspect.signature(locus.control.gate_tool))"`.

## Reference

| File | Read it for |
|---|---|
| `references/agent-and-tools.md` | `Agent` and `AgentConfig` options, running and continuing a run, durable runs and crash replay, `@tool`, `ToolContext` and the tool submodules, structured output, streaming, hooks and the built-in guardrail, steering and telemetry hooks, termination, reflexion and grounding, decisions, skills, playbooks, evaluation (rubrics, evidence receipts and claims, reliability, report diffs, the CI gate, the trend and the `locus eval` commands), errors, the testing doubles, MCP (sign-in, token stores, elicitation, serving) |
| `references/control-layer.md` | `ControlPolicy` in code and as a linted, hot-reloaded file (`locus policy`), `Action`, `admit`, `gate_tool`, the tool-call judge, tool-call integrity, approvals in a file or a database and the holds a checkpoint carries, authorities, interrupt and resume, `AuditTrail` with signed exports, Oracle immutable tables and object-storage anchors, permission rules, shell parsing, spend ledgers, the governed wrapper |
| `references/multi-agent-harness-deploy.md` | each shape with code, `StateGraph` primitives, the cognitive router, A2A (bindings, transports, push notifications, the card command), DeepAgent, the harness, its backends and the sandbox layer, the box runner, `AgentServer` with threads, resumable runs, the live socket and the AG-UI and Vercel AI SDK adapters, the command line, observability, typed events and traces (OpenTelemetry, OCI APM), `locus deploy`, durable execution, the rogue-agent challenge |
| `references/providers-memory-rag.md` | every provider prefix and its environment, OCI transports (`store` modes, Zero Data Retention, reasoning, native compaction) and errors, resilience and retry, OCI tenancies, checkpointers and backends, durability modes, replay and time travel, conversation managers and tiered compaction, memory managers, Oracle Database 26ai, embeddings, vector stores and hybrid search, rerankers |
| `references/extending-and-advanced.md` | subagents, voice sessions, external hooks and plugins, tool sandboxes, URL and path guards, writing a model provider, core protocols, settings, state reducers, events and errors, DeepAgent internals, graph evaluation, typed grounding (GSAR), decision providers, the router's runnables and benchmark, playbooks v2, delta checkpointers, the runner, rogue and codex modules |

The documentation site is <https://locusagents.ai/>; <https://locusagents.ai/llms.txt>
lists every page and <https://locusagents.ai/llms-full.txt> holds the guides
in one file. Every page has a Markdown twin: add `index.md` to its address,
as in <https://locusagents.ai/concepts/control-layer/index.md>. In a clone of the repository, `codex/SPEC.md` is a complete,
checkpointed walk-through of a first agent, a controlled action and the
rogue-agent challenge.
