# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Google ADK: LlmAgent on an InMemoryRunner, with a scripted BaseLlm."""

import asyncio
import importlib.metadata as md
from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import InMemoryRunner
from google.genai import types
from _common import report

calls = {"n": 0}


def add(a: int, b: int) -> int:
    """Add two integers."""
    calls["n"] += 1
    return a + b


class Scripted(BaseLlm):
    turns: list = []
    i: int = 0

    async def generate_content_async(self, llm_request, stream=False):
        part = self.turns[self.i]
        self.i += 1
        yield LlmResponse(content=types.Content(role="model", parts=[part]))


def said(t):
    return types.Part(text=t)


def call():
    return types.Part(function_call=types.FunctionCall(name="add", args={"a": 2, "b": 2}))


def agent(turns, tools):
    return LlmAgent(
        name="a",
        model=Scripted(model="scripted", turns=turns),
        instruction="Be brief.",
        tools=tools,
    )


async def _run(a, prompt):
    runner = InMemoryRunner(agent=a, app_name="bench")
    session = await runner.session_service.create_session(app_name="bench", user_id="u")
    last = ""
    async for event in runner.run_async(
        user_id="u",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part(text=prompt)]),
    ):
        if event.content and event.content.parts and event.content.parts[0].text:
            last = event.content.parts[0].text
    return last


def construct():
    agent([said("done")], [add])


def one_turn():
    assert asyncio.run(_run(agent([said("done")], []), "hello")) == "done"


def tool_turn():
    before = calls["n"]
    assert (
        asyncio.run(_run(agent([call(), said("done")], [add]), "add 2 and 2")) == "done"
        and calls["n"] == before + 1
    )


report("google-adk", md.version("google-adk"), "", construct, one_turn, tool_turn, n=300)
