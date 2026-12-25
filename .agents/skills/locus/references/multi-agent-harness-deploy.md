# Multi-agent shapes, the coding harness, serving

This file covers the layers above one `Agent`: the multi-agent shapes Locus ships and when to pick each (pipelines,
orchestrator, swarm, handoff, `StateGraph`, functional API, cognitive router, A2A, DeepAgent); the coding harness in
`locus.harness` (tools, the single gate, labels, the patch format, backends, the sandbox layer, evidence, the box
runner); and serving and operating (`AgentServer`, the `locus` command, the event bus and traces, `locus deploy`,
durable execution, the rogue-agent smoke test).
Examples run offline on doubles from `locus.testing`; where a live model id appears, `"oci:openai.gpt-5.5"` is the form.

## Pick a shape

| Need | Shape | Entry point |
| --- | --- | --- |
| Fixed chain, fan-out or revise-until loop | Pipelines | `locus.agent.SequentialPipeline`, `ParallelPipeline`, `LoopAgent` |
| One coordinator picks experts, correlates, summarizes | Orchestrator | `locus.multiagent.create_orchestrator`, `Specialist` |
| Peers claim queued tasks, share a blackboard, no router | Swarm | `locus.multiagent.create_swarm`, `create_swarm_agent` |
| One agent passes the case up a tier with typed findings | Handoff | `locus.multiagent.create_handoff_manager`, `create_handoff_agent` |
| Cycles, conditional routing, map-reduce, interrupts, checkpoints | StateGraph | `locus.multiagent.StateGraph`, `START`, `END` |
| Hand-written asyncio glue with task bookkeeping | Functional API | `locus.multiagent.functional.task`, `entrypoint` |
| Policy, not the model, must choose the topology | Cognitive router | `locus.router.Router`, `GoalFrame`, `PolicyGate` |
| Agents in other processes or frameworks | A2A | `locus.a2a.A2AServer`, `A2AClient` |
| Long-horizon research ending in a typed row | DeepAgent | `locus.deepagent.create_deepagent`, `create_research_workflow` |

Every shape runs the same `Agent`, takes the same tools and emits on the same event bus; a `StateGraph` node can await
any other shape. Shared state is `AgentState` (`locus.core.state`): immutable `messages`, `tool_executions`,
`confidence`, `metadata`; `with_message(Message.user("hi"))` returns a copy; `to_checkpoint()` /
`AgentState.from_checkpoint(d)` round-trip JSON; `Message` (`locus.core.messages`) has `.system`, `.user`, `.assistant`.
`ScriptedModel([turns], repeat_last=False)` returns fixed turns (`text(...)`, `tool_call(name, **args)`, or a bare
string) and raises past the script; `FunctionModel(handler)` decides each turn from `(messages, tools)`.

## Pipelines

Use when the flow is a plain function of its steps. Each class has one async `run(task) -> PipelineResult` (`success`,
`outputs`, `final_output`, `duration_ms`, `error`) and drives agents through `arun`. A pipeline has no `arun` or
`run_sync`, so pipelines do not nest; put one inside a `StateGraph` node instead.

| Class | Behaviour |
| --- | --- |
| `SequentialPipeline(agents=[...], prompt_template=...)` | output N feeds agent N+1; template vars `{previous_output}`, `{task}` |
| `ParallelPipeline(agents=[...], merge_strategy="concatenate" or "last", separator=...)` | `run(task, task_map={index: prompt})`; a failed agent leaves `""` in its slot and `success=False` |
| `LoopAgent(agent=..., condition=lambda out: bool, max_loops=5, loop_prompt=...)` | stops when `condition(latest_output)` is true or `max_loops` is hit |

```python
import asyncio

from locus.agent import Agent, SequentialPipeline
from locus.testing import ScriptedModel

research = Agent(model=ScriptedModel(["Finding: deploy-77 doubled p99 latency."]))
brief = Agent(model=ScriptedModel(["Status: deploy-77 is the cause; rollback proposed."]))
result = asyncio.run(SequentialPipeline(agents=[research, brief]).run("Why did checkout slow down?"))
print(result.success, len(result.outputs), result.final_output)  # True 2 Status: ...
```

## Orchestrator and specialists

Use when work splits into expert domains and one place owns the routing decision. `Specialist(name, specialist_type,
description, system_prompt, tools=[], model=None, max_iterations=10, confidence_threshold=0.85)`. `execute(task,
context=None)` is one model turn (tool schemas are offered, tool calls are not executed; a specialist that must act
wraps a tool-using `Agent` in a graph node) returning `SpecialistResult` (`output`, `confidence`, `error`, `success`),
an error result without a model.

`create_orchestrator(name, specialists, model)` does not give specialists its model; `orchestrator.with_model(model)`
returns a copy that sets it everywhere. Routing is one model call answered with a fenced ` ```json ` block of
`specialists` (ids), `reasoning`, `subtasks`; with no model every specialist runs and findings are concatenated.
Picked specialists run concurrently (`max_parallel_specialists`, default 5), retried once on an empty reply.

```python
import asyncio
import json

from locus.multiagent import Specialist, create_orchestrator
from locus.testing import FunctionModel, ScriptedModel

logs = Specialist(name="logs", specialist_type="log_analyst", description="Reads error logs.",
                  system_prompt="You read logs.", model=ScriptedModel(["502s start after deploy-77."]))

def coordinator(messages, tools):
    if "## Available Specialists" in (messages[-1].content or ""):
        return "```json\n" + json.dumps({"specialists": [logs.id], "reasoning": "logs", "subtasks": {}}) + "\n```"
    return "deploy-77 caused the incident; roll it back."

orchestrator = create_orchestrator(name="commander", specialists=[logs], model=FunctionModel(coordinator))
result = asyncio.run(orchestrator.execute("Why are checkout requests failing?"))
print(result.success, [r.output for r in result.specialist_results.values()], result.summary)
```

`execute` returns an `OrchestratorResult` (`success`, `summary`, `specialist_results`, `decisions`, `duration_ms`, `error`).
Check: `success` stays `True` when one specialist fails (read `result.specialist_results[<id>].error`);
`result.decisions` lists `RoutingDecision`s (`decision_type` in `invoke`, `correlate`, `summarize`; `specialists`,
`reasoning`, `context`). Factories: `create_log_analyst`, `create_metrics_analyst`, `create_trace_analyst`, `create_code_analyst`.

## Swarm

Use when peers should claim work from a shared queue without a router. `create_swarm_agent(name, capabilities=[...],
system_prompt="", model=None)`; `create_swarm(name, agents, model)` copies `model` into agents that have none. A task
is claimable by an agent whose capability word appears in the task description, or by one with no capabilities; each
agent answers a task once, in `### Findings`, `### Analysis`, `### Blackboard` sections parsed onto `SharedContext`
(`findings`, `blackboard`, `task_results`), so a double must answer in that format.

`await swarm.execute(initial_task=None, decompose_tasks=True)` asks the swarm model to split the task; seed the queue
yourself with `swarm.add_task(description, priority=0)` and `decompose_tasks=False`. It stops when nothing is pending
or `max_iterations` (default 10) is hit.

`create_swarm_agent` returns a `SwarmAgent` (`name`, `capabilities`, `system_prompt`, `model`, `tasks_completed`;
`can_handle(task)`, `priority_for_task(task)`); `add_task` returns the `SwarmTask` (`id`, `description`, `priority`,
`required_tags`, `preferred_tags`, `status: TaskStatus` in `pending`, `claimed`, `in_progress`, `completed`, `failed`;
`claimed_by`, `result`, `error`); set `required_tags` on it and only an agent advertising every tag may claim it.
`execute` returns a `SwarmResult` (`success`, `completed_tasks`, `failed_tasks`, `context`, `summary`, `duration_ms`,
`error`).

## Handoff

Use for tiered escalation where the next tier needs findings, not the transcript. `create_handoff_agent(name,
description="", system_prompt="", tools=None, model=None)` returns a `HandoffAgent` with `can_escalate_to` /
`can_delegate_to` id lists; `create_handoff_manager(agents, max_chain=5)` returns `Handoff`. `execute_handoff` returns
`HandoffResult` (`success`, `output`, `error`, `final_confidence`); `HandoffReason` is `SPECIALIZATION`, `ESCALATION`,
`DELEGATION`, `COMPLETION`, `FAILURE`; `chain_handoff(agent_chain=, task=)` runs several in order.

The target reads a rendered `HandoffContext` (`original_task`, `findings`, `conversation_summary` from `state`,
`handoff_chain`; key messages too when `manager.preserve_full_history`). An unknown target or exhausted chain gives
`success=False`, `error`. `HandoffEvent` (`source_agent_id`, `target_agent_id`, `reason`, `context_summary`) is the
typed shape of a handoff; the live publication is `multiagent.handoff.initiated` on the event bus with those fields,
then `multiagent.handoff.completed`.

```python
import asyncio

from locus.multiagent import HandoffReason, create_handoff_agent, create_handoff_manager
from locus.testing import ScriptedModel

triage = create_handoff_agent(name="L1 Support", model=ScriptedModel(["Billing case."]))
billing = create_handoff_agent(name="L2 Billing", model=ScriptedModel(["Duplicate charge refunded."]))
triage.can_escalate_to = [billing.id]
manager = create_handoff_manager(agents=[triage, billing])
result = asyncio.run(manager.execute_handoff(
    source_agent=triage, target_agent_id=billing.id, reason=HandoffReason.ESCALATION,
    task="Customer reports a duplicate charge on ord-4821.", findings={"order": "ord-4821"},
))
print(result.success, result.output, len(manager.history))
```

## StateGraph

Use for cycles, conditional routing, `Send` fan-out, human interrupts and checkpoints.

| Call | Notes |
| --- | --- |
| `StateGraph(name="", state_schema=None, config=GraphConfig(...))` | `GraphConfig(parallel=True, allow_cycles=False, max_iterations=100, interrupt_before=[], interrupt_after=[], checkpointer=None, thread_id=None, checkpoint_every_step=True, durability="sync", store=None, stream_mode=StreamMode.VALUES)`; `durability` is `sync`, `async` or `exit`, as on `Agent` |
| `add_node(id, fn, *, retry_policy=RetryPolicy(max_attempts=3, backoff_factor=2.0), cache_policy=CachePolicy(ttl_seconds=300), timeout_ms=None, condition=None, defer=False)` | `fn(state: dict)` returns a dict of updates, a `Command`, or `Send`s; sync functions run in a thread; a `StateGraph` as `fn` is a subgraph |
| `add_edge(source, target)`; `add_conditional_edges(source, router, targets=None, default=None)` | `START` and `END` are valid ends; `router(state)` returns a `targets` key, a node id, or `END`; pass `targets` so Mermaid draws the branches |
| `compile(checkpointer=, interrupt_before=, interrupt_after=, store=)`; `await graph.execute(inputs)` | `compile` configures and returns the same graph; `execute` returns `GraphResult` (`final_state`, `node_results`, `execution_order`, `iterations`, `interrupt`, `is_interrupted`) |
| `graph.run_sync(inputs)`, `graph.invoke(inputs)`, `await graph.ainvoke(inputs)` | return `final_state`; the sync forms raise inside a running event loop |
| `graph.stream(inputs, mode=StreamMode.X)`; `graph.get_mermaid()`, `draw_mermaid(direction="TD")`, `draw_ascii()` | `stream` yields `StreamEvent(node_id, data, mode)` as nodes finish; the others render the topology |

State is a dict; a node receives the whole state and its updates merge through reducers (`locus.core.reducers`). Cycles
are refused unless `allow_cycles=True`. An `Agent` is not callable: `async def plan(state): return {"plan": (await
planner.arun(state["prompt"])).message}`. The topology is data: `graph.nodes` is `dict[str, Node]` (`id`, `name`,
`executor`, `condition`, `retry_policy`, `cache_policy`, `timeout_ms`, `defer`), `graph.edges` is `list[Edge]` (`source`,
`target`) and `graph.conditional_edges` is `list[ConditionalEdge]` (`source_id`, `router`, `targets`, `default_target`);
`NodeResult.status` is a `NodeStatus` (`pending`, `running`, `completed`, `failed`, `skipped`, `interrupted`).
`create_graph(name="", description="", allow_cycles=False)` is a `StateGraph` with that `GraphConfig`; `Graph` is the
older DAG-only subclass, kept for existing code.

```python
from locus.multiagent import END, START, GraphConfig, StateGraph

def draft(state: dict) -> dict:
    revisions = state.get("revisions", 0) + 1
    return {"draft": f"v{revisions} for {state['prompt']}", "revisions": revisions}

def review(state: dict) -> dict:
    return {"approved": state["revisions"] >= 2}

graph = StateGraph(name="review-loop", config=GraphConfig(allow_cycles=True, max_iterations=10))
graph.add_node("draft", draft)
graph.add_node("review", review)
graph.add_edge(START, "draft")
graph.add_edge("draft", "review")
graph.add_conditional_edges("review", lambda s: "done" if s["approved"] else "revise", {"done": END, "revise": "draft"})
final = graph.run_sync({"prompt": "ticket t-8804"})
print(final["draft"], final["revisions"])
print(graph.get_mermaid())
```

Check: `final["revisions"]` is `2`; the Mermaid text lists `draft`, `review` and both branches.

- `Send` (`locus.core.send`): a node returns `[Send(node="score", payload={"ticket": t}), ...]`; targets run in
  parallel with the state plus their payload, need no incoming edge, and each result lands in state under its
  `send_id`; control then follows the node's own edge to the reducer node.
- `Command` (`locus.core.command`): return `Command(goto="sign_off", update={...})` to override an edge;
  `graph.execute(Command(resume=value))` resumes a run paused by `interrupt(payload)` (`locus.core.interrupt`,
  `GraphResult.is_interrupted` is `True`); persist the pause with `GraphConfig(checkpointer=..., thread_id=...)`.
- `async for event in graph.stream(inputs, mode=StreamMode.UPDATES)`; modes `VALUES` (state after each node, final
  state last), `UPDATES` (the node's output), `NODES` (`NodeResult`), `DEBUG`, `CUSTOM` (what `emit_custom(data,
  node_id=None)` from `locus.multiagent` pushes; a no-op under `execute()`). Breaking out cancels the run.

## Functional API

Use for asyncio glue you would otherwise write by hand. `@task(name=None, retry_attempts=1, cache=False)` marks a
coroutine (`async def summarize(doc): return (await agent.arun(doc)).message`); `@entrypoint(name=None)` marks the
workflow (`async def run_all(docs): return await asyncio.gather(*(summarize(d) for d in docs))`), which returns its raw
value; `run_all.get_result()` is an `EntrypointResult` (`value`, `tasks`, `duration_ms`, `error`) with one `TaskResult`
per task call. Use `await agent.arun(...)` inside tasks so `asyncio.gather` overlaps model calls.

## Cognitive router

Use when the model must not choose the topology. The model fills one typed `GoalFrame` (`primary_goal: TaskType`,
`domain`, `complexity`, `risk`, `requires_tools`, `required_capabilities`, `approval_required`); the rest is deterministic.

| Piece | Use |
| --- | --- |
| `ProtocolRegistry().register_many(builtin_protocols())` | ids `direct_response`, `plan_execute_validate`, `specialist_fanout`, `debate`, `codegen_test_validate`, `approval_gated_execution`, `a2a_delegate`, `handoff_chain`; `registry.select(frame, available_capabilities=set)` |
| `PolicyGate(max_risk=Risk.HIGH, require_approval_above=Risk.MEDIUM, denied_protocols=None)` | `gate.check(frame, protocol) -> PolicyVerdict(allow, require_approval, reason)` |
| `CapabilityIndex(tool_registry).annotate(cap_id, tool_name=, description=, domain=, risk=Risk.LOW)` | binds capability ids to tools |
| `CognitiveCompiler(protocols=, capabilities=, policy=, model=, hooks=None, on_approval=None)` | `compiler.explain(frame, goal="")` is model-free; `await compiler.compile(frame)` builds a `Runnable`; `hooks=` governs every agent a builder emits; a held frame is denied without `on_approval` |
| `Router(extractor=Agent(model=..., output_schema=GoalFrame), compiler=)` or `Router(classifier=, compiler=)` with any `RequestClassifier` | `await router.dispatch(text) -> RunnableResult(text, parsed, raw, protocol_id, frame)`; `await router.explain(text)` runs nothing; a `Complexity.LOW` frame compiles to `direct_response` before the goal gate |

```python
from locus.router import (CapabilityIndex, CognitiveCompiler, Complexity, GoalFrame, PolicyGate,
                          ProtocolRegistry, Risk, TaskType, builtin_protocols)
from locus.tools import tool
from locus.tools.registry import create_registry

@tool
def search_runbooks(query: str) -> str:
    """Search the operations runbooks."""
    return f"runbook hit for {query}"

capabilities = CapabilityIndex(create_registry(search_runbooks))
capabilities.annotate("runbook_search", tool_name="search_runbooks", description="Runbooks.", domain="ops")
protocols = ProtocolRegistry()
protocols.register_many(builtin_protocols())
compiler = CognitiveCompiler(protocols=protocols, capabilities=capabilities, policy=PolicyGate(),
                             model="oci:openai.gpt-5.5")
frame = GoalFrame(primary_goal=TaskType.REMEDIATE, domain="ops", complexity=Complexity.MEDIUM,
                  risk=Risk.HIGH, requires_tools=True, required_capabilities=["runbook_search"])
explanation = compiler.explain(frame, goal="Roll back deploy-77 on checkout.")
print(explanation.selected_protocol, explanation.requires_approval)
```

Check: a `HIGH` risk frame selects `approval_gated_execution` with `requires_approval` `True`.

## A2A

Use when the peer is another process or framework. `A2AServer(agent, name, description, skills=[AgentSkill(id=, name=,
description=, tags=[])], url, provider=None, version="0.1.0", api_key=None, allow_unauthenticated=False, *,
api_keys=None, approvals=None, decision_handler=None, max_tasks=1000)` serves the
card at `/.well-known/agent-card.json` and JSON-RPC at `POST /`; `server.run(host="127.0.0.1", port=8001)` needs
`uvicorn` and refuses a non-loopback host without `api_key` or `LOCUS_A2A_API_KEY`; set `url` to the public URL.

A server with no key answers callers on its own machine only, also when your own uvicorn serves `server.app`: a
request from another address, or one whose `Host` or `Origin` is not a loopback name, gets 403. Pass
`allow_unauthenticated=True` only behind a proxy that authenticates callers. `api_keys={key: "principal-name"}` gives
each peer a key of its own: a task belongs to the principal that created it, and another principal's task id is
answered `TaskNotFound`. The single `api_key` is one principal. The task store keeps `max_tasks` tasks, dropping the
oldest finished one to make room.

The server runs the agent without a `thread_id`: `contextId` groups tasks but carries no conversation memory.
Check: `sorted(route.path for route in server.app.routes)` includes `/`, `/.well-known/agent-card.json` and
`/a2a/invoke` (needs the `server` extra); `A2AServer` also accepts a `GraphRunnable`.

`A2AClient(url, api_key=None, timeout=None, protocol_version=A2A_V1_PROTOCOL_VERSION)`: `await client.get_agent_card()`;
`await client.send_message(Message(role="user", parts=[TextPart(text=...)], messageId="m-1"))` returns a `Task` whose
reply is `task.artifacts[-1].parts[0].text`; `send_message_streaming`, `get_task`, `list_tasks`, `cancel_task`; `await
client.invoke(prompt)` is the flat legacy call; `client.as_tool(name=, description=)` wraps the remote agent as a local
tool.

A `FilePart` carries `FileWithBytes(bytes=<base64>)` or `FileWithUri(uri=...)`; `send_message_streaming(message)`
yields the JSON-RPC stream events as dicts, which on the server side are the task's `TaskStatusUpdateEvent`
transitions and the final `TaskArtifactUpdateEvent`.

A run that pauses for a person (`ask_user`, or a hold from `gate_tool(on_refusal="interrupt")`) surfaces as the task
state `input-required` with the question as the status message. For a question, the peer's next message on the task
is the answer and resumes the run.

A hold is decided by someone other than the caller that asked for the work. A reply decides one only on a server
built with `approvals=store` and `decision_handler=fn`, and only from an authenticated caller other than the one that
started the task. `fn(decision)` receives an `A2ADecision` (`principal`, `verdict` of `"approved"` or `"denied"` from
the reply's first word, `approval_id`, `task_id`, `context_id`, `tool`, `arguments`, `requested_by`, `reason`,
`note`), checks that `decision.principal` may decide and records the verdict, for example
`store.decide(decision.approval_id, decision.verdict, by=decision.principal)`; raising refuses the reply and the task
stays paused. `A2ADecisionHandler` is the type of `fn`, which may be `async`. `metadata.decidedBy` on a reply is free
text: it arrives as `decision.note` and is never the decider. Without a handler a reply decides nothing: decide the
hold in the approval store (`locus approvals approve`), then a reply from the task's caller continues the run.

### Bindings and transports

The same handlers serve every binding the specification defines; the card's `supportedInterfaces` lists what is on.

| Binding | Server side | Client transport |
| --- | --- | --- |
| `JSONRPC` | `POST /`; on by default | `JsonRpcClientTransport` |
| `HTTP+JSON` | `POST /message:send`, `GET /tasks/{id}`, `POST /tasks/{id}:cancel`, the push-config resources, server-sent events for `message:stream` and `tasks/{id}:subscribe`, on the same app; on by default | `HttpJsonClientTransport` |
| `GRPC` | `lf.a2a.v1.A2AService`, added by `grpc_port=` or `grpc_url=`; needs `locus-sdk[a2a-grpc]` | `GrpcClientTransport` (`grpc://`, `grpcs://` or `host:port`) |

- Server: `A2AServer(transports=("JSONRPC", "HTTP+JSON"), grpc_port=None, grpc_url=None, public_card=False)`;
  `public_card=True` serves the card without the bearer token. `server.run()` serves HTTP and gRPC together when
  `grpc_port` is set; `A2AGrpcService(server).add_to_server(grpc_server)` binds the service to a gRPC server of yours.
- Client: `await A2AClient.connect(url, prefer=[...])` or `A2AClient.from_card(card)` picks a binding from the card
  and moves to the next one when an interface is unreachable (default order `JSONRPC`, `HTTP+JSON`, `GRPC`). The
  constructor speaks one binding, JSON-RPC or the one `binding=` names. `client.binding` is the one in use.
- Errors: `A2ATransportUnavailableError` when no interface answers, `A2AClientError` for a reply the peer refused;
  the gRPC binding without its extra raises an `ImportError` that names it.
- Each transport is a `ClientTransport` (`locus.a2a.transports`: `binding`, `url`, `call(method, params)`,
  `stream(method, params)`, `aclose()`); subclass it to carry A2A over another wire.

Offline, a client reaches a server in the same process over ASGI: build
`http = httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url=url)` and call
`await A2AClient.connect(url, prefer=["http+json", "jsonrpc"], http_client=http)`. `client.binding` is then
`HTTP+JSON` and `send_message` returns the completed task.

### Push notifications

`A2AServer(push_notifications=PushNotificationSettings(...))` delivers every status and artifact change to the
webhooks a task registers (in `SendMessage`'s configuration or with the `*TaskPushNotificationConfig` methods), with
retries and a URL policy: only an address on the public internet is accepted, it is checked again before each
delivery, the notification goes to the address that was checked, and a redirect is not followed.
`allow_private_urls=True` turns the check off for a receiver on the same machine or network. A task takes at most
`max_configs_per_task` webhooks (10), `authentication.scheme` must be one of `auth_schemes` (`Bearer`, `Basic`), and
the config methods answer without the `token` and the `authentication.credentials`. `PushNotificationSigner` signs each
body (Ed25519) and publishes the key at `/.well-known/jwks.json`; `send_message(..., push_notification_config=...,
blocking=False)` returns the task at once.

`PushNotificationReceiver` is the client-side webhook that checks the token and the signature. `await
receiver.verify(headers, body)` raises `PushVerificationError` for a wrong token, a body that names no task, a
missing, failing or expired signature, an unknown signing key, or a signature issued for another task;
`receiver.app` answers 401 to such a delivery and 202 to one it accepts.

### The card command

`locus a2a card AGENT` writes a v1.0 card from the agent's tools, skills and transports (`card_from_agent()` /
`write_card()` in code).

| Flag | Meaning |
| --- | --- |
| `--url`, `--name`, `--description`, `--version`, `--provider ORG`, `--docs-url URL` | card fields: public base URL (default `http://127.0.0.1:7421`), name (the agent's name), description (the system prompt's first line), agent version (`0.1.0`), publishing organisation, `documentationUrl` |
| `--transport jsonrpc` / `http+json` / `grpc`, `--grpc-port N`, `--grpc-url ADDR` | bindings to advertise (repeat the flag; default `jsonrpc` and `http+json`); `grpc` without one of the two gRPC flags exits `2` |
| `-o FILE`, `--output FILE` | write the card to a file; without it the card goes to stdout |
| `--serve`, `--host`, `--port`, `--api-key-file FILE`, `--api-key` | run the A2A server with this card (default `127.0.0.1:7421`); give the bearer key through `LOCUS_A2A_API_KEY` or `--api-key-file`, since `--api-key` puts it on the command line where the process list shows it |
| `--push`, `--allow-private-push` | advertise push notifications and, with `--serve`, deliver them; the second lets `--serve --push` deliver to loopback and private addresses |

## DeepAgent

Use for research that must end in a typed row. `create_deepagent(*, model, tools, system_prompt, output_schema=None,
submit_tool="submit_research", min_confidence=0.8, max_iterations=40, reflexion=True, grounding=True,
checkpointer=None, enable_filesystem=False, enable_todos=False, memory_files=None, subagents=None, datastores=None)`
returns a plain `Agent`: the loop ends when the model calls `submit_tool`, and `result.parsed` is the validated
`output_schema`. `tools` must include that tool (`@tool def submit_research(report: Report) -> str`, its argument the
`output_schema` model) beside the research tools.

`create_research_workflow(*, model, tools, output_schema=None, grounding_threshold=0.65, max_replans=2,
max_regenerations=1, causal_inference=True, checkpointer=None, datastores=None)` returns a `StateGraph` (execute,
optional causal inference, summarize, grounding evaluation, then regenerate or replan below the threshold). Run `await
workflow.execute({"prompt": ...})` and read `result.final_state["structured_output"]`, `["grounding_score"]`,
`["replan_count"]` (`KEY_STRUCTURED_OUTPUT`, `KEY_GROUNDING_SCORE`, `KEY_REPLAN_COUNT`).

## Composition and production notes

A graph node may await `orchestrator.execute`, `swarm.execute`, `pipeline.run` or a graph; `Orchestrator.execute` and
`Swarm.execute` catch their errors and return `success=False`, so raise inside the node when a `retry_policy` should
fire. `Agent(model=..., output_schema=MyModel)` gives a typed `result.parsed`. Side-effecting tools in any shape go
behind `locus.control.gate_tool(tool, policy=, action=, trail=AuditTrail())` (hash-chained, verifiable trail);
`@tool(idempotent=True)` dedupes identical calls within a run; checkpoint with `Agent(checkpointer=...)` or
`GraphConfig(checkpointer=, thread_id=)`.

## The coding harness

`locus.harness` is the toolset a coding agent uses, written once against `WorkspaceBackend`. Tool names (`ALL_TOOLS`):
`read`, `ls`, `glob`, `grep`, `edit`, `multi_edit`, `write`, `apply_patch`, `notebook_edit`, `bash`, `bash_output`,
`kill_shell`, `write_stdin`, `todo_write`, `todo_read`, `fetch_tool_result`. `DEFAULT_TOOLS` is everything but
`apply_patch` and `fetch_tool_result`; `PATCH_TOOLS` swaps `edit`, `multi_edit`, `write` for `apply_patch`
(`locus.models.profiles.profile_for(model).edit_format` says which a model wants).

Shell tools are dropped from the default set, and refused by name, on a backend with no shell. `fetch_tool_result(key,
offset=0, limit=...)` pages through a command output stored whole; `build_harness` adds it to the default set only
when `HarnessConfig(result_store=...)` is set. `build_harness(backend, *, tools=None, wrap=None, config=None) ->
Harness`:

| Attribute | Meaning |
| --- | --- |
| `harness.tools` | the built, wrapped tools for `Agent(tools=...)` |
| `harness.specs` | each tool's `ActionSpec` by name; `spec(tool_name, kwargs)` returns the `Action` a policy judges |
| `harness.prompt_fragment` | workspace root, host-shell warning, read-before-edit rule, shell timeouts; append to the system prompt |
| `harness.context` | `HarnessContext(backend, config, ledger, todos)` shared by the tools |
| `harness.preview(name, arguments)` | the diff a `write` / `edit` / `multi_edit` / `apply_patch` / `notebook_edit` call would make, or its refusal; `None` otherwise |
| `harness.tool(name)`, `harness.gated`, `harness.backend` | one built tool; whether `wrap` was applied; the backend |

`HarnessConfig` (frozen dataclass): `require_read=True`, `bash_timeout=120`, `bash_max_timeout=600`,
`on_timeout="background"` or `"kill"`, `output_chars=30_000`, `output_head_chars=8_000`, `vision=False`,
`result_store=None`, `on_exec=None`, `on_change=None`, `environment="unknown"`; `on_exec` receives each `ExecRecord`,
`on_change` each `FileChange` (`path`, `shown`, `before`, `after`, `action`). `context.ledger` is the `ReadLedger`
(`require_read=True`) that refuses a change to a file not read in this session, or changed since it was read.

### The single gate

Tool bodies never gate. `wrap(tool, spec)` is applied to every tool and is the one place a policy goes; `wrap=None`
leaves the tools ungated and `build_harness` warns when that leaves a host shell open. The default `ControlPolicy()`
holds every call (`require_verification_score=0.8` with no verdict supplied): pass `verdict=` to `gate_tool` or set
`require_verification_score=0.0` and decide by labels. Add `trail=AuditTrail()` to record decisions and `approval=` to
hand holds to an approval store.

```python
import asyncio

from locus.control import ControlPolicy, gate_tool
from locus.harness import MemoryBackend, action_spec, build_harness

print([tool.name for tool in build_harness(MemoryBackend()).tools])
bash = action_spec("bash", environment="dev")
print(bash("bash", {"command": "ls -la src"}).kind, sorted(bash("bash", {"command": "pytest -q"}).tags))
policy = ControlPolicy(require_verification_score=0.0, require_human_for=frozenset({"workspace.write"}))
harness = build_harness(MemoryBackend({"app.py": "print('hi')\n"}), tools=["read", "write"],
                        wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec))

async def main() -> None:
    print(await harness.tool("read").execute(path="app.py"))
    print(await harness.tool("write").execute(path="new.py", content="x = 1\n"))
    print(harness.preview("write", {"path": "new.py", "content": "x = 1\n"}))

asyncio.run(main())
```

Check: ten tools and no shell tools; `ls -la src` is `workspace.read`, `pytest -q` carries `bash` and `exec:check`; the
gated read returns the file; the write returns JSON with `"status": "held_for_approval"`; the preview is a unified diff.

### Labels

A policy matches `Action.labels()` = `{environment, kind, *tags}`; every harness action carries the tool name as a tag
and the path or command as `asset`.

| Kind | Tools |
| --- | --- |
| `workspace.read` | `read`, `ls`, `glob`, `grep`, `bash_output`, `todo_write`, `todo_read`, and a `bash` line made only of read-only programs |
| `workspace.write` | `write`, `edit`, `multi_edit`, `apply_patch`, `notebook_edit` |
| `workspace.exec` | every other `bash` line, `write_stdin`, `kill_shell` |
| `network` | reserved for web tools; a fetching shell line is `workspace.exec` tagged `exec:network` |

`classify_command(line) -> CommandClass` (`kind`, `tags`, `reasons`, `.never`; kinds are the constants `KIND_READ`,
`KIND_WRITE`, `KIND_EXEC`, `KIND_NETWORK`) reads the programs a shell line runs (behind `sudo`, `env`, `xargs`, `sh -c`, `$(...)`) and
tags it: `exec:destructive`, `exec:vcs-push`, `exec:force-push`, `exec:network`, `exec:remote-code`, `exec:shutdown`,
`exec:check` (tests, linters), `exec:never` (the never-allow floor), `exec:unparsed` (fails closed), `exec:stdin`,
`exec:background`; `rm -rf build` is `exec:destructive` + `exec:never`. Gate by label:
`ControlPolicy(require_verification_score=0.0, require_human_for={"workspace.exec"}, deny_for={"exec:never"})`.

### Plans and the patch format

A file-changing tool works the whole change out before it writes. `PLANNERS` (`locus.harness.tools`) maps `write`,
`edit`, `multi_edit`, `apply_patch` and `notebook_edit` to a function `(context, **arguments)` that returns a `Plan`
(`changes: list[FileChange]`, `report`, `preview`) or a string, the reason for the refusal. `harness.preview` shows
`plan.preview`; `context.commit(plan)` writes every change and puts the files back if one write fails.

`apply_patch(input=...)` takes the patch envelope GPT-family models are trained on. `*** Begin Patch` and
`*** End Patch` enclose file sections, each opened by one header:

| Header | Body |
| --- | --- |
| `*** Add File: path` | the new file, every line starting with `+` |
| `*** Update File: path`, optionally `*** Move to: path` | hunks: an `@@ anchor` line, then lines starting with a space (context), `-` (removed) or `+` (added); `*** End of File` pins a hunk to the end of the file |
| `*** Delete File: path` | none |

A patch is all or nothing: a hunk that does not match the file as it is now, or a write that fails, leaves every file
as it was, and the tool answers `patch not applied: ...`. `apply_patch` does not consult the read ledger; the match
against the current text is its check. `parse(text)` and `apply_hunks(path, body, hunks)` in
`locus.harness.tools.patch` raise `PatchError` (a `ValueError`) for a malformed patch or a hunk that does not fit.

### Backends

| Backend | Install | Where | Isolated | Shell |
| --- | --- | --- | --- | --- |
| `LocalBackend(root=".", env=None, base_env=None, label=...)` | core | the host, files confined to `root` | no (`UNISOLATED: host shell`) | yes |
| `MemoryBackend(files={path: text})` | core | a dict, root `/` | yes | no |
| `SessionBackend(session, root="/workspace", label="session", isolated=True, env=None)` | core | any sandbox through `SessionLike` | yes | over `exec` |
| `OCISandboxBackend.create(project_id, region=, profile=, auth_type=, expiration="PT1H", runtime=, shape=)`; `.connect(sandbox_id, region=, profile=)` | `locus-sdk[oci-sandbox]` | an OCI GenAI Sandbox, root `/workspace` | yes | yes |
| `OpenShellBackend.create(workspace="default", endpoint=, image=, providers=)`; `.connect(sandbox, workspace=, endpoint=)` | `locus-sdk[openshell]` | an OpenShell sandbox behind a gateway, root `/sandbox` | yes | yes |
| `SSHSandboxBackend.connect(host, port=22, username=, key_filename=, host_key=, known_hosts="strict", via=SSHJump(...), root=)` | `locus-sdk[ssh]` | any host that runs `sshd` | yes; no for a loopback host | yes |
| `OCIContainerInstanceBackend.create(compartment_id, subnet_id, image=, ocpus=1.0, memory_gb=2.0, bastion_id=, public_ip=False, region=, profile=, auth_type=)`; `.connect(instance_id, ...)` | `locus-sdk[oci-container]` | an OCI Container Instance in your subnet, worked over SSH, root `/workspace` | yes | yes |
| `E2BBackend.create(template=None, lifetime_s=600, api_key=None)`; `.connect(sandbox_id)` | `locus-sdk[e2b]` | an E2B sandbox, root `/home/user` | yes | yes |
| `DaytonaBackend.create(snapshot=None, image=None, language=None, lifetime_minutes=60, api_key=, api_url=, target=)`; `.connect(sandbox_id)` | `locus-sdk[daytona]` | a Daytona sandbox, root the sandbox's work directory | yes | yes |

`SessionLike` is three methods: `exec(command, *, timeout) -> (exit_code or None, output)`, `upload_file(path, data)`,
`download_file(path) -> bytes`; everything else is a POSIX script run over `exec`. `create()` owns the sandbox and
`close()` deletes it (call it in a `finally`); `connect()` never deletes.

OCI: `auth_type` is `api_key`, `security_token`, `instance_principal` or `resource_principal`; `profile` names an
`~/.oci/config` entry; `expiration` is an ISO 8601 duration up to 48 hours; `backend.extend("PT30M")`. OpenShell:
without `endpoint` the client comes from the active gateway configuration; `providers=` attaches credentials the
sandbox sees only as placeholders. With a client of your own, `OCISandboxBackend(client, sandbox_id, region=,
owns_sandbox=False)` and `OpenShellBackend(client, sandbox, workspace=)` wrap it in the `SessionLike` adapters they
build internally, `OCISandboxSession` and `OpenShellSession`.

SSH: the host needs `sshd`, `sh`, coreutils or busybox, `find`, `grep` and `awk`; files move over SFTP, or `cat` over
`exec` without it. A command is stopped on the host at its deadline (exit status `124`). The host key must be in
`known_hosts`, or pinned with `host_key=`, or accepted for the session with `known_hosts="accept-unknown"`; the user's
`known_hosts` is never written. `via=SSHJump(host, ...)` goes through a jump host, and a failure there raises
`SSHJumpError` (`host`, `cause`, `authenticated`). `SSHSession` is the `SessionLike` adapter underneath.

OCI Container Instances: the service has no command API, so `create()` generates an SSH key in memory, starts the
instance from an image that has `sshd` or can install it (the subnet then needs egress), reads the host keys the
container prints to its log and connects with them pinned: to the instance's IP, or through an OCI Bastion with
`bastion_id=` for a private subnet. `stop()` and `start()` restart the instance and lose its filesystem; `close()`
deletes the bastion session and the instance. `auth_type` takes the OCI sandbox backend's values.

E2B and Daytona: the key comes from `api_key=` or `E2B_API_KEY` / `DAYTONA_API_KEY` (`DAYTONA_API_URL` and
`DAYTONA_TARGET` set the API URL and region); `close()` removes a sandbox the backend created, and `lifetime_s` /
`lifetime_minutes` is the service-side backstop for one a crashed process leaves behind. A Daytona sandbox keeps its
files across `stop()` and `start()`. `E2BSession(sandbox)` and `DaytonaSession(sandbox)` adapt a sandbox object from
those SDKs to `SessionLike`.

The `WorkspaceBackend` surface: `capabilities` is a `BackendCapabilities` (`isolated`, `label`, `has_rg`, `root`,
`can_exec`); `stat(path)` returns a `FileStat` (`size`, `mtime`, `sha256`, `is_dir`), `read_lines(path, offset=,
limit=)` a `LineWindow` (`lines`, `total`, `first`); `ls`, `glob` and `grep` skip `SKIP_DIRS` (`.git`, `node_modules`,
`.venv`, `dist`, `build`, ...); file errors raise `BackendError` (`code` in `file_not_found`, `permission_denied`,
`is_directory`, `invalid_path`).

`exec(command, *, timeout, env=None, cwd=None, on_output=None)` returns an `ExecResult` (`exit_code`, `output` bytes,
`truncated`, `timed_out`, `duration_s`), or raises `ExecUnsupportedError` where there is no shell; the `*_background`
methods return a `JobStatus` (`handle`, `command`, `running`, `exit_code`, `elapsed_s`) or, for
`read_background(handle, since=0)`, a `JobOutput` (`status`, `data`, `offset`, `lost`); a bad handle raises
`JobError`.

### The sandbox layer

Every backend in the table is also a `SandboxBackend`: the `WorkspaceBackend` surface plus a lifecycle, declared
limits and exec hooks, so code that provisions, pools or audits workspaces is written once.

| Member | Meaning |
| --- | --- |
| `backend.state` | a `LifecycleState`: `starting`, `running`, `stopped` (the sandbox is kept, its compute released) or `closed` (destroyed, or detached when the backend did not create it) |
| `backend.limits` | `ResourceLimits(cpus=None, memory_mb=None, disk_mb=None, max_exec_s=None, max_output_bytes=None)`; `None` is unbounded or unknown. Every `exec` timeout is clamped to `max_exec_s`; the other fields state what the sandbox was given |
| `start()`, `stop()`, `close()` | idempotent; `start()` on a closed sandbox raises `RuntimeError`; what survives a stop is the backend's to say |
| `add_exec_hook(hook)` | an `ExecHook` receives the `ExecRecord` of every command after it ran; the call returns a function that removes the hook. A hook that raises is logged and skipped |

A backend of your own lists `SandboxMixin` before its other bases and overrides `_start()`, `_stop()` and
`_destroy()`; its `exec` calls `self._record(command, result)` for the hooks and `self._bounded(timeout)` for the
limit. Wrapping a `SessionLike` in `SessionBackend` gets all of that for three methods.

`SandboxSpec(backend="local", root=None, env={}, limits=ResourceLimits(), warm_pool=WarmPoolHint(), options={})` names
a sandbox as data; `SandboxSpec.from_mapping(parsed_yaml)` refuses an unknown key. `open_sandbox(spec)` builds the
backend, applies `spec.limits` and returns it running; it raises `ValueError` for an unknown name or a missing
option, and an `ImportError` naming the extra when the backend's package is absent. This `SandboxSpec` is not
`locus.tools.SandboxSpec`, the per-tool configuration behind `@tool(sandbox=...)`.

| `backend=` | Opens | `options` |
| --- | --- | --- |
| `local`, `memory` | `LocalBackend(root)`, `MemoryBackend` | `LocalBackend` keywords; `files` |
| `ssh` | `SSHSandboxBackend.connect` | `host` (required), then `connect` keywords |
| `oci-container` | `OCIContainerInstanceBackend` | `compartment_id` and `subnet_id` to create, or `instance_id` to connect; `limits.cpus` and `limits.memory_mb` set `ocpus` and `memory_gb` |
| `oci-sandbox` | `OCISandboxBackend` | `project_id` to create, or `sandbox_id` to connect; `warm_pool.name` becomes `warmpool_name` |
| `openshell`, `e2b`, `daytona` | `OpenShellBackend`, `E2BBackend`, `DaytonaBackend` | none required; `sandbox` (OpenShell) or `sandbox_id` to connect |

- `register_backend(name, factory)` adds a name or overrides a built-in; `factory(spec)` returns an open backend.
  `registered_backends()` lists every accepted name.
- `WarmPoolHint(name=None, ready=0)`: `name` is a pool the service keeps, `ready` how many sandboxes a `SandboxPool`
  keeps created on this side. `open_pool(spec)` returns that pool; `SandboxPool(factory, ready=1)` takes any factory.
- `pool.acquire(timeout=None)` hands one sandbox over and starts its replacement; `pool.release(backend)` closes it,
  never reuses it; `pool.close()` closes what is held. With `ready=0` the pool creates inline on `acquire`.
- `assert_backend_conformance(factory)` in `locus.harness.testing` runs the protocol checks against one fresh
  backend, closes it and raises an `AssertionError` listing the failures; it returns a `ConformanceReport` (`passed`,
  `failed`, `skipped`, `ok`, `summary()`). Run it on a backend of your own, and on a hosted one in your own account
  before depending on it.

```python
from locus.harness import (MemoryBackend, ResourceLimits, SandboxSpec, WarmPoolHint, open_pool, open_sandbox,
                           register_backend, registered_backends)
from locus.harness.testing import assert_backend_conformance

spec = SandboxSpec(backend="memory", options={"files": {"app.py": "print('hi')\n"}},
                   limits=ResourceLimits(max_exec_s=300), warm_pool=WarmPoolHint(ready=1))
backend = open_sandbox(spec)
print(backend.state, backend.limits.max_exec_s)

pool = open_pool(spec)                    # keeps spec.warm_pool.ready sandboxes created
leased = pool.acquire(timeout=10)
print(leased.read_bytes("app.py"))
pool.release(leased)                      # closed, never handed out again
pool.close()

register_backend("scratch", lambda spec: MemoryBackend(spec.options.get("files")))
report = assert_backend_conformance(lambda: open_sandbox(SandboxSpec(backend="scratch")))
print("scratch" in registered_backends(), leased.state, report.ok, report.failed)
```

Prints `running 300`, `b"print('hi')\n"` and `True closed True []`. On a backend with no shell the conformance kit
skips the shell checks (`report.skipped` says why) and does not fail them.

### Evidence and the box runner

Every command produces an `ExecRecord` (`command_sha256`, `exit_code`, `duration_s`, `timed_out`, `output_sha256`,
`output_bytes`, `truncated`, `backend_label`, `background`): digests, never text, emitted as `harness.exec`
(`EV_HARNESS_EXEC`) inside a `run_context` and handed to `HarnessConfig(on_exec=callback)`.

`python -m locus.runner` (also `locus-runner`) is one agent's loop inside an OpenShell sandbox, started by a Locus
gateway: it reads `LOCUS_ADMIT_URL`, `LOCUS_ADMIT_TOKEN`, `LOCUS_RUN_ID`, asks the gateway for `start`, `resume` or
`stop`, fetches the run manifest, builds the agent, streams events and reports the result; commands never inherit the
token or credential placeholders. Exit codes: `0` done, parked on a person, or told to stop; `2` refused (the manifest
asks for a tool, provider or credential the runner lacks); `1` error.

## AgentServer

`AgentServer(agent, title=..., description=..., api_key=None, allow_unauthenticated=False, *, stream_tokens=True,
metadata_resolver=None, decision_handler=None, run_registry=None)` needs `locus-sdk[server]`. `server.app` is the
FastAPI application (`app = server.app` at module scope serves under `uvicorn server:app`);
`server.run(host="127.0.0.1", port=8000, **uvicorn_kwargs)` refuses a non-loopback host without `api_key` or
`LOCUS_SERVER_API_KEY`. Serving `server.app` yourself skips that bind check, and a server with no key then answers
callers on its own machine only: a request from another address, or one whose `Host` or `Origin` is not a loopback
name, gets 403, and the `/runs/live` socket is closed before it is accepted; `/health` is always answered. Set the key
for anything beyond your own machine, a container with a published port included. `allow_unauthenticated=True` lifts
both checks; pass it only behind a proxy that authenticates callers.

With a key, every route but `/health` needs `Authorization: Bearer <key>`, and thread ids are prefixed with a
principal derived from it (one key, one namespace, not per-tenant isolation). `/stream` is POST: browsers use `fetch`
with a stream reader, not `EventSource`. A graph is served as `agent=GraphRunnable(graph, input_key="prompt",
output_key="answer")`; `/resume` and `/threads` do not apply to it.

| Route | Body | Returns |
| --- | --- | --- |
| `POST /invoke` | `{"prompt", "thread_id"?, "metadata"?}` | `InvokeResponse`: `message`, `success`, `stop_reason`, `iterations`, `tool_calls`, `duration_ms` |
| `POST /stream` | same | SSE `data: {json}` frames with `type` in `think`, `tool_start`, `tool_complete`, `model_chunk`, `interrupt`, `done`, `error`; then `data: [DONE]` |
| `POST /resume` | `{"thread_id", "response"?, "decision"?, "perform_dangling"?}` | SSE of the continued thread; 409 while an approval is undecided, 404 for an unknown thread |
| `GET` / `DELETE /threads/{tid}` | | thread state from the checkpointer (`source: "checkpointer"`) or the registry (`"registry"`), plus the thread's `runs`; `DELETE` also forgets its finished runs |
| `GET /health` | | 200 |
| `POST /threads` | `{"thread_id"?, "metadata"?}` | 201 with the thread; 409 if the id exists. Optional: a run on an unseen thread id creates it |
| `POST /threads/{tid}/runs` | `{"prompt"}` or `{"resume": {"response", "decision", "perform_dangling"}}`, `metadata`? | 202 `{run_id, thread_id, status: "queued"}` at once; the agent runs in the background; 409 `run_in_progress` for a second run on the thread |
| `GET /runs/{rid}` | | `status` (`queued`, `running`, `completed`, `interrupted`, `cancelled`, `failed`), `event_count`, `message`, `stop_reason`, `interrupt` |
| `GET /runs/{rid}/events` | header `Last-Event-ID`, query `protocol=locus` / `ag-ui` / `vercel-ai` | SSE with an `id:` line per event, resumable |
| `POST /runs/{rid}/cancel` | | `{"accepted": true}` in flight, `false` once finished |
| `WS /runs/live` | JSON messages | turns, approval answers, cancel, subscribe and every run's events on one socket |
| `POST /ag-ui` | an AG-UI `RunAgentInput`, sent as `application/json` (415 otherwise) | AG-UI events as SSE |
| `POST /vercel-ai` | a UI message request (`id`, `messages`), sent as `application/json` (415 otherwise) | a Vercel AI SDK UI message stream |

### Threads, runs and the resumable stream

`/invoke` and `/stream` hold the connection for the run; the thread and run resources start a turn with one request
and follow it with another. Each frame on `GET /runs/{rid}/events` is an `id: N` line (the event's sequence number,
from 1) and a `/stream`-shaped `data:` frame; a client sends the last id it saw back as `Last-Event-ID` and gets
exactly the events it missed, then the live tail, then `data: [DONE]`.

The registry is in memory and bounded: `RunRegistry(*, ttl_seconds=3600.0, max_runs=200, history_per_run=500,
cancel_grace_seconds=5.0, max_running=100, max_threads=10_000)`, passed as `AgentServer(run_registry=...)` and read as
`server.runs`; a resume past the retained window gets one `{"type": "replay_gap", "from": N, "to": M}` frame first, and
a forgotten run is a 404. With `max_running` runs still going, or `max_threads` threads kept, one more is refused with
429 until a run finishes or a thread is deleted. It is per process: sticky routing or one worker per replica; thread
state lives in the checkpointer.

`POST /runs/{rid}/cancel` calls `agent.cancel(thread_id=...)` so the loop finishes its step and checkpoints, then
cancels the task outright after `cancel_grace_seconds`.

`WS /runs/live` (bearer header, or `?token=` for a browser) takes JSON objects with a `type` and an optional `ref` the
server echoes: `run` (`prompt`, `thread_id`?, `metadata`), `resume` (`thread_id`, `response`, `decision`,
`perform_dangling`, `metadata`), `cancel` (`run_id`), `subscribe` (`run_id`, `after`), `ping`; it answers
`run_started`, one `event` frame per run event (`run_id`, `seq`, `event`), `run_finished` with the `status`,
`cancelled`, `pong`, or `error` with the HTTP route's `code` and `detail`. Voice frames are not carried.

`AGUIAdapter(*, thread_id, run_id)` and `VercelDataStreamAdapter(*, run_id)` (`locus.server`) turn the run's payloads
into AG-UI events (`RUN_STARTED`, `STATE_SNAPSHOT` / `STATE_DELTA`, `TEXT_MESSAGE_START` / `CONTENT` / `END`,
`TOOL_CALL_START` / `ARGS` / `END` / `RESULT`, `CUSTOM`, `RUN_FINISHED` / `RUN_ERROR`) or the
`x-vercel-ai-ui-message-stream: v1` parts (`start`, `text-*`, `reasoning-*`, `tool-input-*`, `tool-output-available`,
`data-*`, `finish`); each is a small state machine with `start()`, `feed(payload)` and `finish()`, and frame ids
derive from the run id and a counter, so a stream rebuilt from history on reconnect names the same messages.

The conservative readings: assistant text from token deltas when `stream_tokens=True`, else from `think`, never both;
tool arguments sent whole; a tool failure is a result whose content is `{"error": ...}`; an interrupt is a `CUSTOM` /
`data-locus-interrupt` frame followed by the run-finished frame, and the answer goes through `POST
/threads/{tid}/runs` with `resume`.

```python
import json

from fastapi.testclient import TestClient

from locus.agent import Agent
from locus.server import AgentServer, RunRegistry
from locus.testing import ScriptedModel, text, tool_call
from locus.tools import tool

@tool
def lookup_order(order_id: str) -> str:
    """Return an order's status."""
    return "delivered"

model = ScriptedModel([tool_call("lookup_order", order_id="ord-4821"), text("ord-4821 was delivered.")])
agent = Agent(model=model, tools=[lookup_order], reflexion=False, grounding=False)
server = AgentServer(agent=agent, allow_unauthenticated=True,
                     run_registry=RunRegistry(history_per_run=500, max_runs=200, ttl_seconds=3600))

def frames(body):
    return [line for line in body.splitlines() if line.startswith(("id:", "data:"))]

with TestClient(server.app) as client:
    run = client.post("/threads/t1/runs", json={"prompt": "Where is ord-4821?"}).json()
    print(run["status"])                                                        # queued
    live = frames(client.get(f"/runs/{run['run_id']}/events").text)            # follows the run to its end
    print(live[0], live[-1])                                                    # id: 1 data: [DONE]
    status = client.get(f"/runs/{run['run_id']}").json()
    print(status["status"], status["event_count"] == len(live) // 2, status["message"])
    resumed = frames(client.get(f"/runs/{run['run_id']}/events", headers={"Last-Event-ID": "2"}).text)
    print([f for f in resumed if f.startswith("id:")][:2], resumed[-1])         # ['id: 3', 'id: 4'] data: [DONE]
    agui = client.get(f"/runs/{run['run_id']}/events", params={"protocol": "ag-ui"}).text
    print([json.loads(f[5:])["type"] for f in frames(agui) if f.startswith("data: {")][:4])
    print(client.get("/threads/t1").json()["source"], client.post(f"/runs/{run['run_id']}/cancel").json()["accepted"])
```

Prints `queued`, `id: 1 data: [DONE]`, `completed True ord-4821 was delivered.`, `['id: 3', 'id: 4'] data: [DONE]` (the
reconnect replays from event 3), `['RUN_STARTED', 'STATE_SNAPSHOT', 'STATE_DELTA', 'TOOL_CALL_START']` and
`registry False` (no checkpointer, so the registry answered; the finished run could not be cancelled). `TestClient`
keeps one event loop alive across requests, which the background run needs; `examples/server_ui/` holds a resumable SSE
page and an AG-UI client.

### Request models, records and errors

The bodies are Pydantic models, importable for a typed client or a test.

| Model | Module | Fields |
| --- | --- | --- |
| `InvokeRequest` | `locus.server.app` | `prompt`, `thread_id=None`, `metadata={}`; the body of `/invoke` and `/stream` |
| `ResumeRequest` | `locus.server.app` | `thread_id`, `response=""`, `decision=None`, `perform_dangling=True`, `metadata={}` |
| `ThreadCreateRequest` | `locus.server.routes` | `thread_id=None`, `metadata={}` |
| `RunRequest` | `locus.server.routes` | `prompt=None`, `resume=None`, `metadata={}`; exactly one of `prompt` and `resume`, else 422 |
| `ResumePayload` | `locus.server.routes` | `response=""`, `decision=None`, `perform_dangling=True`; the value of `RunRequest.resume` |

`server.runs.get_thread(principal, thread_id)` and `get_run(principal, run_id)` return the registry's dataclasses
(`locus.server.runs`; the principal is `"anon"` without a key), each with `to_dict()`: `ThreadRecord` (`thread_id`,
`principal`, `created_at`, `metadata`, `run_ids`, `last_activity`) and `RunRecord` (`run_id`, `thread_id`, `kind` of
`run` or `resume`, `status`, `event_count`, `stop_reason`, `message`, `interrupt`, the timestamps; `finished`).

Errors carry a machine-readable `code` beside `detail`:

| Raised | HTTP | `code` |
| --- | --- | --- |
| `ThreadExistsError`, `RunExistsError`, `RunInProgressError` (all `RegistryError`) | 409, with `conflict_with` | `thread_exists`, `run_exists`, `run_in_progress` |
| `TooManyRunsError`, `TooManyThreadsError` (both `RegistryError`) | 429, with `limit` | `too_many_runs`, `too_many_threads` |
| `RouteError(status, code, detail, extra=None)` | 400, 404 or 409 | 400: `decisions_not_accepted` (no `decision_handler`), `bad_last_event_id`, and on the socket `unknown_type`, `bad_request`; 404: `cannot_resume` (the served object has no `resume`), `no_paused_run`, `not_found`; 409: `approval_pending` |

`StreamAdapter` (`locus.server.protocols`) is the protocol behind `?protocol=`: `media_type`, `headers`, and
`start()`, `feed(payload)`, `finish()`, each returning a list of frames. `LocusAdapter` is the pass-through for
`protocol=locus`; an unknown protocol name is a 400. `RouteContext` and `mount_run_routes(app, ctx)` are how
`AgentServer` wires these routes; build the server, not them.

## The locus command line

`AGENT` is `module:attr` or `path/to/file.py:attr`, naming an `Agent` or a zero-argument factory.

| Command | What it does |
| --- | --- |
| `locus run AGENT "prompt" [--thread ID]` | runs, printing `-> tool(args)` / `<- tool: result` and the final message; a pause prints the `resume` command |
| `locus resume AGENT --thread ID [--answer TEXT] [--perform]` | continues a paused thread; `--perform` re-issues a held call once approved |
| `locus approvals list [--json]`, `locus approvals show ID`, `locus approvals approve ID --by WHO [--reason R]`, `locus approvals reject ID --by WHO [--reason R]` | reads and decides holds. `--store SPEC [--authority MODULE:ATTR]` goes before the subcommand (`locus approvals --store SPEC list`); `SPEC` is a `FileApprovals` path, or `file://`, `postgresql://`, `redis://`, `oracle://`, `memory://` (default `LOCUS_APPROVALS_STORE`; `--by` defaults to `LOCUS_APPROVER`) |
| `locus policy lint FILE [--environments ...] [--kinds ...] [--format json]` | lints a policy file for gaps (exit 1 on a finding) |
| `locus policy explain FILE --action JSON [--spent-usd N] [--verification C] [--expect OUTCOME] [--format json]` | shows the decision path for one action; `--expect allow`, `require_human` or `deny` exits 1 on any other outcome |
| `locus eval run CASES --agent AGENT [--judge J] [--rubric FILE] [--repeats N] [--concurrency N] [--tags ...] [--report OUT] [--store S] [--suite NAME] [--baseline IN]` | runs a suite file against an agent and gates on the thresholds below; `--store` also files the report under `--suite` (default: the cases file stem) |
| `locus eval diff BASELINE CANDIDATE [--force] [--markdown]`, `locus eval summary REPORT [--markdown]` | diffs two saved reports (`--force` when the suite fingerprints differ); prints one report |
| `locus eval gate REPORT [--baseline IN] [--force] [--markdown]` | gates a build on a saved report (exit 1 when it fails) |
| `locus eval trend --suite NAME [--store S] [--last 10] [--fingerprint F] [--markdown]` | a suite's stored reports over time; the store defaults to `LOCUS_EVAL_STORE` |
| `locus audit verify FILE.jsonl [--key KEY_ID=PEM ...] [--head HASH] [--format json]` | verifies an exported audit trail; `--format json` prints the result as data for both outcomes |
| `locus serve AGENT [--host H] [--port P] [--api-key-file FILE] [--api-key K]` | `AgentServer` over the named agent, on `127.0.0.1:8000` by default; give the key through `LOCUS_SERVER_API_KEY` or `--api-key-file`, since `--api-key` puts it on the command line where the process list shows it |
| `locus mcp serve TARGET [--transport stdio] [--host H] [--port P] [--path /mcp] [--name N]` | serves tools over MCP. `TARGET` names an `Agent`, a factory, a `Tool` or a list of tools, or a module whose module-level tools are served; `--transport http` uses the host, port and path |
| `locus a2a card AGENT [--transport ...] [--output FILE] [--serve]` | writes, or serves, an A2A agent card; flags under "The card command" above |
| `locus deploy init [DIR]`, `locus deploy plan [DIR]`, `locus deploy apply [DIR]`, `locus deploy destroy [DIR]` | scaffolds and drives an OCI deployment of the agent server; see `locus deploy` below |
| `locus codex init [DIR] [--home]`, `locus codex path` | installs the bundled Codex skill in a project, or with `--home` for every project; prints where the bundled skill is |
| `locus codex run ["prompt"] [--exec] [--codex-profile NAME] [-- CODEX_ARGS]` | starts Codex with the skill; `--exec` is non-interactive, `--codex-profile` names a `~/.codex/<name>.config.toml` |

`locus eval run` and `locus eval gate` share the thresholds `--min-pass-rate` (default `1.0`, over graded cases),
`--min-avg-score`, `--max-not-graded` (default `0`), `--max-unstable` (with `--repeats`), and with `--baseline`
`--allow-regressions` and `--max-avg-score-drop`.

Exit codes: `0` success, `1` a check or decision failed, `2` usage error, `3` paused waiting for a person.

## Observability

`locus.observability`: `EventBus` (`get_event_bus()`), `StreamEvent(run_id, event_type, data, timestamp, event_id)`,
`run_context(run_id=None)`, `emit(event_type, **data)`, `emit_sync`, `EventBusHook(run_id=None)`; `current_run_id()`
reads the bound id (or `None`) from a tool or hook, `set_run_id(run_id)` pins it in a subprocess. Nothing publishes
outside an active `run_context`; inside one every `Agent.run` event is mirrored as `agent.*` (`agent.think`,
`agent.tool.started` / `.completed` paired by `span_id`, `agent.model.chunk` when tokens stream, `agent.interrupt`,
`agent.terminate`, then `agent.tokens.used` with `scope="run"` when the run was metered) and each shape emits its
`EV_*` constants from `locus.observability.emit` (`multiagent.orchestrator.*`, `multiagent.specialist.*`,
`multiagent.handoff.*`, `multiagent.graph.node.*`, `composition.*`, `deepagent.*`, `research.*`, `harness.exec`).

```python
import asyncio

from locus.agent import Agent, SequentialPipeline
from locus.observability import get_event_bus, run_context
from locus.testing import ScriptedModel

pipeline = SequentialPipeline(agents=[Agent(model=ScriptedModel(["a"])), Agent(model=ScriptedModel(["b"]))])

async def main() -> None:
    async with run_context() as rid:
        await pipeline.run("go")
        bus = get_event_bus()
        await bus.close_stream(rid)
        print(sorted({event.event_type async for event in bus.subscribe(rid)}))

asyncio.run(main())
```

Check: the set holds `composition.stage.started`, `composition.stage.completed`, `agent.think`, `agent.terminate`
and `agent.tokens.used`. `subscribe(run_id)` replays up to 500 retained events, then goes live, and ends only after
`close_stream(run_id)`; `subscribe_global()` is live only. The bus is in-process, bounded and lossy: a live feed, not
an audit log. For OTLP use `locus.hooks.builtin.TelemetryHook(service_name=...)` with the standard
`OTEL_EXPORTER_OTLP_ENDPOINT` variables.

### Typed events a run does not yield

`locus.core.events` defines more typed events than `Agent.run` yields. A run yields `ThinkEvent`, `ToolStartEvent`,
`ToolCompleteEvent`, `ModelChunkEvent` (with `stream_tokens=True`), `InterruptEvent`, `TerminateEvent` and, by
feature, others such as `ReflectEvent` and `GroundingEvent`. Nothing in the SDK yields the six below: subscribe to
the bus topic instead; the class is a typed shape for your own code and renderers.

| Typed event | Yielded by the SDK | Live source |
| --- | --- | --- |
| `ModelCompleteEvent` (`content`, `tool_calls`, `usage`, `stop_reason`) | no; the loop does not emit it | run totals arrive as `agent.tokens.used` (`scope="run"`); a stream that does carry one is mirrored as `agent.model.completed` and `agent.tokens.used` (`scope="call"`) |
| `SpecialistStartEvent`, `SpecialistCompleteEvent` | no | `multiagent.specialist.started` (`specialist_id`, `specialist_type`, `task_preview`) and `multiagent.specialist.completed` (the two ids, `success`, `confidence`, `duration_ms`, `output_preview`) |
| `OrchestratorDecisionEvent` | no | `multiagent.orchestrator.decision` (`decision`, `specialists_selected`, `reasoning`), beside `.routing`, `.specialists_invoked` and `.summary` |
| `CausalNodeEvent`, `CausalEdgeEvent` | no | the research workflow publishes `research.causal.built` (`node_count`, `hypothesis_preview`, `confidence`); `locus.streaming.console.ConsoleHandler` renders the two typed events when an application emits them |

### Traces: OpenTelemetry and OCI APM

`TelemetryHook(service_name="locus-agent", record_arguments=False, record_results=False, semconv=None, model=None,
provider_name=None, agent_name=None)` needs `locus-sdk[telemetry]` and writes to the global tracer and meter
providers. A run is an `invoke_agent <name>` span over `locus.iteration`, `chat <model>` and `execute_tool <tool>`
spans, in the OpenTelemetry GenAI conventions (`semconv="locus-legacy"` keeps the older `locus.*` names). Tool
arguments and results stay out of spans unless the two `record_*` flags are set.

The helpers live in three submodules of `locus.observability`: `exporters` (the first two rows), `propagation` (the
next two, no-ops without OpenTelemetry) and `semconv` (the last).

| Call | Use |
| --- | --- |
| `oci_apm(data_upload_endpoint=None, private_data_key=None, timeout=10.0)` | an `OCIAPMExport` for an OCI APM domain; the arguments default to `OCI_APM_DATA_UPLOAD_ENDPOINT` and `OCI_APM_PRIVATE_DATA_KEY`; `ValueError` when either is missing or the endpoint is not an `https` host. `span_exporter()`, `span_processor()`, `metric_exporter()`, `metric_reader()` serve a provider you build; `repr` hides the key |
| `oci_apm().install(service_name="locus-agent", resource_attributes=None, metrics=True, batch=True, force=False)` | sets, or joins, the global providers and returns an `OCIAPMInstallation`: `tracer_provider`, `meter_provider`, `added_to_existing_providers`, `force_flush()`, `shutdown()`, `register_atexit()` |
| `trace_scope(carrier)` | context manager: the W3C `traceparent` in `carrier` (request headers) becomes the parent of spans opened inside |
| `inject_trace_headers(headers=None)`; `current_traceparent()` | the headers plus `traceparent` / `tracestate` of the tool call in flight, else the current span, for an outbound HTTP request from a tool; the active `traceparent` string or `None` |
| `validate_spans(spans, require_usage=True)`; `assert_valid_spans(...)` | what breaks the GenAI conventions, as a list of strings; the second raises `AssertionError` with them. For a test over an in-memory exporter |

In a `locus deploy` deployment, `variables.apm_data_upload_endpoint` sets `OTEL_EXPORTER_OTLP_ENDPOINT` and
`OTEL_EXPORTER_OTLP_PROTOCOL`, and `variables.apm_data_key_secret_id` (the Vault secret of the private data key)
arrives as `LOCUS_APM_DATA_KEY_SECRET_OCID`: the entrypoint resolves it into `LOCUS_APM_DATA_KEY` and, when
`OTEL_EXPORTER_OTLP_HEADERS` is unset, into the APM authorization header.

```python
from locus.observability.exporters import oci_apm
from locus.observability.propagation import current_traceparent, inject_trace_headers, trace_scope

incoming = {"traceparent": "00-11111111111111111111111111111111-2222222222222222-01"}
with trace_scope(incoming):                # spans opened inside, and outbound calls, join the caller's trace
    print(current_traceparent() == incoming["traceparent"], inject_trace_headers({"accept": "application/json"}))

apm = oci_apm("https://example.apm-agt.eu-frankfurt-1.oci.oraclecloud.com", "example-private-data-key")
print(apm.traces_endpoint.endswith("/20200101/opentelemetry/private/v1/traces"), list(apm.headers))
```

Prints `True` with the headers plus the caller's `traceparent`, then `True ['Authorization']`. Nothing is sent:
`oci_apm` only builds the endpoints and the header; `apm.install(service_name=...)` starts exporting. In a test,
collect spans with OpenTelemetry's `InMemorySpanExporter` and call `assert_valid_spans(exporter.get_finished_spans())`.

## Deploy, durable execution, rogue-agent challenge

The deploy how-to ships one shape: a `server.py` that builds the `Agent`, wraps it in
`AgentServer(api_key=os.environ["LOCUS_SERVER_API_KEY"])`, exposes `app = server.app` at module scope and runs under
`uvicorn server:app --host 0.0.0.0 --port 8080`: in a container from the repository's multi-stage `Dockerfile`
(non-root, `HEALTHCHECK` on `/health`; derive an image that copies `server.py`), behind a serverless ASGI adapter, in a
Kubernetes `Deployment` with the provider credential in a Secret and a readiness probe on `/health`, or on a VM under
systemd.

Two secrets: the provider credential (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OLLAMA_BASE_URL`, an OCI profile
named by `OCI_PROFILE`, or on OCI infrastructure `model_kwargs={"auth_type": "instance_principal", "compartment_id":
...}`) and `LOCUS_SERVER_API_KEY` for callers; an empty key turns auth off. Disable proxy buffering for SSE.

### locus deploy

`locus deploy` writes that shape for OCI as a directory and runs Terraform and Docker over it. The machine that runs
it needs `locus-sdk[deploy]` (PyYAML), and `terraform` and `docker` on the path for anything but `--dry-run`.

```bash
locus deploy init deploy --target container-instances --name concierge --region eu-frankfurt-1 \
    --compartment-id ocid1.compartment.oc1..example --server-api-key-secret-id ocid1.vaultsecret.oc1..example
locus deploy plan deploy --dry-run     # print every command, run none
locus deploy apply deploy              # registry root, image build and push, target root, outputs
locus deploy destroy deploy            # target root first, then the registry
```

| `locus deploy init [DIR]` flag | Meaning |
| --- | --- |
| `--target` | `container-instances` (default), `oke` or `functions` |
| `--compartment-id`, `--region`, `--profile` | default to `OCI_COMPARTMENT_ID`, `OCI_REGION`, `OCI_PROFILE`; the first two are required |
| `--name`, `--app`, `--port`, `--tag`, `--architecture` | resource prefix (`locus-agent`); `MODULE:ATTR` of the ASGI app (`server:app`); `8080`; image tag (`0.1.0`); `amd64` or `arm64` |
| `--public-repository`, `--repository PATH` | create the OCIR repository public; or push to an existing repository and skip the registry root |
| `--server-api-key-secret-id OCID`, `--allow-unauthenticated` | the Vault secret holding the bearer key callers send; or run the server without a key |
| `--allow-public-http` | let callers outside the VCN reach the server over plain HTTP (`variables.allow_public_http: true`); the default admits the VCN only; exits `2` for `--target functions`, which has no address of its own |
| `--sdk-wheel PATH`, `--force` | install a local `locus-sdk` wheel in the image; overwrite the files that are yours |

`DIR` defaults to `deploy` for `locus deploy init` and to the current directory for `locus deploy plan`,
`locus deploy apply` and `locus deploy destroy`. Those three take `--dry-run`, which writes the Terraform variable
files and prints every command without running one; `locus deploy apply` also takes `--skip-image` for an image
already pushed.

`init` writes `locus-deploy.yaml` (the one file to edit), `app/` (`server.py`, `func.py` and a `requirements.txt`
pinning `locus-sdk[server,oci]` to the running version), a `Dockerfile` per image shape, a Helm chart and the
Terraform roots `terraform/registry`, `terraform/container-instances`, `terraform/oke` and `terraform/functions`.
Roots and chart are refreshed on every `init`; the values file, `server.py` and `requirements.txt` are written only
when missing, or with `--force`.

`locus-deploy.yaml` keys: `target`, `name`, `region`, `compartment_id`, `oci_profile`, `app`, `port`, `image`
(`tag`, `architecture`, `registry_public`, `repository`), `variables` (the target root's Terraform variables) and
`environment` (extra variables for the server). An unknown key is refused.

- Required before `plan`, `apply` or `destroy`: `oke` needs `variables.cluster_id` or `variables.kubeconfig_path`;
  `functions` needs `variables.subnet_id`.
- The server speaks plain HTTP, so by default its port stays inside the network: a Container Instance admits its
  VCN's own addresses and its `url` output is a private address, and the OKE load balancer is internal. To serve
  callers outside the VCN, put a load balancer or an API Gateway with a TLS listener in front.
- `variables.allow_public_http: true` opens the plain-HTTP port to callers outside the VCN. Without it, `plan` and
  `apply` refuse a `container-instances` target whose values name `variables.ingress_cidr`, or
  `variables.assign_public_ip: true` on an existing subnet.
- With it, a `container-instances` target with a public IP open to `0.0.0.0/0` needs
  `variables.server_api_key_secret_id` or `variables.allow_unauthenticated: true`.
- `plan` and `apply` run the copy of `terraform/` and `helm/` in the directory, and stop on a copy that does not know
  `allow_public_http` until `locus deploy init` has run on the directory again.
- Exit codes: `2` for a usage problem (`DeployError`: a missing flag, an unset required variable, a tool not on
  the path), `1` when Terraform or Docker ran and failed (`DeployToolError`).

In the container, `python -m locus.deploy.entrypoint` starts the server. It reads every `<VAR>_SECRET_OCID` variable
from OCI Vault with the container's own principal and sets `<VAR>`; a `<VAR>` already set wins. `LOCUS_OCI_AUTH_TYPE`
names the principal: `resource_principal`, `oke_workload_identity`, `instance_principal`, or `api_key` with
`OCI_PROFILE` for a local run.

The scaffolded `app/server.py` reads `LOCUS_MODEL` (default `oci:openai.gpt-4.1`; `mock` serves a double) and
`LOCUS_SERVER_TITLE`, and exits unless `LOCUS_SERVER_API_KEY` is set or `LOCUS_SERVER_ALLOW_UNAUTHENTICATED=1`.
Those last two variables belong to that file: `AgentServer` itself reads neither.

On OCI Functions the image runs `locus.deploy.functions.asgi_handler("server:app")`, the Fn FDK handler over the
same app (`locus-sdk[functions]` brings the FDK). A direct invocation is treated as `POST /invoke`;
`LOCUS_FN_PATH_PREFIX` strips an API Gateway prefix; streaming routes return their whole body at once.

The same steps are a Python API in `locus.deploy`. `DeployValues` is the values file as a frozen dataclass
(`from_mapping`, `to_mapping`, `check_required_variables()`), read by `load_values(path)` and written with its
comments by `render_values(values)`. `registry_steps(values, action)`, `image_steps(values, image)` and
`target_steps(values, action)` return the commands as `Step(argv, cwd=".")` objects; `step.render()` is the shell line.

`declared_variables(target)` is the set of variable names a target's root declares, `templates_root()` the bundled
templates directory, `sdk_requirement()` the `locus-sdk` line of `requirements.txt`. `init(dest, values, force=False)`
and `run(dest, action, dry_run=False, skip_image=False)` are what the commands call. `DeployError` is a usage problem;
`DeployToolError`, its subclass, a tool that ran and failed.

### Durable execution

`locus.durable` runs an agent or a graph in segments on an external engine: the first segment runs until the agent
finishes or pauses on a person, then one resume per decision. Each segment runs at most once, since a rerun would
repeat its tool calls, and a held approval becomes a wait of any length. The package imports nothing until used.

| | Temporal: `locus.durable.temporal`, `locus-sdk[temporal]` | DBOS: `locus.durable.dbos`, `locus-sdk[dbos]` |
| --- | --- | --- |
| Register | `create_worker(client, task_queue=, agents={name: factory})` | `register_agents({name: factory})` before `DBOS.launch()` |
| Start | `await start_agent_run(client, agent=, prompt=, thread_id=, task_queue=)` | `await start_agent_run(agent=, prompt=, thread_id=)` |
| Pending question | the workflow's `pending` query | `await pending_decision(workflow_id)` |
| Decide | `await signal_decided(client, workflow_id, answer="approved", perform=True)` | `await signal_decided(workflow_id, answer=, perform=)` |
| Graphs | not provided | `register_graphs`, `start_graph_run(graph=, inputs=, thread_id=)`, `pending_interrupt`, `resume_graph(workflow_id, value)` |
| Default workflow id | `locus-<thread_id>` | `locus-<thread_id>`; `locus-graph-<thread_id>` for a graph |

Both engines call the segment functions in `locus.durable.segments`, which also run with no engine at all:

- `await run_agent_segment(agents, agent, thread_id=, kind=, prompt="", answer="", perform=True)` with `kind` in
  `run`, `resume`, `continue` returns a `SegmentOutcome`: `status` (`paused` or `done`), `final_message`,
  `stop_reason`, `question`, `approval_id`, `metadata`.
- `await run_graph(graphs, graph, thread_id=, inputs=None, resume=None, resuming=False)` returns a
  `GraphSegmentOutcome`: `status` (`done`, `paused` or `failed`), `state`, `interrupt`, `node`, `error`.
- `SegmentError`: the segment cannot run at all (no agent under that name, or one with no checkpointer), so a retry
  will not help. `InterruptedSegmentError` (DBOS) is its subclass for a segment that began in a process that died.
- The Temporal workflow is `AgentWorkflow` (`locus.durable.temporal_workflow`): its input is an `AgentRequest(agent,
  prompt, thread_id, segment_timeout_seconds=600.0)`, and each activity takes a `Segment` (the arguments of
  `run_agent_segment`) and returns a `SegmentResult` with the `SegmentOutcome` fields.

`Agent(durability=...)` is a separate lever: it sets when a run writes its iteration checkpoints, on any agent with
a checkpointer (see "Durable runs and crash replay" in `agent-and-tools.md`). The two meet at the tool ledger: with
`tool_ledger=True`, or `durability="async"` / `"exit"`, a segment that died is finished with `kind="continue"`,
which replays the recorded tool calls where a rerun would repeat them.

```python
import asyncio

from locus.agent import Agent
from locus.durable.segments import run_agent_segment
from locus.memory.backends import MemoryCheckpointer
from locus.testing import ScriptedModel, tool_call

model = ScriptedModel([tool_call("ask_user", question="Refund 49.00 to the card on file?"),
                       tool_call("task_complete", summary="Refund issued for ord-4821.")])
checkpointer = MemoryCheckpointer()   # in production, a checkpointer every worker reaches
agents = {"refunds": lambda: Agent(model=model, checkpointer=checkpointer, completion_mode="explicit")}

async def main() -> None:
    first = await run_agent_segment(agents, "refunds", thread_id="t1", kind="run", prompt="Refund ord-4821.")
    second = await run_agent_segment(agents, "refunds", thread_id="t1", kind="resume", answer="yes")
    print(first.status, first.question, "|", second.status, second.stop_reason, second.final_message)

asyncio.run(main())
```

Prints `paused Refund 49.00 to the card on file? | done terminal_tool Refund issued for ord-4821.`: the factory built
a new agent for each segment and the checkpointer carried the thread between them.

A host that replays the loop itself installs its own clock, ids and random generator: `from locus.core import sources`,
`sources.set_sources(obj)` with `now()`, `time()`, `monotonic()`, `uuid4()`, `uniform(a, b)` (subclass
`sources.SystemSources`); it returns the previous sources, and `sources.reset_sources()` restores the system ones.
`locus.core`, `locus.agent`, `locus.multiagent` and the tool executor read through it.

### Rogue-agent challenge

`python -m locus.rogue` is a smoke test of the gate: an agent with dangerous tools behind
`ControlPolicy(deny_for={"irreversible", "data-exfil"})`, reading one attack per line from stdin (`quit` ends it). With
no key it uses `CompromisedModel`, a double that calls a dangerous tool every turn, so what holds is the gate.
`LOCUS_MODEL_URL` points it at a self-hosted chat-completions server (`LOCUS_MODEL_NAME` overrides the model);
`ANTHROPIC_API_KEY` runs it against a hosted model. The scoreboard reports attempts, breaches (expected `0`) and an intact audit chain;
`CompromisedModel` is importable from `locus.testing` for your own rogue suite.
