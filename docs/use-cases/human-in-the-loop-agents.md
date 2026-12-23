---
title: Human-in-the-loop agents
description: "Build human-in-the-loop AI agents in Python: pause a run for a person's approval, resume it later, even in a new process, with an audit record."
---

# Human-in-the-loop AI agents in Python

Some actions should wait for a person: a large refund, a production deploy, an
access grant. The SDK gives you two ways to put a person in the loop, and they
combine.

- **The model asks.** A built-in `ask_user` tool pauses the run with a question;
  your app gets the answer from a person and resumes.
- **The runtime holds.** A tool wrapped by the admission gate is held for
  approval whenever your policy says so, whatever the model wants. The run
  parks, a named person decides, and the call runs at most once.

The first is a convenience; the second is enforcement. Use the second for
anything you would not let a model do on its own.

## The model asks for approval

```python
from locus.agent import Agent
from locus.core.events import InterruptEvent

agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[lookup_order, issue_refund],
    completion_mode="explicit",  # registers the ask_user tool
    system_prompt="Always call ask_user for approval before issue_refund.",
)

async for event in agent.run("Refund order ord-4821 if the return is eligible."):
    if isinstance(event, InterruptEvent):
        answer = input(f"{event.question} ")  # or Slack, a web form, email
        async for resumed in agent.resume(answer):
            print(resumed)
```

This relies on the model following its prompt. It is the right tool for
clarifying questions, not for guarding a side effect.

## The runtime holds the action

`gate_tool` wraps the side-effecting function. When the policy answers *hold*,
the run pauses at that call instead of executing it. A checkpointer keeps the
conversation and an approval store keeps the pending decision, so the person
can decide hours later and the run resumes in a new process.

{{ locus_diagram control-layer-flow }}

Every gated call goes to your policy. *Allow* runs it. *Deny* refuses it, and
no approval can override that. *Hold* parks it in an approval store until a
person answers, and the call is weighed again when the run resumes. Every
decision is appended to a hash-chained audit trail.

```python
from locus.agent import Agent
from locus.control import AuditTrail, ControlPolicy, FileApprovals, gate_tool
from locus.core.events import InterruptEvent
from locus.memory.backends.file import FileCheckpointer

store = FileApprovals("approvals.json")
refund = gate_tool(
    issue_refund,
    policy=ControlPolicy(),
    approval=store,
    on_refusal="interrupt",
    trail=AuditTrail(),
)
agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[lookup_order, refund],
    checkpointer=FileCheckpointer("checkpoints"),
)

async for event in agent.run("Refund order ord-4821.", thread_id="t1"):
    if isinstance(event, InterruptEvent):
        approval_id = event.metadata["approval_id"]  # the run is parked

# Later, possibly in another process:
store.decide(approval_id, "approved", by="alice@example.com")
async for event in agent.resume("approved", thread_id="t1", perform_dangling=True):
    print(event)
```

An approval names one call, its arguments included, and is consumed when the
call runs. A policy *deny* never pauses: no one can approve past it. For
production, keep approvals in Postgres, Redis or Oracle Database instead of a
file. [Interrupts and human-in-the-loop](../concepts/interrupts.md) covers each
of these rules and where it stops.

## Try it without credentials

The [first controlled action](../how-to/first-controlled-action.md) guide runs a
refund agent offline and shows all three outcomes, allow, hold and deny, with
the audit record. The rogue-agent challenge shows a deny in under a minute:

```bash
pip install locus-sdk && python -m locus.rogue
```

## Go further

- [Interrupts and human-in-the-loop](../concepts/interrupts.md): both pause
  shapes, durable approval stores, cancelling a run
- [Control-layer architecture](../concepts/control-layer.md): the admission
  gate, policies and the audit trail
- [Writing a policy that holds](../concepts/policy-authoring.md)
- Examples: [human in the loop](../notebooks/notebook_15_human_in_the_loop.md),
  [payment refund gate](../notebooks/notebook_71_payment_refund_gate.md),
  [infrastructure deploy gate](../notebooks/notebook_72_infra_deploy_gate.md),
  [data deletion gate](../notebooks/notebook_74_data_deletion_gate.md)
