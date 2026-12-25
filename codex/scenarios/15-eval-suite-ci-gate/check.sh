#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_eval.py
$PY -m locus.cli eval run cases.json --agent app.py:agent --report check-report.json --min-pass-rate 1.0 > /dev/null \
  && echo "ok: locus eval run passes the suite on the module's agent"
$PY -m locus.cli eval gate check-report.json --baseline check-report.json > /dev/null \
  && echo "ok: locus eval gate accepts the report against itself"
$PY - <<'PYEOF'
from locus.evaluation import EvalGate, EvalReport, EvalRunner, load_cases
import app

cases = load_cases("cases.json")
assert [c.name for c in cases] == ["no_invented_figures"], [c.name for c in cases]
case = cases[0]
assert case.require_receipts and "query_metric" in case.expected_tools and "triage" in case.tags
baseline = EvalReport.load("check-report.json")
candidate = EvalRunner(agent=app.build_agent("98.2")).run(cases)
assert candidate.failed == 1, candidate.summary()
gate = EvalGate(min_pass_rate=1.0).check(candidate, baseline=baseline)
assert not gate.passed and any("regressed" in reason for reason in gate.reasons), gate.reasons
print("ok: an invented figure fails the receipts check and the gate names the regression")
PYEOF
