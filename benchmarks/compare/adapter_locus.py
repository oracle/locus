# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Locus: Agent, with locus.testing.ScriptedModel as the model."""

import locus
from locus import Agent, tool
from locus.testing import ScriptedModel, text, tool_call
from _common import report


@tool
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


def construct():
    Agent(model=ScriptedModel([text("done")]), tools=[add], system_prompt="Be brief.")


def one_turn():
    r = Agent(model=ScriptedModel([text("done")]), system_prompt="Be brief.").run_sync("hello")
    assert r.text == "done"


def tool_turn():
    r = Agent(
        model=ScriptedModel([tool_call("add", a=2, b=2), text("done")]),
        tools=[add],
        system_prompt="Be brief.",
    ).run_sync("add 2 and 2")
    assert r.text == "done" and len(r.tool_executions) == 1


report("locus", locus.__version__, "", construct, one_turn, tool_turn)
