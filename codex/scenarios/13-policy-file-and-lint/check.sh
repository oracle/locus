#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_refund_gate.py
$PY -m locus.cli policy lint policy.yaml > /dev/null && echo "ok: the policy file lints clean"
$PY -m locus.cli policy explain policy.yaml --expect require_human > /dev/null \
  --action '{"name": "issue_refund", "kind": "payment", "environment": "staging"}' \
  && echo "ok: a staging payment is held"
$PY -m locus.cli policy explain policy.yaml --expect deny > /dev/null \
  --action '{"name": "issue_refund", "kind": "payment", "environment": "staging", "tags": ["prohibited"]}' \
  && echo "ok: a prohibited payment is denied"
$PY -m locus.cli policy explain policy.yaml --expect allow > /dev/null \
  --action '{"name": "lookup_order", "kind": "read", "environment": "staging"}' \
  && echo "ok: a staging lookup is allowed"
$PY - <<'PYEOF'
from locus import Agent
from locus.testing import ScriptedModel, text, tool_call
import refund_gate

tools, trail, watcher = refund_gate.make_tools("production")
assert type(watcher).__name__ == "PolicyWatcher", type(watcher).__name__
model = ScriptedModel([tool_call("issue_refund", order_id="ORD-1", amount_usd=20.0), text("Done.")])
Agent(model=model, tools=tools, reflexion=False, grounding=False).run_sync("Refund ORD-1.")
record = trail.records()[-1].payload
assert record["outcome"] == "require_human", record["outcome"]
assert record.get("policy_hash") == watcher.hash, "the decision names the policy it was made under"
assert not refund_gate.REFUNDS, "a held refund does not run"
assert trail.verify()
print("ok: a production refund is held under the file's policy and the chain verifies")
PYEOF
