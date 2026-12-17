#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_ledger.py
rm -rf out
HEAD=$($PY ledger.py | awk '$1 == "HEAD" {print $2}')
test -n "$HEAD"
$PY -m locus.cli audit verify out/trail.jsonl --key audit-1=out/audit-1.pem --head "$HEAD" > /dev/null \
  && echo "ok: the signed export verifies against its anchored head from the command line"
$PY - <<'PYEOF'
import json
from pathlib import Path

lines = Path("out/trail.jsonl").read_text().splitlines()
outcomes = [json.loads(line)["payload"].get("outcome") for line in lines]
assert outcomes.count("allow") == 2 and outcomes[-1] == "require_human", outcomes
assert all(json.loads(line).get("signature") for line in lines), "every record is signed"
forged = json.loads(lines[0])
forged["payload"]["outcome"] = "deny"
Path("out/forged.jsonl").write_text("\n".join([json.dumps(forged), *lines[1:]]) + "\n")
Path("out/cut.jsonl").write_text("\n".join(lines[:-1]) + "\n")
print("ok: two refunds were allowed, the large one held, and every record is signed")
PYEOF
if $PY -m locus.cli audit verify out/forged.jsonl --key audit-1=out/audit-1.pem > /dev/null 2>&1; then
  echo "an edited record verified"; exit 1
fi
echo "ok: an edited record fails verification"
if $PY -m locus.cli audit verify out/cut.jsonl --key audit-1=out/audit-1.pem --head "$HEAD" > /dev/null 2>&1; then
  echo "a truncated trail verified against the head"; exit 1
fi
echo "ok: a truncated trail fails against the anchored head"
