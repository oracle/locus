# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""LangGraph: langchain.agents.create_agent (create_react_agent before 1.0), with a scripted BaseChatModel."""

import importlib.metadata as md
from typing import Any
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from _common import report

try:
    from langchain.agents import create_agent as _make

    def make(model, tools):
        return _make(model, tools=tools, system_prompt="Be brief.")

    API = "langchain.agents.create_agent"
except ImportError:
    from langgraph.prebuilt import create_react_agent as _make

    def make(model, tools):
        return _make(model, tools, prompt="Be brief.")

    API = "langgraph.prebuilt.create_react_agent"

calls = {"n": 0}


@tool
def add(a: int, b: int) -> int:
    """Add two integers."""
    calls["n"] += 1
    return a + b


class Scripted(BaseChatModel):
    turns: list[Any]
    i: int = 0

    @property
    def _llm_type(self):
        return "scripted"

    def bind_tools(self, tools, **k):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **k):
        out = self.turns[self.i]
        self.i += 1
        return ChatResult(generations=[ChatGeneration(message=out)])


def call():
    return AIMessage(content="", tool_calls=[{"name": "add", "args": {"a": 2, "b": 2}, "id": "c1"}])


def construct():
    make(Scripted(turns=[AIMessage(content="done")]), [add])


def one_turn():
    r = make(Scripted(turns=[AIMessage(content="done")]), []).invoke(
        {"messages": [("user", "hello")]}
    )
    assert r["messages"][-1].content == "done"


def tool_turn():
    before = calls["n"]
    r = make(Scripted(turns=[call(), AIMessage(content="done")]), [add]).invoke(
        {"messages": [("user", "add 2 and 2")]}
    )
    assert r["messages"][-1].content == "done" and calls["n"] == before + 1


import sys

print("# langgraph api:", API, file=sys.stderr)
report("langgraph", md.version("langgraph"), "", construct, one_turn, tool_turn)
