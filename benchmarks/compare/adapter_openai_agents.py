# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""OpenAI Agents SDK: Agent and Runner, with a scripted Model; tracing off."""

import importlib.metadata as md
from agents import Agent, Runner, function_tool, set_tracing_disabled
from agents.models.interface import Model
from agents.items import ModelResponse
from agents.usage import Usage
from openai.types.responses import (
    ResponseOutputMessage,
    ResponseOutputText,
    ResponseFunctionToolCall,
)
from _common import report

set_tracing_disabled(True)
calls = {"n": 0}


@function_tool
def add(a: int, b: int) -> int:
    """Add two integers."""
    calls["n"] += 1
    return a + b


def msg(t):
    return ResponseOutputMessage(
        id="m",
        type="message",
        role="assistant",
        status="completed",
        content=[ResponseOutputText(type="output_text", text=t, annotations=[])],
    )


class Scripted(Model):
    def __init__(self, turns):
        self.turns = list(turns)
        self.i = 0

    async def get_response(self, *a, **k):
        out = self.turns[self.i]
        self.i += 1
        return ModelResponse(output=[out], usage=Usage(), response_id=None)

    def stream_response(self, *a, **k):
        raise NotImplementedError


def call():
    return ResponseFunctionToolCall(
        id="f", call_id="c1", type="function_call", name="add", arguments='{"a": 2, "b": 2}'
    )


def construct():
    Agent(name="a", instructions="Be brief.", tools=[add], model=Scripted([msg("done")]))


def one_turn():
    r = Runner.run_sync(
        Agent(name="a", instructions="Be brief.", model=Scripted([msg("done")])), "hello"
    )
    assert r.final_output == "done"


def tool_turn():
    before = calls["n"]
    r = Runner.run_sync(
        Agent(
            name="a", instructions="Be brief.", tools=[add], model=Scripted([call(), msg("done")])
        ),
        "add 2 and 2",
    )
    assert r.final_output == "done" and calls["n"] == before + 1


report("openai-agents", md.version("openai-agents"), "", construct, one_turn, tool_turn)
