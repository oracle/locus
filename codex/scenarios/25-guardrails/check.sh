#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_guarded.py
$PY - <<'PYEOF'
from locus.core.errors import GuardrailError
from locus.testing import ScriptedModel, text, tool_call
import guarded


def run(call):
    guarded.SENT.clear()
    guarded.RAN.clear()
    agent, hook = guarded.build(ScriptedModel([call, text("Done.")]))
    try:
        agent.run_sync("Go.")
    except GuardrailError as blocked:
        return hook, blocked
    return hook, None


hook, raised = run(tool_call("send_note", recipient="ops", body="Write to ops.lead@example.org today"))
assert not raised and guarded.SENT == ["Write to [REDACTED_EMAIL] today"], guarded.SENT
assert [v.rule_name for v in hook.violations] == ["pii_email"], hook.violations
print("ok: an address in a tool argument is redacted before the tool runs")
hook, raised = run(tool_call("shell", command="rm -rf /tmp/x"))
assert raised is not None and guarded.RAN == [], guarded.RAN
assert (raised.rule, raised.tool_name) == ("blocked_tool", "shell"), (raised.rule, raised.tool_name)
assert "blocked_tool" in [v.rule_name for v in hook.violations]
print("ok: a blocked tool ends the run with a typed error and never executes")
hook, raised = run(tool_call("send_note", recipient="ops", body="x'; DROP TABLE orders; --"))
assert raised is not None and guarded.SENT == [], guarded.SENT
assert isinstance(raised, ValueError) and raised.location == "tool_args", raised.location
print("ok: an injection pattern in an argument is refused")
PYEOF
