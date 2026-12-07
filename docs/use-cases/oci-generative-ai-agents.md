---
title: AI agents on OCI Generative AI
description: "Build Python AI agents on OCI Generative AI: GPT, Claude, Llama, Gemini, Grok and Cohere through one OCI profile, with no per-provider API keys."
---

# AI agents on OCI Generative AI

OCI Generative AI serves models from OpenAI, Anthropic, Meta, Google, xAI,
Mistral and Cohere through Oracle Cloud. The SDK treats it as its primary
provider: one model string per model, authentication through your OCI
profile or workload identity, and billing through your tenancy instead of a
separate API key for each vendor.

{{ locus_diagram oci-transports }}

OCI exposes its models three ways: an OpenAI-compatible chat API, an
OpenAI-compatible Responses API and the native OCI SDK. The `oci:` prefix
picks the right one from the model id, so you name the model and the SDK
handles the route.

## First agent on OCI

```bash
pip install "locus-sdk[oci]"
export OCI_PROFILE=DEFAULT      # any profile in ~/.oci/config
export OCI_REGION=us-chicago-1  # optional; this is the default
```

```python
from locus.agent import Agent

agent = Agent(model="oci:openai.gpt-5.5", system_prompt="You are concise.")
print(agent.run_sync("Summarise the last deploy in one line.").message)
```

Switching model family is a change of string:

```python
agent = Agent(model="oci:meta.llama-3.3-70b-instruct")  # Meta Llama
agent = Agent(model="oci:anthropic.claude-sonnet")      # Claude, no Anthropic key
agent = Agent(model="oci:cohere.command-a-03-2025")     # Cohere, over the OCI SDK
```

New model ids work as soon as OCI lists them; pass the id as the model
string, with no SDK update.

## From a laptop to production, same code

The agent code stays the same on a laptop, in CI and on OCI. Only the
authentication changes:

| Where it runs | Authentication |
|---|---|
| Laptop or CI | `OCI_PROFILE`, an API-key or session-token profile in `~/.oci/config` |
| OCI Compute or an OKE pod | `auth_type="instance_principal"` plus `compartment_id=` |
| OCI Functions | `auth_type="resource_principal"` plus `compartment_id=` |

For predictable latency and isolation, point the agent at a
[Dedicated AI Cluster](../how-to/oci-dac.md) endpoint instead of on-demand
inference.

## The rest of the Oracle stack

- **Oracle AI Database 26ai** for [RAG](rag-agents-oracle-26ai.md), agent
  memory and checkpoints, with vectors and embeddings inside the database.
- **OCI APM** for traces, through the SDK's
  [OpenTelemetry support](agent-observability-opentelemetry.md).
- **OCI deployment**: package an agent as a server and deploy it to OKE or
  Functions with [`locus deploy`](../how-to/deploy-oci.md).
- **OCI tools**: `describe_oci` and `use_oci` give an agent every operation
  in the OCI Python SDK, read-only unless you allow changes. See the
  [OCI tools example](../notebooks/notebook_36_oci_tools.md).

## Try it without an account first

Most examples run on the bundled mock model when no OCI profile is set,
and switches to OCI Generative AI automatically when `~/.oci/config` holds a
usable profile:

```bash
pip install "locus-sdk[oci]"
git clone https://github.com/oracle/locus && cd locus
python examples/notebook_02_basic_agent.py
```

## Go further

- [OCI Generative AI provider](../concepts/providers/oci.md): the three
  transports, authentication and regions in detail
- [OCI GenAI models](../how-to/oci-models.md): model ids and the transport
  each one uses
- [OCI transports example](../notebooks/notebook_01_oci_transports.md)
- [Oracle AI Database 26ai](../concepts/oracle-26ai.md): vector search, the
  in-database embedding model and the stores built on them
