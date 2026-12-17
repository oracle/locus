#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_a2a.py
$PY - <<'PYEOF'
import asyncio

from fastapi.testclient import TestClient

import caller
import peer

card = TestClient(peer.app).get("/.well-known/agent-card.json")
assert card.status_code == 200, card.status_code
body = card.json()
assert body["name"] == "orders" and [s["id"] for s in body["skills"]] == ["order-status"], body
print("ok: the agent card names the agent and its skill")
assert asyncio.run(caller.card_name()) == "orders"
answer = asyncio.run(caller.ask("Where is ORD-7842?"))
assert "delivered" in answer, answer
print("ok: a peer's message comes back as a completed task")
PYEOF
