---
title: Guardrails for AI agents
description: "Guardrails for Python AI agents: block dangerous tools, redact PII, filter output, and put a policy in front of actions that must not happen."
---

# Guardrails for AI agents in Python

An agent that calls tools can be talked into calling the wrong one, or into
passing a customer's card number to a log. Guardrails are the checks around
the model that catch this. The SDK has several layers, and they are not
equal: some advise, some block by rule, and one decides in code the model
cannot get around.

{{ locus_diagram guardrail-layers }}

The prompt is checked before the model sees it. Every tool call passes three
checks, then the admission gate, before the tool runs, and its result is
checked on the way back. The final answer is filtered before it leaves.

## Block dangerous tools and redact PII

`GuardrailsHook` runs on the prompt, before each tool call and on each tool
result. With no configuration it already blocks tools such as `exec`,
`shell` and `drop`, detects emails, phone numbers, SSNs, card numbers and IP
addresses, and watches tool inputs for SQL-injection, path-traversal and
command-injection shapes.

```python
from locus.agent import Agent
from locus.hooks.builtin.guardrails import (
    GuardrailAction,
    GuardrailConfig,
    GuardrailsHook,
)

config = GuardrailConfig(
    block_dangerous_tools=frozenset({"shell", "exec", "rm", "drop"}),
    max_prompt_length=50_000,
    default_action=GuardrailAction.BLOCK,
    action_overrides={
        "pii_email": GuardrailAction.REDACT,
        "pii_credit_card": GuardrailAction.REDACT,
    },
)

agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[query_siem, summarise],
    hooks=[GuardrailsHook(config=config)],
)
```

Here an email or card number in a tool argument is rewritten to a
`[REDACTED_EMAIL]`-style placeholder before the tool runs, while a blocked
tool or an injection pattern is refused. To filter what the model itself
says, add `OutputFilterHook` with a topic or content policy.

The hook reads every piece of text in the arguments, however long they are
and however deep the text sits, and a blocked tool is blocked whatever the
case of its name.

A rule that redacts also rewrites a tool result before the model reads it.
Anything else the hook finds in a result is recorded on `hook.violations`
and the result is left as it is: a result is not blocked, and one over
`max_tool_result_length` is not cut.

## Put a policy in front of actions that must not happen

Hooks inspect a call and can be wrong. For a refund, a deletion or a deploy,
wrap the tool with `gate_tool`. The gate runs inside the tool, so it only
sees calls the hooks let through, and your policy, not the model, decides
whether the call runs, waits for a person or is refused:

```python
from locus.control import AuditTrail, ControlPolicy, gate_tool

refund = gate_tool(issue_refund, policy=ControlPolicy(), trail=AuditTrail())
agent = Agent(model="oci:openai.gpt-oss-120b", tools=[lookup_order, refund])
```

Every decision is appended to a hash-chained audit trail.
[Human-in-the-loop agents](human-in-the-loop-agents.md) shows a held call
waiting for a person.

## A second model's opinion

`SteeringHook` asks a second model to judge each tool call against a policy
written in plain language. The judge can let the call through, cancel it with
feedback so the agent re-plans, or pause the run for a person. It is useful
for keeping an agent on task, such as *"block any tool call unrelated to
alert A-4271"*.

It is advisory: a judge that does not intervene looks the same as one that
approved. The SDK's own integration test shows a judge letting a destructive
call through, while the same call through the gate was refused. Use steering
to steer, and the gate for what must not happen.

## Take the capability away

The strongest guardrail is a tool that cannot do the dangerous thing at all.
The built-in `use_oci` tool only runs operations the OCI SDK sends as reads,
and leaves out the ones that can return secret material. The model cannot
switch that off: the credentials and the guard are bound when the developer
builds the tool, and are not arguments of a call.

Pair it with a read-only IAM group, so that if one layer is bypassed, the
other still refuses.

## Go further

- [Safety, guardrails and steering](../concepts/safety.md): every rule,
  `OutputFilterHook` policies and the validation that is on by default
- [The control layer](../concepts/control-layer.md): what the gate guarantees
  and where it stops
- [Writing a policy that holds](../concepts/policy-authoring.md)
- [Hooks](../concepts/hooks.md): where each hook point fires in the loop
