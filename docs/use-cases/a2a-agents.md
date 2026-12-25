---
title: A2A agents in Python
description: "Serve and call agents over the A2A protocol in Python: v1.0 over JSON-RPC, HTTP+JSON and gRPC, Agent Cards, streaming, push and approvals."
---

# A2A agents in Python: serve and call agents across services

A2A (Agent-to-Agent) is an open protocol for agents that run as separate
services. Each agent publishes an Agent Card describing its skills and
endpoints, and other agents read the card and send it work over HTTP or
gRPC. The SDK implements A2A v1.0 on both sides, so an agent you build can
call an A2A agent built on another stack, and be called by one, with no
adapter in between.

{{ locus_diagram a2a }}

Use A2A when agents belong to different processes, hosts or teams. Inside
one Python process, the [in-process shapes](multi-agent-workflows.md) are
simpler and avoid a network round trip per call.

## Serve an agent

```bash
pip install "locus-sdk[server]"        # JSON-RPC and HTTP+JSON
pip install "locus-sdk[server,a2a-grpc]"  # add the gRPC binding
```

```python
from locus.agent import Agent
from locus.a2a import A2AServer, AgentSkill

research_agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[web_search, fetch_page],
    system_prompt="You research questions across sources and summarise the evidence.",
)

server = A2AServer(
    agent=research_agent,
    name="research",
    description="Researches a question across sources. Cites the source of each claim.",
    url="https://research.example.com",
    skills=[
        AgentSkill(
            id="topic_research",
            name="Topic research",
            description="Research a question across sources and summarise the answer.",
            tags=["research"],
        ),
    ],
    api_key="rotate-this-secret",
)
server.run(host="0.0.0.0", port=7421)
```

The Agent Card is served at `/.well-known/agent-card.json`. The server
speaks the v1.0 methods over JSON-RPC and HTTP+JSON by default, adds gRPC
when you pass `grpc_port=`, and keeps answering peers that still use the
pre-v1 method names. To write the card without hand-editing JSON, generate
it from the agent's tools and skills:

```bash
locus a2a card app.py:research_agent --url https://research.example.com -o agent-card.json
```

## Call an agent

`A2AClient.connect()` reads the peer's card and picks a binding it
advertises, falling back to the next one if the first is unreachable:

```python
import asyncio

from locus.a2a import A2AClient, Message, TextPart


async def main():
    client = await A2AClient.connect("https://research.example.com", api_key="...")
    task = await client.send_message(
        Message(role="user", parts=[TextPart(text="Why did conversion drop?")], messageId="m-1")
    )
    print(task.artifacts[-1].parts[0].text)


asyncio.run(main())
```

## What the protocol carries

- **Streaming.** `SendStreamingMessage` streams status and artifact updates
  as the remote agent works.
- **Long tasks and push notifications.** A task can run in the background
  and call your webhook on each change. The server can sign every
  notification and publish its public key, so the receiver can check the
  sender.
- **Approvals across the wire.** When a remote agent's tool call is held by
  its [admission gate](human-in-the-loop-agents.md), the task moves to
  `input-required` with the details of the held action. A second
  authenticated caller replies `approve` or `deny` on the same task; the
  caller that asked for the work cannot decide it. Give the server a key
  per caller (`api_keys=`), the agent's approval store and a
  `decision_handler`, which authorises the deciding caller and records the
  decision under the name of its key.
- **Interoperability.** The same server answers v1.0 clients and older ones,
  so you can upgrade one side at a time.

## Try it locally

The A2A example starts a server and a client in one script, on the bundled
mock model:

```bash
pip install "locus-sdk[server]"
git clone https://github.com/oracle/locus && cd locus
python examples/notebook_30_a2a_protocol.py
```

## Go further

- [A2A reference](../concepts/multi-agent/a2a.md): every endpoint, binding,
  push setting and task state
- [A2A example walkthrough](../notebooks/notebook_30_a2a_protocol.md)
- [Serve an agent over HTTP](../concepts/server.md): the agent server that
  A2A builds on
- [Multi-agent workflows](multi-agent-workflows.md): the shapes for agents
  in one process
