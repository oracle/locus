# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Anthropic SDK: the tool runner, with a scripted transport under the client.

The client is built once, as the SDK's documentation builds it; what is built
for each run is the runner.
"""

import importlib.metadata as md
import httpx2
from anthropic import Anthropic, DefaultHttpxClient, beta_tool
from _common import report

MODEL = "claude-opus-5-6"
calls = {"n": 0}
script = []


@beta_tool
def add(a: int, b: int) -> str:
    """Add two integers.

    Args:
        a: The first integer
        b: The second integer
    """
    calls["n"] += 1
    return str(a + b)


def message(block, stop_reason):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [block],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


TEXT = message({"type": "text", "text": "done"}, "end_turn")
CALL = message(
    {"type": "tool_use", "id": "toolu_1", "name": "add", "input": {"a": 2, "b": 2}}, "tool_use"
)
scripted = httpx2.MockTransport(lambda request: httpx2.Response(200, json=script.pop(0)))
client = Anthropic(api_key="not-a-key", http_client=DefaultHttpxClient(transport=scripted))


def runner(tools, prompt, turns):
    script[:] = turns
    return client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=1024,
        system="Be brief.",
        tools=tools,
        messages=[{"role": "user", "content": prompt}],
    )


def construct():
    runner([add], "hello", [TEXT])


def one_turn():
    assert runner([], "hello", [TEXT]).until_done().content[0].text == "done"


def tool_turn():
    before = calls["n"]
    final = runner([add], "add 2 and 2", [CALL, TEXT]).until_done()
    assert final.content[0].text == "done" and calls["n"] == before + 1 and not script


report("anthropic", md.version("anthropic"), "", construct, one_turn, tool_turn)
