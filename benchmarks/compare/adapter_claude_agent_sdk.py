# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Claude Agent SDK: query() and ClaudeSDKClient, with a scripted Messages API on localhost.

The SDK runs its loop in a process of its own, so the model double is an
endpoint and not an object. That process gets an environment made here and
nothing else: an empty home, a placeholder key, the double as its API and as
its proxy, and no settings from disk. A turn of ``query()`` starts the
process; the session kept open is measured beside it.
"""

import asyncio
import atexit
import importlib.metadata as md
import os
import shutil
import tempfile
from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    create_sdk_mcp_server,
    query,
    tool,
)
import _messages_stub as double
from _common import measure, report

URL = double.start()
HOME = tempfile.mkdtemp(prefix="agent-sdk-bench-")
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
kept = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
os.environ.clear()
os.environ.update(
    kept,
    HOME=HOME,
    TMPDIR=HOME,
    CLAUDE_CONFIG_DIR=f"{HOME}/config",
    ANTHROPIC_API_KEY="not-a-key",
    ANTHROPIC_BASE_URL=URL,
    HTTPS_PROXY=URL,
    HTTP_PROXY=URL,
    NO_PROXY="127.0.0.1,localhost",
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    DISABLE_TELEMETRY="1",
    DISABLE_AUTOUPDATER="1",
    DISABLE_ERROR_REPORTING="1",
    CLAUDE_CODE_SKIP_PROMPT_HISTORY="1",
    CLAUDE_CODE_DISABLE_TERMINAL_TITLE="1",
    ENABLE_TOOL_SEARCH="false",
)
calls = {"n": 0}


@tool("add", "Add two integers.", {"a": int, "b": int})
async def add(args):
    calls["n"] += 1
    return {"content": [{"type": "text", "text": str(args["a"] + args["b"])}]}


def options(tools):
    served = {"calc": create_sdk_mcp_server(name="calc", tools=tools)} if tools else {}
    return ClaudeAgentOptions(
        system_prompt="Be brief.",
        tools=[],
        mcp_servers=served,
        allowed_tools=[double.TOOL] if tools else [],
        setting_sources=[],
        cwd=HOME,
    )


async def _result(messages):
    last = None
    async for message in messages:
        if isinstance(message, ResultMessage):
            last = message.result
    return last


def construct():
    options([add])


def one_turn():
    assert asyncio.run(_result(query(prompt="hello", options=options([])))) == "done"


def tool_turn():
    before = calls["n"]
    said = asyncio.run(_result(query(prompt="add 2 and 2", options=options([add]))))
    assert said == "done" and calls["n"] == before + 1, (said, calls["n"] - before)


def session(loop, tools, prompt, expect_calls):
    """Consecutive turns of one open session: the process starts once, before the clock."""
    client = ClaudeSDKClient(options=options(tools))
    loop.run(client.connect())

    async def ask():
        await client.query(prompt)
        return await _result(client.receive_response())

    def turn():
        before = calls["n"]
        assert loop.run(ask()) == "done" and calls["n"] == before + expect_calls

    timed = measure(turn, 30, warmup=3)
    loop.run(client.disconnect())
    return timed


with asyncio.Runner() as loop:
    open_session = {
        "one_turn": session(loop, [], "hello", 0),
        "tool_call_plus_turn": session(loop, [add], "add 2 and 2", 1),
    }
report(
    "claude-agent-sdk",
    md.version("claude-agent-sdk"),
    "",
    construct,
    one_turn,
    tool_turn,
    n=30,
    warmup=3,
    construct_n=2000,
    extra={"session_kept_open": open_session},
)
assert double.requests["n"] > 0 and not double.elsewhere, double.elsewhere
