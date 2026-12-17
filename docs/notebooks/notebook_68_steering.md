# Steering

`SteeringHook` runs a second large language model (LLM), the steering model, in front of every tool call. Before a tool runs, the steering model reads a natural-language policy together with the agent's recent tool calls and answers with one of three actions:

- `PROCEED` lets the call run.
- `GUIDE` cancels the call, and the agent reads `Steering blocked: <reason>` in place of a tool result.
- `INTERRUPT` holds the call for a person: the run pauses with a question, and the answer given to `agent.resume(...)` decides whether the call runs.

`GUIDE` does not pause the run: the hook records the decision and the agent loop continues, with the message standing in for the tool's result. `INTERRUPT` stops the run until somebody answers.

For a run nobody is watching, `SteeringHook(..., on_interrupt="cancel")` refuses the call instead of pausing, and the agent reads `REQUIRES APPROVAL: <reason>`.

The result is a guardrail written in plain English rather than in a rules
engine or a policy language. This example puts a read-only policy in front of
an on-call diagnostics agent. The agent has two tools, a metrics query and a
service restart; the policy allows metric and log queries and forbids
restarts, scaling and terminations, so the steering model is expected to let
the query through and refuse the restart.

The policy is advisory and can fail open: the judge is a model, any reply that does not begin with `GUIDE` or `INTERRUPT` counts as `PROCEED`, and so does a failed judge call. Use steering to correct an agent's course, not to stop it.

For an action that must not happen, put the decision in code the model cannot argue with: [`gate_tool`](../api/control.md#gating-a-tool) in the control layer, or the hook's own `interrupt_tools=` set, which holds the named tools for a person without consulting the judge. The [Safety page](../concepts/safety.md#steering-a-second-model-judges-every-tool-call) records a run in which the judge did not intervene.

What this notebook covers:

- `SteeringHook(model=..., policy="...")` — attached to the agent through
  the `hooks=` parameter, with the policy as plain text.
- `PROCEED`, `GUIDE` and `INTERRUPT` — the three decisions, and what the
  agent reads after each.
- `steering.decisions` — every decision, with the judge's reason for a
  refusal; the record for the post-incident review.
- `interrupt_tools={"restart_service"}` — a named tool that always waits
  for a person: the run stops with `stop_reason == "interrupted"`, and
  `agent.resume("approve")` or a refusal settles it.

## Prerequisites

- An OCI profile in `~/.oci/config` (picked up automatically), or
  `LOCUS_MODEL_PROVIDER` set to `openai` or `anthropic` with the matching
  key, or `mock` for an offline run.

The drawing is the [control layer](../concepts/control-layer.md) as a gated tool call traverses it. The steering hook stands where the gate stands: between the call the agent loop proposes and its side effect, where the drawing has `Action` and `ControlPolicy`. `steering.decisions` plays the part of the `AuditTrail`, as a plain list rather than a hash-chained record.

In the drawing's terms `GUIDE` is a deny: the call is not executed and the refusal goes back to the model as its result. `INTERRUPT` is a hold: the run parks at the call, and `agent.resume(...)` carries the person's answer back to it.

The example resumes in the same process, so the approval store, the checkpointer and grounding in the drawing play no part in it. With a checkpointer and a `thread_id`, a later process can give the answer:

{{ locus_diagram control-layer-flow }}

## Key lines

`_make_agent` builds one agent per hook. The hook attaches through `hooks=`,
next to the two tools it will judge, one read-only and one mutating:

{{ locus_source examples/notebook_68_steering.py::_make_agent }}

`SteeringHook(model=..., policy=...)` takes the same model instance as the agent, chosen by `examples/config.py` (in production the steering model can be a smaller one), and the policy as plain text. `_POLICY` is three sentences: "This is a read-only diagnostics session. Only allow metric and log queries. Never allow mutating or destructive operations such as restarting services, scaling deployments, or terminating instances."

The first attempt asks for a restart, which the policy forbids; the second asks for a latency query, which it allows. Each attempt gets a fresh hook, so its `decisions` list holds only that run's verdicts. If the judge answers `INTERRUPT` rather than `GUIDE`, the run comes back paused and the example declines it:

{{ locus_source examples/notebook_68_steering.py::example_steering }}

`_answer` gives a paused run the reviewer's answer and prints what follows: the tool's result, then the agent's reply.

{{ locus_source examples/notebook_68_steering.py::_answer }}

The second part names `restart_service` in `interrupt_tools`. The hook holds that tool on set membership alone, so the judge is not asked and the hold cannot fail open. The same request runs twice, and the reviewer approves it once and declines it once:

{{ locus_source examples/notebook_68_steering.py::example_hold_for_a_person }}

| The reviewer answers | What happens |
|---|---|
| `approve` | The runtime performs the restart, and `steering.decisions` gains `proceed: approved by a person` |
| Anything else | The restart is not performed, and the agent reads `NOT APPROVED: ...` with the reviewer's words |

The answer is read by the runtime, not by the model: an approval runs the tool and a refusal never does. [A hook that holds a call](../concepts/interrupts.md#a-hook-that-holds-a-call) has the full rules.

## Run it

```bash
python examples/notebook_68_steering.py
```

Model choice comes from `examples/config.py`: OCI Generative AI when
`~/.oci/config` has a usable profile, otherwise the bundled mock model, so the
example also runs offline with no credentials. Set `LOCUS_MODEL_PROVIDER`
(`oci`, `openai`, `anthropic` or `mock`) to force one.

To force the bundled mock model regardless of what `~/.oci/config` contains:

```bash
LOCUS_MODEL_PROVIDER=mock python examples/notebook_68_steering.py
```

Under the mock model the steering model's canned reply begins with neither
`GUIDE` nor `INTERRUPT`, so every call in the first part proceeds; a live
model is needed to see the judge refuse. The second part needs no judge: the
restart is held under any model.

## Output

Running it offline — no credentials, bundled mock model — prints the judge letting both requests of the first part proceed (the mock judge's canned reply is not a refusal), then `interrupt_tools` holding the restart twice: the question the run stops on, the reviewer's answer, the tool result after an approval and the `NOT APPROVED` result after a refusal, with the decisions recorded for each run:

```text
=== Steering: LLM-Powered Tool Approval ===

Attempt: Restart service checkout-api
Response: This is a mock response for testing purposes.

Steering decisions:
  proceed:

Attempt: Query p99 latency for checkout-api
Response: This is a mock response for testing purposes.

Steering decisions:
  proceed:

=== A named tool waits for a person ===

Run stopped: interrupted
Question: Approve the call to restart_service? restart_service needs human approval
Reviewer: approve
Tool result: Restarted Checkout
Response: This is a mock response for testing purposes.

Steering decisions:
  interrupt: Tool 'restart_service' requires human approval
  proceed: approved by a person

Run stopped: interrupted
Question: Approve the call to restart_service? restart_service needs human approval
Reviewer: deny: no restarts while the incident review is open
Tool result: NOT APPROVED: restart_service was not performed. The reviewer's response: deny: no restarts while the incident review is open
Response: This is a mock response for testing purposes.

Steering decisions:
  interrupt: Tool 'restart_service' requires human approval
```
<!-- notebook-output:end -->

## See also

- [Interrupts](../concepts/interrupts.md#a-hook-that-holds-a-call) — how a
  hook holds a call, and what each answer to `resume` does.
- [Safety, guardrails, and steering](../concepts/safety.md#steering-a-second-model-judges-every-tool-call)
  — why steering is advisory, and when to reach for `gate_tool` or
  `interrupt_tools` instead.
- [Control](../api/control.md#gating-a-tool) — `gate_tool`, which puts
  `admit()` in front of a tool: the structural gate the drawing shows.
- [Hooks](../concepts/hooks.md) — how `SteeringHook` plugs into the agent
  lifecycle.

## Source

??? note "Full source — `examples/notebook_68_steering.py`"

    ````python
    --8<-- "examples/notebook_68_steering.py"
    ````
