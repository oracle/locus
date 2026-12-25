---
description: "The SSE event catalogue: every event the SDK publishes on its EventBus, with its fields, for dashboards and telemetry consumers."
table_filter: true
---

# SSE event catalogue

The SDK publishes a single canonical stream of events on its in-process
`EventBus` — an observability/telemetry stream, one event per
component-visible action (see [Observability](observability.md) for the
hooks that ship it). Every event carries a stable `event_type` string
keyed by the component that produced it (`agent.*`, `multiagent.*`,
`composition.*`, `router.*`, `rag.*`, `memory.*`, `model.*`, `a2a.*`,
`skills.*`, `deepagent.*`, `research.*`, `tool.*`, `control.*`, `harness.*`).

Each action — every `lookup_order`, `issue_refund`, `isolate_host` —
surfaces as a timestamped, span-tied event you can render live or replay
from the in-memory history buffer.

!!! warning "Not a durable audit log"
    The `EventBus` is **in-process, single-instance, lossy, and
    bounded**: events are dropped for a subscriber whose queue stays
    saturated past a 1-second timeout, history is capped (500 events per
    run, oldest of 200 runs evicted first), and nothing is persisted. It
    suits live UIs, dashboards, and forwarding to your own OTEL/SIEM
    pipeline — but it is **not** a complete or tamper-evident
    audit trail on its own. Forward events to durable storage if you need
    retention, and route security decisions through the
    [`AuditTrail`](control-layer.md) for a tamper-evident record.

This page is the **wire-format contract**. A browser renderer, the
JSON log adapter, and any downstream OTEL bridge consume from it. If you
add a new emission site, list it here.

{{ locus_diagram eventbus-queues }}

[Notebook 63 — Event catalogue](../notebooks/notebook_63_event_catalogue.md)
prints this catalogue from the installed module, then the `composition.*`
events a two-stage pipeline publishes.

## How emission works

Every `emit()` call site reads `current_run_id()` from a `ContextVar`
(the `router.*` events and `EventBusHook` instead publish under a run id
they are handed). When no run id is bound (no active `run_context()`,
and not inside a `Router.dispatch`), `emit()` returns immediately — no
bus is instantiated and the only work is one `ContextVar` read. SDK
users who never bind a run id pay one `ContextVar` read per call site.

The `run_context()` / `bus.subscribe(rid)` / `close_stream(rid)` shape
is shown once, in
[Observability — In-process SSE](observability.md#in-process-sse-eventbus).
The subscriber's iterator ends only when `close_stream(rid)` is called —
`run_context` does not close the stream for you.

## Event categories

### `agent.*` — ReAct loop

Bridged from the agent's yielded `LocusEvent` stream by
`@_bus_bridge` decorator on `Agent.run` / `_run_from_state`. Fires
for every iteration of the inner loop.

| Event | Payload | Notes |
|---|---|---|
| `agent.think` | `iteration`, `reasoning_preview`, `has_tool_calls`, `tool_call_count` | One per iteration |
| `agent.tool.started` | `tool_name`, `span_id`, `arg_keys` | `span_id` ties to `agent.tool.completed` |
| `agent.tool.completed` | `tool_name`, `span_id`, `success`, `duration_ms`, `output_preview`, `error` | |
| `agent.reflect` | `iteration`, `assessment`, `confidence_delta`, `new_confidence`, `guidance_preview` | Reflexion enabled |
| `agent.grounding` | `score`, `claims_evaluated`, `ungrounded_count`, `requires_replan` | Grounding enabled |
| `agent.model.chunk` | `content_preview`, `done`, `has_tool_calls` | Only with `stream_tokens=True` |
| `agent.model.completed` | `content_preview`, `tool_call_count`, `stop_reason` | Not emitted by the `Agent.run` bridge (the loop never yields `ModelCompleteEvent`); `EventBusHook` publishes its own `agent.model.completed` with `stop_reason`, `content_length` |
| `agent.tokens.used` | `prompt_tokens`, `completion_tokens`, `total_tokens`, `scope` (`"run"` \| `"call"`) | Once per run with the cumulative counts (`scope="run"`), bridged from the terminate event, when the provider metered the run; an unmetered run publishes none. `scope="call"` is the per-call shape bridged from `ModelCompleteEvent`, which the loop never yields |
| `agent.interrupt` | `interrupt_id`, `question_preview`, `options` | Human-in-the-loop (HITL) pause |
| `agent.context.compacted` | `iteration`, `stage` (`"prune"` \| `"summarize"` \| `"truncate"` \| `"native"` \| `"window"` \| `"relevance"`), `tokens_before`, `tokens_after`, `threshold`, `exhausted`, `tier` (tiered compaction only) | Context compaction; `exhausted` means the run ends with `context_exhausted`. A `TieredCompaction` publishes one event per tier that ran, in order, `tier` naming it (`clear_tool_results`, `sliding_window`, `native`, `summarize`, `relevance`) and each `tokens_before` continuing the previous `tokens_after`; the plain `ContextCompactor` sends no `tier` |
| `agent.terminate` | `reason`, `iterations_used`, `final_confidence`, `total_tool_calls`, `final_message_preview` | One per dispatch |
| `agent.model.retry` | `attempt`, `max_retries`, `delay_seconds`, `reason` | `ModelRetryHook` only |
| `agent.steering.applied` | `action`, `tool_name`, `reason` | `SteeringHook` only |
| `agent.guardrail.triggered` | `rule_name`, `action`, `location`, `description` | `GuardrailsHook` only |

`EventBusHook(run_id=...)` is a separate, opt-in publisher. It does not
go through `emit()`, and its payloads differ from the rows above:
`agent.invocation.started` (`prompt_preview`, `agent_id`,
`max_iterations`), `agent.invocation.completed` (`agent_id`, `iteration`,
`success`, `tool_calls`, `total_tokens`), `agent.iteration.started`
(`iteration`, `agent_id`), `agent.iteration.completed` (`iteration`,
`agent_id`, `tool_calls_so_far`), `agent.model.started`
(`message_count`, `tool_count`), `agent.model.completed`
(`stop_reason`, `content_length`), `agent.tool.started` (`tool_name`,
`tool_call_id`, `argument_keys`) and `agent.tool.completed`
(`tool_name`, `error`, `result_preview`). If you use it inside a
`run_context()` with the same run id, tool events arrive twice, once in
each shape.

### `multiagent.*` — orchestration shapes

Emitted natively by `Orchestrator`, `Specialist`, `Handoff` and
`StateGraph` — the emit calls sit in the shapes themselves rather than
being bridged off a yielded `LocusEvent` stream as the `agent.*` events
are. Like every `emit()` call site on this page, they are no-ops unless a
run id is bound, either by an active `run_context()` or by
`Router.dispatch` for the length of a dispatch.

| Event | Payload |
|---|---|
| `multiagent.orchestrator.routing` | `orchestrator_id`, `task_preview`, `specialist_count` |
| `multiagent.orchestrator.decision` | `orchestrator_id`, `decision`, `specialists_selected`, `reasoning` |
| `multiagent.orchestrator.specialists_invoked` | `orchestrator_id`, `specialists_invoked`, `specialists_succeeded`, `specialists_failed` |
| `multiagent.orchestrator.summary` | `orchestrator_id`, `summary_length` |
| `multiagent.specialist.started` | `specialist_id`, `specialist_type`, `task_preview` |
| `multiagent.specialist.completed` | `specialist_id`, `specialist_type`, `success`, `confidence`, `duration_ms`, `output_preview`, `error` |
| `multiagent.handoff.initiated` | `source_agent_id`, `target_agent_id`, `reason`, `context_summary` |
| `multiagent.handoff.completed` | `source_agent_id`, `target_agent_id`, `success`, `output_length` |
| `multiagent.graph.node.started` | `graph_id`, `node_id`, `iteration`, `span_id`, `parallel`, `is_resuming` |
| `multiagent.graph.node.completed` | `graph_id`, `node_id`, `span_id`, `status`, `duration_ms`, `parallel` |
| `multiagent.graph.node.routed` | `graph_id`, `node_id` (the node the decision leaves), `targets` (the node ids the run goes to next, the end marker `__END__` included), `iteration`, `source` (`"conditional_edge"` \| `"command"`) |

### `composition.*` — pipelines

| Event | Payload |
|---|---|
| `composition.stage.started` | `pipeline_kind="sequential"`, `stage`, `stage_count` |
| `composition.stage.completed` | `pipeline_kind`, `stage`, `output_length`, `duration_ms`, `success`, `error` (the exception type, when `success` is false) |
| `composition.fanout.started` | `agent_count`, `merge_strategy` |
| `composition.fanout.completed` | `agents_succeeded`, `agents_failed`, `duration_ms` |
| `composition.loop.iteration.started` | `iteration`, `max_loops` |
| `composition.loop.iteration.completed` | `iteration`, `output_length`, `condition_met`, `duration_ms`, `success`, `error` (when `success` is false) |
| `composition.loop.terminated` | `iterations` (the iterations that ran), `terminated_by` (`"condition"` \| `"max_loops"`), `duration_ms` |

### `router.*` — goal routing

Published by `Router.dispatch` (and the compiler it drives) under the
`run_id` you pass it, or a fresh one it generates. These do not need an
enclosing `run_context()`: the dispatch binds its own run id for the
duration of the call, and calls `close_stream` on it when the dispatch
ends, so a subscriber's iterator finishes on its own.

| Event | Payload |
|---|---|
| `router.frame.extracted` | `frame` (the parsed goal frame: `primary_goal`, `secondary_goals`, `domain`, `complexity`, `risk`, `approval_required`, `requires_*` switches, `required_capabilities`, `success_criteria`) |
| `router.frame.failed` | `error` |
| `router.protocol.selected` | `protocol_id`, `protocol_description`, `primary_goal`, `is_canonical`, `cost`, `latency`, `risk_max`, `method` (`"rule_based"` \| `"single_candidate"` \| `"llm_picked"` \| `"rule_based_fallback"` \| `"risk_fallback"` \| `"low_complexity_direct"`), `rationale` |
| `router.protocol.no_match` | `primary_goal`, `risk`, `error` |
| `router.protocol.picker_fallback` | `primary_goal`, `risk`, `error` |
| `router.policy.verdict` | `protocol_id`, `allow`, `require_approval`, `reason`, `frame_risk` |
| `router.runnable.compiled` | `protocol_id`, `runnable_type`, `capability_count` |
| `router.runnable.executing` | `protocol_id` |
| `router.runnable.executed` | `protocol_id`, `text_length` |
| `router.runnable.failed` | `protocol_id`, `error` |

`router.policy.verdict` carries the gate's decision as two booleans:
`allow: false` is a deny, `allow: true` with `require_approval: true` is
a hold for human approval, and `allow: true` alone is an allow.

### `rag.*` — retrieval

| Event | Payload |
|---|---|
| `rag.query.started` | `query_preview`, `limit`, `store_type`, `threshold` |
| `rag.embedding.generated` | `embedder_type`, `count` (texts embedded by the call), `dimension`, `purpose` (`"query"` \| `"documents"`) |
| `rag.store.search` | `store_type`, `limit` (what the store was asked for: the reranker's candidate pool when one is set), `hit_count` (before any rerank), `hybrid` (true only when the blended search ran) |
| `rag.store.upsert` | `store_type`, `doc_id` (the parent id of a chunked document), `chunk_count` |
| `rag.query.completed` | `hit_count`, `top_score`, `duration_ms`, `store_type`, `reranker_type`, `success`, `error` (when `success` is false; `hit_count` is 0) |

### `memory.*` — checkpointing, conversation management, long-term memory

| Event | Payload |
|---|---|
| `memory.checkpoint.saved` | `thread_id`, `iteration`, `backend`, `trigger` (`"every_n_iterations"` \| `"final"` \| `"graph_interrupt"` \| `"graph_interrupt_before"`), `durability` (`"sync"` \| `"async"` \| `"exit"`; agent runs only), `interrupted_node` (graph interrupts only: the node the run paused at) |
| `memory.checkpoint.loaded` | `thread_id`, `iteration`, `backend`, `resume_node` (graph only) |
| `memory.conversation.pruned` | `strategy="sliding_window"`, `window_size`, `removed_count` |
| `memory.compactor.triggered` | `strategy="summarizing"`, `messages_before`, `threshold` (from both the synchronous and the asynchronous apply path of `SummarizingManager`) |
| `memory.compactor.completed` | `strategy`, `messages_before`, `messages_after`, `summarized_count`, `duration_ms`, `success`, `error` (when the summariser raised; the thread is left as it was) |
| `memory.manager.injected` | `memory_count`, `types`; `OracleAgentMemoryManager` adds `source="oracleagentmemory"` |
| `memory.manager.extracted` | `memory_count`, `types`, `keys`; `Mem0MemoryManager` sends `backend="mem0"`, `message_count` instead |
| `memory.manager.extract_failed` | `error_type`, `error`, `mode` (`"inline"` \| `"background"`) |

The three `memory.manager.*` events come from the long-term
[memory managers](memory-manager.md): memories injected into the state
before the model runs, and extraction at session end succeeding or failing.

### `model.*` — model failover

Emitted by `FallbackChain` (`locus.models.fallback`) for every tier switch
and circuit-breaker transition, published once the call that caused them
returns. Like every `emit()` site, a no-op without a bound run id.

| Event | Payload |
|---|---|
| `model.fallback` | `kind` (the `FallbackEvent.kind`, anything but `"breaker"`), `tier`, `model`, `next_tier`, `reason`, `error`, `state`, `previous_state` |
| `model.fallback.breaker` | same fields; `kind="breaker"`, with `state` and `previous_state` naming the breaker transition |

### `a2a.*` — Agent-to-Agent protocol

| Event | Payload |
|---|---|
| `a2a.task.received` | `method`, `rpc_id` (the flat `/a2a/invoke` and `/a2a/stream` routes report `a2a/invoke` / `a2a/stream` and a null `rpc_id`; the HTTP+JSON routes and the gRPC binding report the A2A 1.0 operation name, such as `SendMessage`, and a null `rpc_id`) |
| `a2a.task.processing` | `task_id`, `context_id`, `resumed` (true when the task continues after an interrupt) |
| `a2a.task.completed` | `method`, `success`, `error_code` (on a protocol or internal error; absent when a streaming client left mid-stream), `duration_ms` |
| `a2a.client.send` | `target_url`, `method`, `binding` (from the v1 transports) |
| `a2a.client.received` | `target_url`, `method`, `binding` (from the v1 transports), `status_code` (null when no response arrived; the gRPC status on the gRPC binding, 0 for OK), `duration_ms`, `content_length` (one-shot calls) or `frames` (streaming methods: the frames the stream yielded, also when the consumer stopped reading early), `error` (the exception type when the call failed in transit, `HTTPStatusError` for an error status, the gRPC status name on the gRPC binding) |

The three server bindings publish the same `a2a.task.*` events. An HTTP request is served in the context of the application that hosts the routes, so a middleware that binds a run id decides where its events go.

A gRPC call is served in a task the `grpc.aio` server creates, which inherits the context the server was started in: start the server inside `run_context()` and every call it serves publishes under that run id. To give each call its own run, bind the id in a server interceptor (`set_run_id()` before the handler runs).

### `skills.*` — skill activation

| Event | Payload |
|---|---|
| `skills.activated` | `skill_name`, `has_resources`, `instructions_length` |

### `deepagent.*` — research-shaped agent

| Event | Payload |
|---|---|
| `deepagent.subagent.spawned` | `subagent_type`, `description_preview`, `max_iterations` |
| `deepagent.subagent.completed` | `subagent_type`, `output_length`, `duration_ms`, `success` |
| `deepagent.fs.read` | `path`, `byte_count` |
| `deepagent.fs.write` | `path`, `byte_count` |
| `deepagent.todo.added` | `content`, `status` |
| `deepagent.todo.completed` | `content`, `status` |

### `research.*` — research workflow nodes

Emitted by `create_research_workflow` / individual node primitives from
`locus.deepagent.workflow`. Like the other `emit()` sites, these are no-ops unless a run id is bound (an active `run_context()` or a `Router.dispatch`).

| Event | Payload |
|---|---|
| `research.execute.started` | `prompt_preview`, `replan` (iteration index) |
| `research.execute.completed` | `fact_count`, `success`, `error` (when the research agent raised; `fact_count` counts what it gathered first) |
| `research.causal.built` | `node_count`, `hypothesis_preview`, `confidence` |
| `research.summarize.completed` | `summary_length`, `has_structured_output` |
| `research.grounding.evaluated` | `score`, `claims_evaluated`, `ungrounded_count`, `requires_replan` |
| `research.regenerate.started` | `ungrounded_count` |
| `research.regenerate.completed` | `regeneration` (attempt index), `success`, `error` (when the editor agent raised) |
| `research.replan` | `replan` (iteration), `ungrounded_count`, `prompt_preview` |
| `research.completed` | `score` (`None` when the run failed before grounding), `threshold` (healthy exits only), `grounded` (`False` when the budgets ran out or a node failed), `replan`, `regeneration`, and on a failed run `error` (the exception's class name); the last `research.*` event of a run, sent by the grounding router when it routes to `END`, or by the failing node before it re-raises |

### `tool.*` — sandboxed tool execution and tool-call integrity

Emitted around each run of a tool declared with `@tool(sandbox=...)`.
`tool.sandbox.denied` comes from `SandboxEnforcerHook` instead: it fires
when a tool carries a label listed in `ControlPolicy.require_sandbox_for`
but has no sandbox, and the hook then cancels that call.
`tool.integrity.refused` comes from the executor with
`tool_call_integrity` on (the default): a call whose arguments changed after
the model produced them, without a re-sign, was not run.

| Event | Payload |
|---|---|
| `tool.sandbox.started` | `tool`, `provider`, `timeout` |
| `tool.sandbox.completed` | `tool`, `ok`, `exit_code`, `timed_out`, `duration_ms` |
| `tool.sandbox.denied` | `tool`, `labels` (the labels that required a sandbox) |
| `tool.integrity.refused` | `tool_name`, `call_id`, `reason` (`mismatch` / `tainted`), `expected_digest`, `actual_digest`, `signed_by`, `mutated_by`, `disposition` (`refuse` / `abort`), `key_id` |

### `control.*` — admission control

Emitted by `ToolCallJudge` for every verdict it reaches, whether it was
installed as a hook or asked by `gate_tool(judge=...)` on the way into
`admit()`. A read-only skip and a cache hit are verdicts too, so a consumer
can see what the judge did and did not spend a model call on.

| Event | Payload |
|---|---|
| `control.judge.decided` | `tool_name`, `verdict` (`allow` \| `hold` \| `deny`), `reason`, `judge_model`, `source` (`model` \| `cache` \| `read_only` \| `budget` \| `error`), `cache_hit` |

### `harness.*` — coding-harness commands

Published by the harness shell tool through `locus.harness.evidence.publish`
(`emit_sync`) for every command it runs; a no-op outside a run. The payload
is the `ExecRecord`: hashes of the command and of the kept output rather
than the text itself, so a transcript can be checked against the record
without storing either.

| Event | Payload |
|---|---|
| `harness.exec` | `command_sha256`, `exit_code` (`None` when it did not finish or was left in the background), `duration_s`, `timed_out`, `output_sha256`, `output_bytes`, `truncated`, `backend_label`, `background` |

## Declared but not emitted

Every constant in `src/locus/observability/emit.py` has an emission site
today. The unit test `tests/unit/test_emit_constants_have_sites.py` fails
when a constant is added without one or loses the one it had, unless the
constant is listed there and on this page.

`EV_MEMORY_CONVERSATION_ADDED` (`memory.conversation.added`) was declared
and never emitted, and nothing in the SDK adds to a conversation
outside the agent loop, whose own events show every turn. It is deprecated:
importing it still returns the string with a `LocusDeprecationWarning`, and
it is removed in 7.0.0.

## Span discipline

Started/completed events that share a `span_id` (`agent.tool.*`,
`multiagent.graph.node.*`) let consumers compute durations without
subtracting timestamps and survive interleaved events from concurrent
runs.

Every `started` has its `completed`, on failure too: when the work in
between raises, the `completed` event is published with `success` false
and `error` set to the exception's type name before the exception
reaches the caller, so a subscriber never sees a bracket left open.
`a2a.task.completed` reports a failure with `success` and `error_code`
instead, and `multiagent.graph.node.completed` with `status`.

## Events and spans

The bus and `TelemetryHook` watch the same run from two sides: the bus carries one event per visible action, the hook files the run as OpenTelemetry spans named per the GenAI semantic conventions:

- one `invoke_agent <name>` span per run
- a `locus.iteration` span per ReAct iteration
- a `chat <model>` span (CLIENT) per model call
- an `execute_tool <tool>` span per tool call

[Observability — Traces and metrics over OTLP](observability.md#traces-and-metrics-over-otlp) lists their attributes. A bus event never creates a span; this table says which span each event falls in, so a consumer that has both — an SSE timeline next to a trace view — can line them up.

"Inside *X*" means the event fires while span *X* is open; "start of" and "end of" mean the event and the span boundary come from the same moment of the loop.

| Event | Span |
|---|---|
| `agent.invocation.started` / `agent.invocation.completed` (`EventBusHook`) | start / end of `invoke_agent` |
| `agent.iteration.started` / `agent.iteration.completed` (`EventBusHook`) | start / end of `locus.iteration` |
| `agent.model.started` / `agent.model.completed` (`EventBusHook`) | start / end of `chat`; a hook-requested retry (`agent.model.retry`) ends that span and the retried call gets a second `chat` span in the same iteration |
| `agent.tool.started` / `agent.tool.completed` (both shapes) | start / end of `execute_tool`; the `EventBusHook` shape's `tool_call_id` is the span's `gen_ai.tool.call.id`. A call a hook cancels still has its span — the after-tool hooks run with the cancellation message as the result — and the span ends without `error.type`; the event's payload is what says it was cancelled |
| `agent.think` | inside `locus.iteration`, after that iteration's `chat` span ended |
| `agent.model.chunk` | inside `chat` (streaming) |
| `agent.model.completed` (bridge) | not emitted (see above); the per-call token counts are on the `chat` span's `gen_ai.usage.*` attributes |
| `agent.tokens.used` | end of `invoke_agent`, next to `agent.terminate`; the same totals are the `invoke_agent` span's `gen_ai.usage.*` attributes |
| `agent.reflect`, `agent.grounding` | inside `locus.iteration`; the reflection and grounding model calls go through the model directly, not the hooked loop, so they have no `chat` span of their own |
| `agent.context.compacted` | inside `locus.iteration`, before the `chat` span (the summarising call of a `summarize` stage has no `chat` span of its own) |
| `agent.interrupt` | inside `invoke_agent`; the run returns paused, so the span ends, and the resumed run is a new `invoke_agent` span with the same `gen_ai.conversation.id` |
| `agent.terminate` | end of `invoke_agent` |
| `agent.model.retry` | between two `chat` spans of one `locus.iteration`: `ModelRetryHook` asks the loop for another call, so the discarded call's span ends (`locus.retry_requested`) and the retried call gets its own (`locus.retry_attempt`). The provider-level retries of the agent's `model_retry` policy are not this event and happen inside one `chat` span |
| `agent.steering.applied`, `agent.guardrail.triggered` | inside `locus.iteration`, next to the `chat` or `execute_tool` span of the call the hook acted on |
| `multiagent.orchestrator.*`, `multiagent.handoff.*` | inside the orchestrator's `invoke_agent`; a specialist that carries the hook files its own `invoke_agent <specialist>` under the tool call in flight — the orchestrator's `execute_tool` span — when the specialist is exposed as a tool, else under the span current when it starts |
| `multiagent.specialist.started` / `multiagent.specialist.completed` | start / end of the specialist's run, so of its `invoke_agent` span when it has the hook |
| `multiagent.graph.node.*` | no span; a node that runs an agent produces that agent's `invoke_agent` |
| `composition.*` | no span; each stage's agent run is an `invoke_agent` |
| `router.*` | no span; the compiled runnable's agents produce `invoke_agent` spans |
| `rag.query.started` / `rag.query.completed` | inside `execute_tool` when retrieval is a tool, else inside `locus.iteration` |
| `memory.checkpoint.saved` | inside `locus.iteration` (`every_n_iterations`), or at the end of `invoke_agent` (`final`) |
| `memory.checkpoint.loaded` | before `invoke_agent` of the resumed run |
| `memory.conversation.pruned`, `memory.compactor.*`, `memory.manager.injected` | inside `locus.iteration`, before the `chat` span |
| `memory.manager.extracted`, `memory.manager.extract_failed` | at the end of `invoke_agent` (inline), or after it (background) |
| `model.fallback`, `model.fallback.breaker` | inside the `chat` span of the call that failed over; `gen_ai.request.model` on that span is the hook's configured model, so with a `FallbackChain` pass `TelemetryHook(model=...)` |
| `a2a.task.received` / `a2a.task.completed` | bracket the served request, for a streaming method too (`completed` follows the last SSE frame); the agent's `invoke_agent` is a child of the caller's span when the request carried `traceparent` |
| `a2a.client.send` / `a2a.client.received` | bracket the call or the stream, a failed one too (`received` then carries `error`); made from a tool, it sits inside that tool's `execute_tool` span and carries the span as `traceparent` |
| `skills.activated` | inside `locus.iteration`, before the `chat` span |
| `deepagent.subagent.spawned` / `deepagent.subagent.completed` | the sub-agent's own `invoke_agent`, under the `execute_tool` span of the spawning tool (the tool call in flight when its run starts) |
| `deepagent.fs.*`, `deepagent.todo.*` | inside the `execute_tool` span of the file or todo tool |
| `research.*` | no span; the agent runs the workflow drives are `invoke_agent` spans |
| `tool.sandbox.started` / `tool.sandbox.completed` | inside the sandboxed tool's `execute_tool` span |
| `tool.sandbox.denied` | the denied call's `execute_tool` span: the before-tool hooks saw it start and the after-tool hooks end it with the enforcer's refusal as the result |
| `tool.integrity.refused` | the refused call's `execute_tool` span, which ends in error (`error.type`) |
| `control.judge.decided` | inside `locus.iteration`, before the judged call's `execute_tool` span; the judge's own model call goes to the model directly and has no `chat` span |
| `harness.exec` | inside the shell tool's `execute_tool` span |

Under `TelemetryHook(semconv="locus-legacy")` the spans are
`agent.invocation`, `agent.iteration.<n>` and `tool.<name>`, with no
model-call spans; the rows above map the same way with `chat` read as
"inside the iteration".

## Cost when no one subscribes

| Layer | Cost |
|---|---|
| No run id bound (no `run_context`, no `Router.dispatch`) | One `ContextVar.get()` per emit site; `emit()` never instantiates the bus singleton (constructing an `EventBusHook` does, since it publishes without going through `emit()`). |
| `run_context` active, no subscriber | `bus.publish()` iterates an empty queue list, appends to per-run history (FIFO: a 500-event `deque` per run; oldest of 200 retained runs evicted first by insertion order). Memory bounded. |
| Slow subscriber | Per-event `wait_for(queue.put, timeout=1s)` drops *that* one event for *that* one slow subscriber, increments the bus drop counter (surfaced as `dropped_events_total` in `stats()`), continues for everyone else. |

## Adding a new event

1. Add a constant in `src/locus/observability/emit.py`:

    ```python
    EV_FOO_BAR = "foo.bar"
    ```

2. Emit at the call site:

    <!-- docs: skip -->

    ```python
    from locus.observability.emit import EV_FOO_BAR, emit
    await emit(EV_FOO_BAR, key1=value1, key2=value2)
    ```

3. Add the row to the table in this doc.
4. If the event is tied to a started/completed pair, generate
   `span_id = uuid4().hex[:8]` on `started` and pass it through.
