#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_approvals.py
$PY - <<'PYEOF'
import asyncio

from locus.core.events import InterruptEvent, TerminateEvent
from locus.testing import ScriptedModel, text, tool_call
import approvals


def paused():
    approvals.REFUNDS.clear()
    model = ScriptedModel(
        [
            tool_call("lookup_order", order_id="ord-7"),
            tool_call("issue_refund", order_id="ord-7", amount=25.0),
            text("Handled."),
        ]
    )
    agent = approvals.build(model)
    return agent, model


async def run(agent, prompt):
    return [event async for event in agent.run(prompt)]


async def resume(agent, answer):
    return [event async for event in agent.resume(answer)]


def tool_results(model):
    return [
        m.content or ""
        for m in model.received_messages[-1]
        if getattr(m.role, "value", m.role) == "tool"
    ]


agent, model = paused()
result = agent.run_sync("Refund ord-7.")
assert result.stop_reason == "interrupted" and not result.success, result.stop_reason
assert "issue_refund" in result.message, result.message
assert approvals.REFUNDS == [], approvals.REFUNDS
print("ok: run_sync reports the pause and the refund has not run")

agent, model = paused()
events = asyncio.run(run(agent, "Refund ord-7."))
pause = events[-1]
assert isinstance(pause, InterruptEvent), type(pause).__name__
assert pause.options == ["approve", "deny"], pause.options
assert pause.metadata["tool"] == "issue_refund", pause.metadata
assert pause.metadata["arguments"] == {"order_id": "ord-7", "amount": 25.0}, pause.metadata
events = asyncio.run(resume(agent, "approve"))
assert approvals.REFUNDS == [("ord-7", 25.0)], approvals.REFUNDS
assert isinstance(events[-1], TerminateEvent) and events[-1].final_message == "Handled."
print("ok: an approval performs the held call once and the run completes")

agent, model = paused()
asyncio.run(run(agent, "Refund ord-7."))
events = asyncio.run(resume(agent, "deny"))
assert approvals.REFUNDS == [], approvals.REFUNDS
assert tool_results(model)[-1].startswith("NOT APPROVED"), tool_results(model)
assert isinstance(events[-1], TerminateEvent)
print("ok: a refusal is never performed and the model is told")
PYEOF
