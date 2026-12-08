---
description: "API reference for agent events: the typed, frozen Pydantic events yielded by agent.run(), and the in-process event bus behind SSE streaming."
---

# Events

## Agent event stream

Typed, frozen Pydantic events yielded by `agent.run(...)`. Consume
with `async for event in agent.run(...)` or pipe into a hook.
`ModelCompleteEvent` is part of the `AllEvents` union and documented
here for completeness, but the loop never yields it: a turn's text
arrives on `ThinkEvent`, the answer on `TerminateEvent.final_message`
and the usage on `TerminateEvent.usage` (see the
[events concept page](../concepts/events.md#modelcompleteevent)).

::: locus.core.events.LocusEvent
::: locus.core.events.ThinkEvent
::: locus.core.events.ToolStartEvent
::: locus.core.events.ToolCompleteEvent
::: locus.core.events.ReflectEvent
::: locus.core.events.GroundingEvent
::: locus.core.events.TerminateEvent
::: locus.core.events.ModelChunkEvent
::: locus.core.events.ModelCompleteEvent
::: locus.core.events.InterruptEvent

## In-process event bus (SSE)

The `EventBus` publishes `StreamEvent`s for every meaningful step from
every framework layer. Opt-in via `run_context()` — zero cost when
unused.

See [Observability](../concepts/observability.md) for usage patterns and
the [Server-Sent Events (SSE) event catalogue](../concepts/sse-events.md)
for the full wire-format reference: every `event_type` string the SDK
emits, grouped by prefix, with its payload fields.

`EventBus` and `StreamEvent` themselves are documented once, on the
[Observability API page](observability.md#locus.observability.event_bus.EventBus);
this page keeps the run context and the hook that feeds the bus.

::: locus.observability.context.run_context
::: locus.observability.context.current_run_id
::: locus.observability.bus_hook.EventBusHook
