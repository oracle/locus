# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""CrewAI: Agent.kickoff, with a scripted BaseLLM answering in the ReAct text format; telemetry off."""

import importlib.metadata as md
import os

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
from crewai import Agent
from crewai.llms.base_llm import BaseLLM
from crewai.tools import tool
from _common import report

calls = {"n": 0}


@tool("add")
def add(a: int, b: int) -> int:
    """Add two integers."""
    calls["n"] += 1
    return a + b


class Scripted(BaseLLM):
    def __init__(self, turns):
        super().__init__(model="scripted")
        self.turns = list(turns)
        self.i = 0

    def call(self, messages, tools=None, callbacks=None, available_functions=None, **kw):
        out = self.turns[self.i]
        self.i += 1
        return out

    def supports_function_calling(self):
        return False


FINAL = "Thought: I now know the final answer\nFinal Answer: done"
CALL = 'Thought: I should add.\nAction: add\nAction Input: {"a": 2, "b": 2}'


def agent(turns, tools):
    return Agent(
        role="helper",
        goal="Be brief.",
        backstory="A brief helper.",
        llm=Scripted(turns),
        tools=tools,
        verbose=False,
    )


def construct():
    agent([FINAL], [add])


def one_turn():
    r = agent([FINAL], []).kickoff("hello")
    assert r.raw == "done", r.raw


def tool_turn():
    before = calls["n"]
    r = agent([CALL, FINAL], [add]).kickoff("add 2 and 2")
    assert r.raw == "done" and calls["n"] == before + 1, (r.raw, calls["n"] - before)


report("crewai", md.version("crewai"), "", construct, one_turn, tool_turn, n=200)
