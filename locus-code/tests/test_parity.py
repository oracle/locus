# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Tools loaded on demand, and long output kept whole."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call
from locus.tools import tool

from conftest import RecordingHost, say
from locus_code.engine import extras
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings


def server_tools(count: int) -> list[Any]:
    made = []
    for number in range(count):

        def lookup(query: str = "", _n: int = number) -> str:
            """Look something up."""
            return f"answer {_n}"

        made.append(
            tool(name=f"mcp__wiki__lookup_{number}", description=f"Look up topic {number}")(lookup)
        )
    return made


def test_a_few_server_tools_are_given_at_once_and_many_are_found_on_demand() -> None:
    few, many = server_tools(3), server_tools(13)

    assert not any(t.deferred for t in extras.on_demand(Settings(), few))
    assert all(t.deferred for t in extras.on_demand(Settings(), many))
    assert all(t.deferred for t in extras.on_demand(Settings(tool_search={"enabled": True}), few))
    assert not any(
        t.deferred for t in extras.on_demand(Settings(tool_search={"enabled": False}), many)
    )
    assert not any(t.deferred for t in extras.on_demand(Settings(tool_search={"above": 20}), many))
    assert not few[0].deferred, "the tools handed in are left as they were"


async def test_a_tool_held_back_is_found_loaded_and_called(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    offers: list[set[str]] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        offers.append({name for name in offered if name.startswith(("mcp__", "tool_search"))})
        if not results:
            return tool_call("tool_search", call_id="s1", arguments={"query": "lookup_7"})
        if len(results) == 1:
            return tool_call("mcp__wiki__lookup_7", call_id="c1", arguments={"query": "x"})
        return text(results[-1])

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    session._mcp_tools = server_tools(13)
    session._build()

    result = await session.prompt(say("look up topic 7"))

    assert offers[0] == {"tool_search"}, "none of the thirteen is described up front"
    assert "mcp__wiki__lookup_7" in offers[1], "the one that was found is offered next"
    assert result.text == "answer 7"
    assert host.by_tool("tool_search")[0].title.startswith("ToolSearch")
    await session.close()


async def test_output_too_long_to_show_is_kept_whole_and_read_back(
    project: Path, session: Session, host: RecordingHost
) -> None:
    command = "python3 -c \\\"print('a' * 20000 + 'MIDDLE' + 'b' * 20000)\\\""
    await session.prompt(say(f'json {{"tool": "bash", "args": {{"command": "{command}"}}}}'))

    (run,) = host.by_tool("bash")
    assert run.status == "completed"
    state = await session.agent.get_state(session.id)
    told = "".join(str(m.content or "") for m in state.messages if m.role == "tool")
    key = re.search(r"key=(\S+)", told)
    assert key is not None, "the result names the key of the whole output"
    stored = list(session.store.results_dir.glob("*.txt"))
    assert len(stored) == 1 and "MIDDLE" in stored[0].read_text()

    fetch = {"tool": "fetch_tool_result", "args": {"key": key.group(1), "offset": 19990}}
    await session.prompt(say("json " + json.dumps(fetch)))
    assert "MIDDLE" in host.text.split("Result:")[-1]
