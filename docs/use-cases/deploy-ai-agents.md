---
title: Deploy AI agents to production
description: "Deploy Python AI agents as an HTTP service: one AgentServer for invoke and streaming, then a container, Kubernetes, serverless or OCI with locus deploy."
---

# Deploy AI agents to production

An agent in a notebook answers one person. In production it is a service:
callers authenticate, answers stream, conversations continue across requests,
and the process restarts without losing a run. The SDK wraps any agent in an
HTTP server for that, and on Oracle Cloud Infrastructure generates the
infrastructure for it from one file.

{{ locus_diagram server-request-flow }}

## One server for any agent

`AgentServer` turns an agent into a FastAPI app with a bearer key in front of
it:

```bash
pip install "locus-sdk[server,oci]"
```

```python
# server.py
import os

from locus.agent import Agent
from locus.server import AgentServer

agent = Agent(model="oci:openai.gpt-oss-120b", system_prompt="Answer concisely.")
server = AgentServer(
    agent=agent,
    title="Booking concierge",
    api_key=os.environ["LOCUS_SERVER_API_KEY"],
)
app = server.app  # uvicorn server:app

if __name__ == "__main__":
    server.run(host="0.0.0.0", port=8080)
```

Callers get `/invoke` for one answer, `/stream` for server-sent events, and
thread routes so a chat UI can continue a conversation by `thread_id`. Add a
[checkpointer](../concepts/checkpointers.md) and a conversation survives a
restart; add the [admission gate](human-in-the-loop-agents.md) and a held
action waits for a person across deploys.

```bash
curl -sS -X POST "$URL/invoke" \
  -H "Authorization: Bearer $LOCUS_SERVER_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "hello"}'
```

## Pick where it runs

| Target | Fits | Guide |
|---|---|---|
| A container | anything that runs images | [Deploy](../how-to/deploy.md#container-the-universal-target) |
| Kubernetes | several agents, replicas, autoscaling | [Deploy](../how-to/deploy.md#kubernetes-for-production) |
| Serverless | bursty traffic, scale to zero | [Deploy](../how-to/deploy.md#serverless-scale-to-zero) |
| A plain VM | full control, systemd | [Deploy](../how-to/deploy.md#plain-vm-full-control) |
| OCI, generated | Container Instances, OKE or Functions from one values file | [Deploy to OCI](../how-to/deploy-oci.md) |

## On OCI: `locus deploy`

`locus deploy` writes a values file and a server, then builds the image and
runs Terraform for OCI Container Instances, OKE or OCI Functions:

```bash
pip install "locus-sdk[server,oci,deploy]"
locus deploy init concierge --target container-instances \
    --compartment-id "$OCI_COMPARTMENT_ID" --region eu-frankfurt-1 \
    --profile "$OCI_PROFILE" --server-api-key-secret-id "$SECRET_OCID"
cd concierge
locus deploy plan
locus deploy apply
```

The agent authenticates to OCI Generative AI with the platform's own
identity, so no model key is stored in the image, and the server's bearer key
comes from OCI Vault. The values file wires the managed services through
variables: Oracle AI Database for checkpoints, OCI Cache, Object Storage for
audit anchors and OCI Application Performance Monitoring for traces. Put
`LOCUS_MODEL: mock` in the environment for a first deployment that proves the
path before a model is connected.

The deployed address is private: it answers inside its own network only.
`locus deploy init --allow-public-http` opens it to the internet over plain
HTTP, which is for a demonstration, not for a service that holds a key.

## Go further

- [Agent server](../concepts/server.md): every route, streaming events and
  serving a graph
- [Deploy](../how-to/deploy.md): container, Kubernetes, serverless and VM
  recipes, sessions and observability
- [Deploy to OCI](../how-to/deploy-oci.md): identity, secrets, managed
  services, sizing and deploying on a tag from CI
- [Agent observability](agent-observability-opentelemetry.md): traces from
  the deployed service
