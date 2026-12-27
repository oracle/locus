---
description: "Traces of your Locus Code sessions at a collector you name: OpenTelemetry over OTLP or OCI APM, off by default. What is sent and what never is."
---

# Traces of your sessions

Locus Code reports nothing about its use. This page is about something else:
OpenTelemetry traces of your own sessions, sent to a collector you name. It
is off until a settings file of yours, or your administrator's, names one.

```json
{
  "telemetry": {
    "otlpEndpoint": "http://localhost:4318"
  }
}
```

The OpenTelemetry packages are not part of every install:

| Installed with | Add it |
|---|---|
| pip | `pip install 'locus-code[telemetry]'` |
| pipx | `pipx inject locus-code opentelemetry-sdk opentelemetry-exporter-otlp` |
| npm, or a source checkout | `<python> -m pip install opentelemetry-sdk opentelemetry-exporter-otlp`, where `<python>` is the one `locus doctor` names on its `python` line |
| The one command | not available: the download brings a Python of its own, with no package installer. Install with pipx or npm |

A session that lacks them says the line for your install.

From then on every turn is one trace:

| Span | What it is |
|---|---|
| `invoke_agent locus-code` | the turn |
| `locus.iteration` | one step of the turn: a model call and the tool calls it asked for |
| `chat <model>` | one model call, with its input and output token counts |
| `execute_tool <tool>` | one tool call |
| `invoke_agent <subagent>` | a subagent's work, under the `task` call that started it |

`/status` shows where traces go.

## What is sent

| Setting | On the spans |
|---|---|
| `"content": false`, the default | names of tools, models and agents, timings, token counts, and whether a call failed |
| `"content": true` | also your prompt, the answer, and each tool's arguments and result |

With `content` off, nothing you typed and nothing a tool read or printed is
on a span. A failed call says that it failed and not what the tool said: its
error text is taken off before the span leaves.

Traces carry token counts, not cost. `/cost` has the cost.

## Settings

| Key | Value, with the value when left out |
|---|---|
| `otlpEndpoint` | the collector's OTLP/HTTP address, `http://` or `https://`. Spans are posted to `/v1/traces` under it |
| `ociApm` | `true` sends to OCI Application Performance Monitoring when no `otlpEndpoint` is named (`false`) |
| `serviceName` | the `service.name` the spans carry (`locus-code`) |
| `content` | `true` records prompts, answers, tool arguments and tool results (`false`) |

`"telemetry": false` turns it off.

## Signing in to a collector

A collector's credential is not a setting, so it is in no settings file:

| Collector | Where its credential is read from |
|---|---|
| OTLP | `OTEL_EXPORTER_OTLP_HEADERS`, as in `authorization=Bearer <token>` |
| OCI APM | `OCI_APM_DATA_UPLOAD_ENDPOINT` and `OCI_APM_PRIVATE_DATA_KEY` |

Set them in the environment `locus` starts in. They are not shown by
`/status`, not written to a log, and not passed to the commands the agent
runs. An address with a user name or a password in it is refused.

## OCI Application Performance Monitoring

```json
{
  "telemetry": {
    "ociApm": true,
    "serviceName": "locus-code"
  }
}
```

Start `locus` with the two variables of the APM domain set:

```bash
export OCI_APM_DATA_UPLOAD_ENDPOINT="https://<domain>.apm-agt.<region>.oci.oraclecloud.com"
export OCI_APM_PRIVATE_DATA_KEY="<a private data key of the domain>"
locus
```

- The endpoint is the domain's *Data upload endpoint*, and the key is one of
  its *private* data keys. Both are on the domain's page in the OCI console.
- The traces are in the domain's Trace Explorer, under the service name you
  set.
- A domain that was created a moment ago refuses spans for a few minutes
  after the console shows it as active. A session started in that time says
  `Traces are not being sent` once; a session started later sends them.

## Who can turn it on

- You, in `~/.locus/settings.json`, or in the settings of a project you
  trust.
- A project you have not trusted cannot: its `telemetry` is held back with
  the rest of what such a project asks for, and `/trust` names it.
- Your administrator. What the administrator's file says about `telemetry`
  replaces what any other file says, so it can name the one collector, or
  forbid traces with `"telemetry": false`.

## When the collector is down

Nothing waits for the collector. Spans leave in the background, and a
collector that does not answer costs a turn nothing. You are told once:
`Traces are not being sent`. The session goes on trying, and says nothing
more when the collector takes them again. When a session closes, the last
spans get two seconds.

## Try it

```bash
docker run --rm -p 4318:4318 otel/opentelemetry-collector:latest
```

Then start `locus` with the setting above. The collector prints each trace
it receives.

## Related

- [What leaves the machine](privacy.md): every request a session makes.
- [For administrators](administrators.md): one settings file for a team.
- [Audit log](audit.md): what the agent was allowed to do, kept on this
  machine.
