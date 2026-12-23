#!/bin/bash
# Checks for this scenario. Runs from the project directory Codex built, after the run.
# Exit 0 means pass. Every line that starts with "ok:" is reported in the summary.
set -euo pipefail
PY=.venv/bin/python
$PY -m pytest -q test_consumer.py
$PY -c "import billing_server; print('ok: importing the server module starts nothing')"
$PY - <<'PYEOF'
import asyncio

from locus.integrations import MCPToolNotAllowedError

import consumer

answer = asyncio.run(consumer.invoice_status("INV-7"))
assert "paid" in answer, answer
print("ok: the consumer agent read the invoice through MCP")


async def narrowed():
    mcp = consumer.client()
    await mcp.connect()
    try:
        names = [tool.name if hasattr(tool, "name") else tool["name"] for tool in await mcp.list_tools()]
        assert names == ["lookup_invoice"], names
        try:
            await mcp.call_tool_result("run_agent", {"prompt": "hello"})
        except MCPToolNotAllowedError:
            return
        raise AssertionError("run_agent is outside the allow-list and must be refused")
    finally:
        await mcp.close()


asyncio.run(narrowed())
print("ok: the allow-list hides and refuses every other tool")
PYEOF
