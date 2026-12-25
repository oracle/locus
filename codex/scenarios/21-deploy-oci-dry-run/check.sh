#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_deploy.py
$PY -m locus.cli deploy plan deploy --dry-run | grep -q "terraform -chdir=terraform/container-instances plan" \
  && echo "ok: the dry-run plan names the target's Terraform root"
$PY -m locus.cli deploy apply deploy --dry-run | grep -q "docker build" \
  && echo "ok: the dry-run apply builds the image before it applies"
LOCUS_MODEL=mock LOCUS_SERVER_ALLOW_UNAUTHENTICATED=1 $PY - <<'PYEOF'
import importlib.util
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

settings = yaml.safe_load(Path("deploy/locus-deploy.yaml").read_text())
assert settings["target"] == "container-instances" and settings["name"] == "support-agent", settings
assert settings["region"] == "us-chicago-1"
assert settings["variables"]["allow_unauthenticated"] is True, settings["variables"]
print("ok: the deployment file names the target, the region and an unauthenticated server")
spec = importlib.util.spec_from_file_location("deploy_server", "deploy/app/server.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
assert TestClient(module.app).get("/health").status_code == 200
source = Path("deploy/app/server.py").read_text()
assert "def lookup_order" in source, "server.py defines the lookup_order tool"
assert source.count("lookup_order") >= 3, "the tool is given to the agent on the mock model and on the real one"
print("ok: the deployed app starts on the mock model with the order tool")
PYEOF
