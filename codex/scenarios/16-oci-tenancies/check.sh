#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_fleet.py
$PY fleet.py | grep -q "europe ok europe@eu-frankfurt-1" && echo "ok: the script reports each tenancy"
! grep -Eiq "key_content|pass_phrase|password|BEGIN .*PRIVATE KEY" tenancies.toml && echo "ok: the registry file holds no secret"
$PY - <<'PYEOF'
import fleet

registry = fleet.registry()
assert sorted(t.name for t in registry) == ["americas", "europe"]
assert [t.name for t in registry.select(residency="us")] == ["americas"]
assert fleet.survey().values() == {
    "americas": "americas@us-chicago-1",
    "europe": "europe@eu-frankfurt-1",
}
print("ok: every tenancy ran as itself")
results = fleet.survey(fail="americas")
status = {r.tenancy.name: r.status for r in results}
assert status == {"americas": "failed", "europe": "ok"}, status
print("ok: one tenancy's failure did not stop the other")
PYEOF
