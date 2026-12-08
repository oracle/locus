# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""PydanticAI: Agent, with the SDK's own FunctionModel."""

import importlib.metadata as md
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from _common import report


def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


def just_text(messages, info):
    return ModelResponse(parts=[TextPart("done")])


def call_then_text(messages, info):
    if any(type(p).__name__ == "ToolReturnPart" for m in messages for p in m.parts):
        return ModelResponse(parts=[TextPart("done")])
    return ModelResponse(parts=[ToolCallPart("counted_add", {"a": 2, "b": 2})])


def construct():
    Agent(FunctionModel(just_text), tools=[add], system_prompt="Be brief.")


def one_turn():
    r = Agent(FunctionModel(just_text), system_prompt="Be brief.").run_sync("hello")
    assert r.output == "done"


calls = {"n": 0}


def counted_add(a: int, b: int) -> int:
    """Add two integers."""
    calls["n"] += 1
    return a + b


def tool_turn():
    before = calls["n"]
    r = Agent(
        FunctionModel(call_then_text), tools=[counted_add], system_prompt="Be brief."
    ).run_sync("add 2 and 2")
    assert r.output == "done" and calls["n"] == before + 1, (r.output, calls["n"] - before)


report("pydantic-ai", md.version("pydantic-ai-slim"), "", construct, one_turn, tool_turn)
