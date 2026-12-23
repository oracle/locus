---
title: Connect an AI agent to a web UI
description: "Stream a Python AI agent into a React or browser UI: Vercel AI SDK useChat, AG-UI, resumable server-sent events and a WebSocket, from one server."
---

# Connect an AI agent to a web UI

The agent runs in Python; the people using it are in a browser. Between them
you need a stream: text as it's generated, tool calls as they happen, a pause
when the agent waits for an approval, and a way to pick the stream back up
when a phone drops off Wi-Fi. `AgentServer` serves all of that from one
process, in the protocols front-end component libraries already speak.

{{ locus_diagram streaming-paths }}

## Serve the agent

```bash
pip install "locus-sdk[server,oci]"
```

```python
# server.py
import os

from locus.agent import Agent
from locus.server import AgentServer

agent = Agent(model="oci:openai.gpt-oss-120b", system_prompt="You help customers with orders.")
app = AgentServer(agent=agent, api_key=os.environ["LOCUS_SERVER_API_KEY"]).app
# uvicorn server:app --port 8080
```

That one app answers every front end below. Every route except `/health`
requires the bearer key.

## Pick the protocol your UI speaks

| Front end | Endpoint | What it receives |
|---|---|---|
| Vercel AI SDK (`useChat`) | `POST /vercel-ai` | The AI SDK UI message stream: text deltas, reasoning, tool input and output, data parts |
| AG-UI components | `POST /ag-ui` | AG-UI events: run start and finish, text messages, tool calls, state snapshots and deltas |
| A plain page, no framework | `POST /threads/{id}/runs`, then `GET /runs/{id}/events` | Server-sent events you can resume with `Last-Event-ID` |
| A two-way client | `WS /runs/live` | Turns and approval answers in, events out, on one socket |

All four read the same runs and the same history, so a page can start a run
over one protocol and another client can follow or cancel it over another.

## Vercel AI SDK

Point the chat transport at `/vercel-ai`. The chat's `id` becomes the
agent's thread id, so the conversation continues across requests:

```tsx
import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport } from "ai";

export function Chat() {
  const { messages, sendMessage } = useChat({
    // A route on your own backend that forwards to the agent server with
    // the bearer key, so the key never reaches the browser.
    transport: new DefaultChatTransport({ api: "/api/agent/vercel-ai" }),
  });
  // render messages; call sendMessage({ text }) on submit
}
```

The server answers with the `x-vercel-ai-ui-message-stream: v1` header, so
the SDK renders the reply token by token. Tool calls arrive as tool parts,
and a run that pauses for an approval arrives as a `data-locus-interrupt`
part, so the UI can show an Approve button.

## AG-UI

Post a `RunAgentInput` to `/ag-ui` and render the events: `RUN_STARTED`,
`TEXT_MESSAGE_START`, `TEXT_MESSAGE_CONTENT` and `TEXT_MESSAGE_END` for the
answer, `TOOL_CALL_*` for tools, `STATE_SNAPSHOT` and `STATE_DELTA` for the
run's progress, and `RUN_FINISHED`. A paused run finishes with an interrupt
outcome and a `CUSTOM` event named `locus.interrupt`.

## Approvals in the UI

When a gated tool is held for a person, the run pauses and the UI receives
the interrupt with the held action. The answer goes back through
`POST /threads/{id}/runs` with `resume`, or as a `resume` message on the
socket, and the run continues. See
[human-in-the-loop agents](human-in-the-loop-agents.md) for the gate itself.

## Before you ship it

- A browser can't set an `Authorization` header on an `EventSource` or a
  WebSocket. Use `fetch()` for server-sent events, put the key on the socket
  URL as `?token=` only when you must, or, better, terminate auth in a proxy.
- Serve the page from the same origin as the API, or add `CORSMiddleware` to
  `server.app` for the page's origin.
- Let WebSocket upgrades through the ingress and turn off response buffering
  for the streaming routes.
- Runs live in the process that started them, so keep a client on the same
  worker for the life of a run. Thread state is shared through the
  [checkpointer](../concepts/checkpointers.md) either way.

## Go further

- [Agent server](../concepts/server.md#ui-wire-protocols): every route and
  how each protocol's events map to the agent's
- [Wiring a web UI](../how-to/deploy.md#wiring-a-web-ui): deployment details
- [Example pages](https://github.com/oracle/locus/tree/main/examples/server_ui):
  a plain HTML client and an AG-UI client, no build step
- [Deploy AI agents to production](deploy-ai-agents.md)
