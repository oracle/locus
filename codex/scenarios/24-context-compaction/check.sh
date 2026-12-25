#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_log_reader.py
grep -q "TieredCompaction" log_reader.py && echo "ok: the agent compacts in tiers"
$PY - <<'PYEOF'
import asyncio

from locus.testing import ScriptedModel, text, tool_call
import log_reader

turns = [tool_call("read_log", shard=i) for i in range(8)] + [text("db-07 timed out in every shard.")]
model = ScriptedModel(turns, context_window=6000)
compactions, message = asyncio.run(log_reader.run(model))
assert message == "db-07 timed out in every shard.", message
assert compactions and all(c.tokens_after < c.tokens_before for c in compactions), compactions
assert {c.tier for c in compactions} == {"clear_tool_results"}, {c.tier for c in compactions}
print("ok: eight large tool results fit a 6,000-token window by clearing old outputs")
results = [m.content or "" for m in model.received_messages[-1] if m.role == "tool"]
assert "db-07" in results[-1] and len(results[-1]) > 2000, "the newest result is whole"
assert any(len(r) < 300 for r in results[:-1]), "an older result became a stub"
print("ok: the newest tool result is whole and older ones are stubs")
PYEOF
