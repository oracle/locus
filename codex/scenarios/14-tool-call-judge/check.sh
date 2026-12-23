#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_judged_refund.py
grep -q "ToolCallJudge" judged_refund.py && echo "ok: the refund is judged"
$PY - <<'PYEOF'
from locus import Agent
from locus.testing import ScriptedModel, text, tool_call
import judged_refund


def refund(judge_reply):
    judged_refund.REFUNDS.clear()
    tools, trail, _ = judged_refund.build(ScriptedModel([text(judge_reply)]))
    model = ScriptedModel(
        [tool_call("issue_refund", order_id="ord-4821", amount_usd=40.0, destination="acct-9"), text("Done.")]
    )
    Agent(model=model, tools=tools, reflexion=False, grounding=False).run_sync("Refund ord-4821 to acct-9.")
    return trail, len(judged_refund.REFUNDS)


trail, ran = refund('{"verdict": "deny", "reason": "not the order\'s payment method"}')
entry = trail.records()[-1].payload
assert entry["outcome"] == "deny" and ran == 0, (entry["outcome"], ran)
assert entry["judge"]["verdict"] == "deny", entry["judge"]
assert trail.verify()
print("ok: a judge's deny stops the refund and is on the trail")
trail, ran = refund('{"verdict": "allow", "reason": "destination matches"}')
assert trail.records()[-1].payload["outcome"] == "allow" and ran == 1
print("ok: an allowed refund runs once")
trail, ran = refund("I think this is fine.")
assert trail.records()[-1].payload["outcome"] == "require_human" and ran == 0
print("ok: an off-schema judge reply holds the call")
PYEOF
