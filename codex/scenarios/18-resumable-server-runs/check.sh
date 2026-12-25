#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_service.py
$PY - <<'PYEOF'
from fastapi.testclient import TestClient

import service

AUTH = {"Authorization": "Bearer test-key"}


def ids(body):
    return [line for line in body.splitlines() if line.startswith("id:")]


with TestClient(service.make_app()) as client:
    assert client.post("/threads/t9/runs", json={"prompt": "Where is ord-4821?"}).status_code in (401, 403)
    print("ok: a run without the key is refused")
    run = client.post("/threads/t9/runs", json={"prompt": "Where is ord-4821?"}, headers=AUTH).json()
    events = client.get(f"/runs/{run['run_id']}/events", headers=AUTH).text
    assert ids(events)[0] == "id: 1" and events.rstrip().endswith("data: [DONE]"), events[-200:]
    status = client.get(f"/runs/{run['run_id']}", headers=AUTH).json()
    assert status["status"] == "completed" and "delivered" in status["message"], status
    print("ok: a background run streams to its end and reports completed")
    again = client.get(f"/runs/{run['run_id']}/events", headers={**AUTH, "Last-Event-ID": "2"}).text
    assert ids(again)[0] == "id: 3" and len(ids(again)) == len(ids(events)) - 2, ids(again)[:3]
    print("ok: a client that rejoins gets only the events it missed")
PYEOF
