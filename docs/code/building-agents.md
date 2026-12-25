---
description: "Locus Code builds agents on the Locus SDK: it reads the SDK's guide and source for the installed version, writes the agent, asks before each change and runs it."
---

# Building agents on the SDK

Locus Code is built on the Locus SDK, and it knows the SDK it runs on. Ask
for an agent and it writes one on the SDK, then runs it.

## One request, one agent

You need:

- an empty project whose Python environment has `locus-sdk`. With
  `locus-sdk` 6.11.2 or later in the environment, `locus` goes on starting
  Locus Code. With an earlier one, type `locus-code`.
- the model's sign-in in the environment of the shell that starts `locus`.
  The agent that is written runs as a program of its own, and does not use
  the sign-in that `locus login` stored. For OCI Generative AI, set
  `OCI_PROFILE` and `OCI_REGION`, as in
  [Without the questions](connect.md#without-the-questions).
- for a program on a provider's key, one more step. A key variable in your
  shell, such as `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`, is not passed to
  the commands the agent runs. Name it under `env` in the settings, or run
  the program yourself.

Without the sign-in the program stops with
`ValueError: OCIChatCompletionsModel: specify exactly one auth mode`.

Then ask:

```text
Build a Locus agent in agent.py with an order-status lookup tool on
oci:openai.gpt-oss-120b, then run it: where is order A-1042?
```

Locus Code loads the SDK's guide, checks the installed version, reads the
reference on agents and tools, and writes the file. It asks before the file
is created and before each command. This is the file it wrote:

```python
from __future__ import annotations

import sys

from locus import Agent, tool


ORDERS = {
    "A-1042": {
        "order_id": "A-1042",
        "status": "out_for_delivery",
        "location": "local delivery truck 18",
        "eta": "today by 6:00 PM",
    },
    "A-1039": {
        "order_id": "A-1039",
        "status": "delivered",
        "location": "front porch",
        "eta": "delivered yesterday at 2:14 PM",
    },
    "B-2044": {
        "order_id": "B-2044",
        "status": "processing",
        "location": "fulfillment center",
        "eta": "ships tomorrow",
    },
}


@tool(read_only=True)
def lookup_order(order_id: str) -> dict:
    """Return the current shipping status and location for an order."""
    normalized = order_id.strip().upper()
    return ORDERS.get(
        normalized,
        {
            "order_id": normalized,
            "status": "not_found",
            "location": None,
            "eta": None,
        },
    )


agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=[lookup_order],
    system_prompt="Answer customer order-status questions using lookup_order.",
)


if __name__ == "__main__":
    prompt = " ".join(sys.argv[1:]) or "Where is order A-1042?"
    result = agent.run_sync(prompt)
    print(result.message)
```

Then it ran it:

```bash
python agent.py "Where is order A-1042?"
```

```text
Order A-1042 is out for delivery on local delivery truck 18. ETA: today by 6:00 PM.
```

A model writes the file, so the code differs from one run to the next. What
stays the same is where it comes from: the SDK's own guide and source.

## One request, a team

This is one request, made in a project that holds an on-call runbook and
what was collected during an incident: logs, metrics, the deploy history.

```text
Build an incident war room on Locus in war_room.py, on oci:openai.gpt-oss-120b:
three specialists read the logs, the metrics and the deploys in parallel,
a commander names the root cause, and the rollback is held for a person.
Then run it on telemetry/.
```

Locus Code read the guide's references on the multi-agent shapes and the
control layer, checked signatures in the installed SDK, and wrote one file.
Three parts of it carry the request.

The specialists run side by side, each with one read-only tool:

```python
pipeline = ParallelPipeline(
    agents=[logs_specialist, metrics_specialist, deploys_specialist],
    merge_strategy="concatenate",
    separator="\n\n---\n\n",
)
```

The rollback goes through the [admission gate](../concepts/control-layer.md),
which holds a production change for a person:

```python
gated_rollback = gate_tool(
    rollback,
    policy=ControlPolicy(
        require_verification_score=0.0,
        require_human_for=frozenset({"rollback", "production_change"}),
    ),
    action=rollback_action,
    trail=trail,
    approval=approvals,
    on_refusal="interrupt",
    principal="war-room-agent",
    approval_context={"incident": "checkout-oncall"},
)
```

The commander is the only agent that holds that tool. Its run ends at the
rollback call and is checkpointed, so the hold outlives the process:

```python
commander = Agent(
    model=MODEL,
    tools=[gated_rollback],
    system_prompt=(
        "You are the incident commander. Name the root cause from the specialist evidence, "
        "cite logs, metrics, and deploys, and if the evidence supports it call rollback exactly once. "
        "A rollback is a production change and must be held for a person; do not claim it completed unless the tool says it did."
    ),
    termination=ToolCalled("rollback"),
    checkpointer=checkpointer,
    reflexion=False,
    grounding=False,
    max_iterations=6,
)
```

??? example "The whole file, as it was written"

    ```python
    import argparse
    import asyncio
    import csv
    import json
    from pathlib import Path

    from locus import Agent, tool
    from locus.agent import ParallelPipeline
    from locus.control import Action, AuditTrail, ControlPolicy, FileApprovals, gate_tool, pending_holds
    from locus.core.termination import ToolCalled
    from locus.memory.backends.file import FileCheckpointer

    MODEL = "oci:openai.gpt-oss-120b"
    APPROVALS_PATH = "war_room_approvals.json"
    CHECKPOINTS_PATH = ".war_room_checkpoints"
    THREAD_ID = "checkout-war-room"

    trail = AuditTrail()
    approvals = FileApprovals(APPROVALS_PATH)
    checkpointer = FileCheckpointer(CHECKPOINTS_PATH)


    @tool(read_only=True)
    def read_logs(telemetry_dir: str) -> str:
        """Read checkout incident logs from telemetry/logs.jsonl."""
        path = Path(telemetry_dir) / "logs.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return "\n".join(
            f"{event['ts']} {event['service']} {event['level']}: {event['msg']}"
            for event in events
        )


    @tool(read_only=True)
    def read_metrics(telemetry_dir: str) -> str:
        """Read checkout incident metrics from telemetry/metrics.csv."""
        path = Path(telemetry_dir) / "metrics.csv"
        rows = list(csv.DictReader(path.read_text().splitlines()))
        return "\n".join(json.dumps(row, sort_keys=True) for row in rows)


    @tool(read_only=True)
    def read_deploys(telemetry_dir: str) -> str:
        """Read checkout incident deploy history from telemetry/deploys.json."""
        path = Path(telemetry_dir) / "deploys.json"
        deploys = json.loads(path.read_text())
        return "\n".join(json.dumps(deploy, sort_keys=True) for deploy in deploys)


    @tool(idempotent=True)
    def rollback(service: str, current_version: str, target_version: str, reason: str) -> str:
        """Rollback a production service to a previous version."""
        return f"rolled back {service} from {current_version} to {target_version}: {reason}"


    def rollback_action(name: str, kwargs: dict) -> Action:
        return Action(
            name=name,
            asset=kwargs.get("service", ""),
            kind="deployment",
            environment="production",
            tags=frozenset({"rollback", "production_change"}),
            blast_radius=2,
        )


    gated_rollback = gate_tool(
        rollback,
        policy=ControlPolicy(
            require_verification_score=0.0,
            require_human_for=frozenset({"rollback", "production_change"}),
        ),
        action=rollback_action,
        trail=trail,
        approval=approvals,
        on_refusal="interrupt",
        principal="war-room-agent",
        approval_context={"incident": "checkout-oncall"},
    )

    logs_specialist = Agent(
        model=MODEL,
        tools=[read_logs],
        system_prompt=(
            "You are the log specialist in an incident war room. "
            "Call read_logs exactly once, then summarize only log evidence: timeline, affected service, and errors."
        ),
        reflexion=False,
        grounding=False,
        max_iterations=4,
    )

    metrics_specialist = Agent(
        model=MODEL,
        tools=[read_metrics],
        system_prompt=(
            "You are the metrics specialist in an incident war room. "
            "Call read_metrics exactly once, then summarize only metric evidence: latency, error rate, saturation, and healthy services."
        ),
        reflexion=False,
        grounding=False,
        max_iterations=4,
    )

    deploys_specialist = Agent(
        model=MODEL,
        tools=[read_deploys],
        system_prompt=(
            "You are the deploy specialist in an incident war room. "
            "Call read_deploys exactly once, then summarize only deployment evidence: relevant changes and rollback target."
        ),
        reflexion=False,
        grounding=False,
        max_iterations=4,
    )

    commander = Agent(
        model=MODEL,
        tools=[gated_rollback],
        system_prompt=(
            "You are the incident commander. Name the root cause from the specialist evidence, "
            "cite logs, metrics, and deploys, and if the evidence supports it call rollback exactly once. "
            "A rollback is a production change and must be held for a person; do not claim it completed unless the tool says it did."
        ),
        termination=ToolCalled("rollback"),
        checkpointer=checkpointer,
        reflexion=False,
        grounding=False,
        max_iterations=6,
    )


    async def run_war_room(telemetry_dir: str) -> None:
        pipeline = ParallelPipeline(
            agents=[logs_specialist, metrics_specialist, deploys_specialist],
            merge_strategy="concatenate",
            separator="\n\n---\n\n",
        )
        task_map = {
            0: f"Read logs in {telemetry_dir} for the checkout incident.",
            1: f"Read metrics in {telemetry_dir} for the checkout incident.",
            2: f"Read deploys in {telemetry_dir} for the checkout incident.",
        }
        specialist_result = await pipeline.run(
            f"Investigate the checkout incident using telemetry in {telemetry_dir}.",
            task_map=task_map,
        )
        print("specialists_success", specialist_result.success)
        for index, output in enumerate(specialist_result.outputs, start=1):
            print(f"specialist_{index}", output.replace("\n", " "))

        commander_prompt = (
            "Runbook: name the cause from evidence: logs, metrics and deploys, each read on its own. "
            "Rollback is a production change; propose it and hold it for a person.\n\n"
            f"Specialist evidence:\n{specialist_result.final_output}\n\n"
            "Name the root cause and call rollback if warranted."
        )
        commander_result = await commander.arun(commander_prompt, thread_id=THREAD_ID)
        print("commander_stop", commander_result.stop_reason)
        print("commander", (commander_result.message or "").replace("\n", " "))

        holds = await pending_holds(checkpointer, THREAD_ID)
        for hold in holds:
            print(f"rollback_held approval_id={hold.approval_id} action={hold.action} asset={hold.asset}")
        print("audit_chain_valid", trail.verify())


    def main() -> None:
        parser = argparse.ArgumentParser(description="Run the checkout incident war room.")
        parser.add_argument("telemetry_dir", nargs="?", default="telemetry")
        args = parser.parse_args()
        asyncio.run(run_war_room(args.telemetry_dir))


    if __name__ == "__main__":
        main()
    ```

Then it ran it:

```bash
python war_room.py telemetry
```

```text
specialists_success True
specialist_1 Log evidence summary: … `checkout-api` experienced checkout failures due to exhaustion of its payments client connection pool after deploy `v412`.
specialist_2 Metric evidence for checkout incident: … `checkout-api` payments pool became fully saturated at **4/4 in use** from 14:02–14:05; before that it was **9–11/32**. …
specialist_3 Deployment evidence for checkout incident: … Notable config change: **pool size reduced from 32 to 4** … **Rollback target:** `checkout-api` **v411**
commander_stop interrupted
commander Approve rollback on checkout-api? blast radius 2 exceeds the maximum 1; labels ['production_change', 'rollback'] require human approval
rollback_held approval_id=appr-c79f2e2a1cfe2a87-1 action=rollback asset=checkout-api
audit_chain_valid True
```

The three specialist lines are shortened here. The rollback did not run: the
commander asked for `checkout-api` to go back from `v412` to `v411`, the gate
held the call for a person, and the request waits in the approvals file with
the commander's reason. [The control layer](../concepts/control-layer.md)
describes the stores a hold can wait in and how a held run is picked up.

## What it reads

The agent does not answer questions about Locus from memory. It reads three
sources, all read-only:

| Source | What it is | Works offline |
|---|---|---|
| The guide | the `locus` skill the installed `locus-sdk` ships, with its reference files | yes |
| The source | the installed SDK's own code, the final word on a signature | yes |
| The documentation | this site: guides, how-tos, notebooks, the API reference | no |

- The guide is in force without being asked for in a turn that names Locus,
  and in every turn of a project that depends on `locus-sdk`.
- The guide and the source are those of the installed SDK, so what the agent
  writes matches the version the project runs on.
- The documentation index is downloaded once a day and searched on the
  machine: a query is not sent anywhere.

[Knowledge of Locus](tools.md#knowledge-of-locus) has the settings.

## What to ask for

The SDK's parts are the vocabulary. Name the part and Locus Code builds on it:

| Ask for | It builds on |
|---|---|
| a tool that changes something, held for a person above a limit | the [admission gate](../concepts/control-layer.md) |
| a pipeline, an orchestrator with specialists, a swarm, a graph | the [multi-agent shapes](../concepts/multi-agent.md) |
| answers from your documents | [RAG](../concepts/rag.md) on Oracle Database 26ai |
| a conversation that survives a restart | [checkpointers](../concepts/checkpointers.md) |
| tests that run without a model | the SDK's [model doubles](../concepts/testing.md) |
| a service | the [agent server](../concepts/server.md) |

Say which model the agent should run on, as `provider:model`. Without one,
Locus Code looks at what the project and the environment offer before it
chooses.

## Where next

- [Working with the agent](working.md): subagents, saved workflows, loops,
  goals.
- [Permissions](permissions.md): what is asked, what runs, what is refused.
- [The Agent](../concepts/agent.md): the class every example on this site
  builds on.
