---
title: Agent observability with OpenTelemetry
description: "Trace AI agents with OpenTelemetry: one trace per run, spans for every model and tool call under the GenAI semantic conventions, token cost on every result."
---

# Agent observability with OpenTelemetry

When an agent gives a wrong answer, the question is what it did: which model
calls it made, which tools it ran with which arguments, how long each step
took and what it cost. The SDK records that as standard OpenTelemetry, so
the dashboards you already run can show it.

{{ locus_diagram otel-trace }}

One run is one trace. Iterations nest under the run, and model and tool
calls nest under their iteration. Token totals ride on the root span, and
every result carries its cost even without a tracing backend.

## Traces and metrics in one hook

```bash
pip install "locus-sdk[telemetry]"
```

```python
from locus.agent import Agent
from locus.hooks.builtin import TelemetryHook

agent = Agent(
    model="oci:openai.gpt-oss-120b",
    name="support-agent",
    tools=[lookup_order, issue_refund],
    hooks=[TelemetryHook(record_arguments=False, record_results=False)],
)
```

The hook emits through OpenTelemetry's global providers, so exporting is
ordinary OpenTelemetry setup: register a tracer and meter provider with an
OTLP exporter before you build the agent, and set
`OTEL_EXPORTER_OTLP_ENDPOINT` to your collector. For OCI Application
Performance Monitoring, the SDK does that setup in one call:

```python
from locus.observability.exporters import oci_apm

installation = oci_apm().install(service_name="support-agent")  # reads OCI_APM_* variables
# ... run agents ...
installation.shutdown()  # flush the last batch
```

Spans and metrics are named under the OpenTelemetry GenAI semantic
conventions (`invoke_agent`, `chat`, `execute_tool`,
`gen_ai.usage.input_tokens` and the rest), so a backend's GenAI view finds
the agent, model and tool calls without a mapping layer. The model, provider
and agent name are filled in from the agent itself.

Tool arguments and results stay off the spans unless you turn them on,
because they often contain personal data.

## Cost and tokens on every result

```python
result = agent.run_sync("Resolve the duplicate charge on ord-4821.")
print(result.metrics.total_tokens, result.metrics.cost_usd)
```

`cost_usd` comes from the per-million-token prices the SDK knows. It is
`None`, never zero, for a model whose price is unknown, which includes every
OCI model until you register the rate you are billed.

## Across agents and services

A sub-agent called as a tool files its trace under the caller's tool span.
Across processes, the A2A client and server and the MCP client carry the
W3C `traceparent` header, so an agent calling another agent over the network
still produces one trace.

## Go further

- [Observability](../concepts/observability.md): every span and metric,
  structured logs, and export recipes for OCI Application Performance
  Monitoring and open-source backends
- [Events](../concepts/events.md) and [streaming](../concepts/streaming.md):
  a live event stream for a browser, without an OTLP stack
- [Evaluation](../concepts/evaluation.md): measure answers, not only latency
