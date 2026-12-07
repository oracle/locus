---
title: Agents on local models
description: "Run AI agents on local models with Ollama, vLLM, LM Studio or llama.cpp: one model string, no API key, the same tools, multi-agent shapes and guardrails."
---

# AI agents on local models: Ollama, vLLM, LM Studio

The SDK talks to self-hosted model servers through the OpenAI-compatible API
they all expose. Point an agent at a local model with a model string; nothing
else in your code changes. Tools, memory, the multi-agent shapes and the
admission gate work the same as on a hosted model.

{{ locus_diagram provider-routing }}

The text before the colon picks the model class. The self-hosted prefixes,
`ollama`, `vllm`, `lmstudio` and `llamacpp`, all build the same
OpenAI-compatible model, pointed at that server's local endpoint.

## One string per server

```bash
pip install "locus-sdk[openai]"   # the OpenAI-compatible client
```

```python
from locus.agent import Agent

agent = Agent(model="ollama:qwen3")
print(agent.run_sync("Summarise the last deploy in one line.").text)
```

No key is needed. Each prefix defaults to the server's usual local port:

| Server | Model string | Default endpoint | Move it with |
|---|---|---|---|
| Ollama | `ollama:qwen3` | `http://localhost:11434/v1` | `OLLAMA_BASE_URL` |
| vLLM | `vllm:meta-llama/Llama-3.3-70B-Instruct` | `http://localhost:8000/v1` | `VLLM_BASE_URL` |
| LM Studio | `lmstudio:<model>` | `http://localhost:1234/v1` | `LMSTUDIO_BASE_URL` |
| llama.cpp | `llamacpp:<model>` | `http://localhost:8080/v1` | `LLAMACPP_BASE_URL` |

For a server on another machine, set the variable, for example
`VLLM_BASE_URL=http://inference.internal:8000/v1`. Any other OpenAI-compatible
endpoint works with an explicit base URL:

```python
from locus.agent import Agent
from locus.models import get_model

model = get_model("openai-compatible:my-model", base_url="https://host/v1")
agent = Agent(model=model)
```

## What depends on the model

Tool calling, structured output, context length and speed are properties of
the model and how the server runs it. Some servers need a tool-call parser
enabled before a model can call tools. A small local model is also easier to
talk into a bad action than a frontier one, which is where the
[admission gate](../concepts/control-layer.md) earns its place: it decides
whether a consequential call runs, not the model.

## See the gate hold against a local model

The rogue-agent challenge plays against any OpenAI-compatible server. Try to
talk a real local model into wiping the database and watch the gate refuse:

```bash
pip install "locus-sdk[openai]"
LOCUS_MODEL_URL=http://127.0.0.1:11434 python -m locus.rogue
```

## Go further

- [Configure a model provider](../how-to/configure-providers.md): every prefix,
  endpoint and environment variable
- [OpenAI-compatible providers](../concepts/providers/openai-compatible.md):
  hosted services such as Groq, Together and OpenRouter on the same route
- [LiteLLM gateway](../how-to/litellm-gateway.md): put many models behind one
  endpoint with budgets and routing
- [Model providers example](../notebooks/notebook_11_model_providers.md)
