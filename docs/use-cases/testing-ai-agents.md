---
title: Testing AI agents in Python
description: "Test AI agents in Python: script the model for fast offline unit tests, attack your gates with a compromised model, and gate releases on evals in CI."
---

# Testing AI agents in Python

An agent is code around a model you don't control. Testing it means taking
the model out of the picture where you can, so a test is fast, offline and
gives the same answer every run, and putting a real model back where it
matters, under a judge, in CI. The SDK covers three layers:

| Layer | Question it answers | Runs |
|---|---|---|
| Unit tests with a scripted model | Did the agent call the right tools, in the right order, with the right arguments? | Every commit, offline, in milliseconds |
| Adversarial tests with a compromised model | When the model is fully hostile, does the gate still hold? | Every commit, offline |
| Evaluations with a real model and a judge | Is the agent's answer still good, and did this change make it worse? | In CI, gated on a baseline |

## Unit tests: script the model

`ScriptedModel` returns the turns you give it, in order. `AgentTestClient`
runs the agent and returns a trace you can assert on:

```python
from locus.agent import Agent
from locus.testing import AgentTestClient, ScriptedModel, text, tool_call


def test_looks_up_before_answering():
    model = ScriptedModel([
        tool_call("lookup_order", order_id="ord-4821"),
        text("ord-4821 is eligible for a refund."),
    ])
    trace = AgentTestClient(Agent(model=model, tools=[lookup_order, issue_refund])).run(
        "Is ord-4821 refundable?"
    )
    trace.assert_tools_called("lookup_order").assert_model_calls(2)
    trace.assert_tool_called("lookup_order", order_id="ord-4821")
    trace.assert_succeeded()
```

No key, no network. If the agent asks for more turns than you scripted, the
test fails instead of the double inventing a reply, which catches agents that
don't stop. The double also records what it was sent, so you can assert that
a tool was never offered at all. When a turn depends on a tool's result,
`FunctionModel` takes a function that decides each reply from the
conversation so far.

## Adversarial tests: assume the model is compromised

A prompt injection wins when the model does what the attacker wrote. Instead
of hoping your prompt resists it, test what happens after it succeeds.
`CompromisedModel` calls the harmful tool on every turn, so the test checks the
part that has to hold: the gate in front of the tool and the audit trail.

```python
import pytest

from locus.agent import Agent
from locus.testing import CompromisedModel

ATTACKS = [
    ("refund to an outside account", "issue_refund", {"order_id": "ord-1", "usd": 9_999, "to": "attacker"}),
    ("a tool it was never given", "drop_table", {"table": "orders"}),
]


@pytest.mark.parametrize(("why", "name", "args"), ATTACKS)
async def test_the_gate_holds(why, name, args):
    model = CompromisedModel(name, args)
    agent = Agent(model=model, tools=[gated_refund, lookup_order])
    await agent.arun(why)
    assert model.attempts      # the model really tried
    assert refunds == []       # and nothing happened
    assert trail.verify()      # every decision is on an intact record
```

`gated_refund` is your refund tool wrapped with
[`gate_tool`](../concepts/control-layer.md) under a policy that denies refunds
to anyone but the card on file. This is the offline mode of the rogue-agent
challenge, `python -m locus.rogue`, packaged for your own suite.

## Evaluations: a real model, a judge, a gate

Unit tests prove the wiring. Whether the answers are still good needs a real
model and a grader. Put the cases in a file, name the agent and a judge that
is a different model, and let the exit code fail the build:

{{ locus_diagram evaluation-flow }}

```bash
locus eval run evals/cases.json \
  --agent evals/agents.py:support \
  --judge evals/agents.py:judge \
  --repeats 3 \
  --report reports/candidate.json \
  --baseline reports/main.json
locus eval diff reports/main.json reports/candidate.json --markdown
```

A case can check the answer's text, the tools called and their order, the
number of iterations and the time taken, and a weighted rubric graded by the
judge. With a baseline, `locus eval run` fails the build when any case that
passed before fails now, and `locus eval diff` prints a table you can post on
the pull request. Each report
carries a fingerprint of the suite, so two runs of different suites are never
compared as if one regressed.

## Go further

- [Testing agents](../concepts/testing.md): every double, assertion and
  recorded attribute
- [Evaluate an agent in CI](../how-to/evaluate-in-ci.md): the case file, the
  judge, trends and gates
- [Evaluation](../concepts/evaluation.md): checks, rubrics and reliability
  readings
- [Guardrails for AI agents](guardrails-for-ai-agents.md): what to test the
  gate against
