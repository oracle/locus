#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_resilient.py
grep -q "FallbackChain" resilient.py && echo "ok: the agent runs on a fallback chain"
$PY - <<'PYEOF'
from locus.testing import ScriptedModel
import resilient

standby = ScriptedModel(["Answered by the standby."], repeat_last=True)
agent, chain, events = resilient.build(resilient.rate_limited(), standby)
answers = [agent.run_sync("Where is ORD-7842?").message for _ in range(3)]
assert answers == ["Answered by the standby."] * 3, answers
kinds = [event.kind for event in events]
assert kinds.count("fallback") == 2 and "skipped" in kinds, kinds
assert {event.reason for event in events if event.kind == "fallback"} == {"rate_limit"}
metrics = chain.metrics
assert metrics["primary"]["state"] == "open" and metrics["primary"]["failures"] == 2, metrics
assert metrics["standby"]["served"] == 3, metrics
print("ok: two rate-limited calls failed over, then the open breaker skipped the primary")
healthy = ScriptedModel(["Answered by the primary."], repeat_last=True)
spare = ScriptedModel(["Answered by the standby."], repeat_last=True)
agent, chain, events = resilient.build(healthy, spare)
assert agent.run_sync("Where is ORD-7842?").message == "Answered by the primary."
assert spare.call_count == 0
print("ok: a healthy primary keeps the standby idle")
PYEOF
