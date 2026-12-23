#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_support_flow.py
$PY - <<'PYEOF'
import asyncio

from locus.multiagent import HandoffReason
import support_flow

result = asyncio.run(support_flow.brief("Why did checkout slow down?"))
assert result.success and len(result.outputs) == 2, result
assert result.final_output.startswith("Status: deploy-77"), result.final_output
print("ok: the pipeline ran both steps in order")
handed = asyncio.run(support_flow.escalate("Customer reports a duplicate charge on ord-4821."))
assert handed.success and "refunded" in handed.output, handed
print("ok: the escalation reached the second tier")
manager, l1, l2 = support_flow.build_manager()
missing = asyncio.run(manager.execute_handoff(
    source_agent=l1, target_agent_id="no-such-agent", reason=HandoffReason.ESCALATION, task="x", findings={},
))
assert not missing.success and missing.error, missing
print("ok: a handoff to an unknown agent fails with an error")
PYEOF
