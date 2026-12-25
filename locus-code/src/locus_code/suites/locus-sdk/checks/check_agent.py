# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The agent the session built: both tools run through it, with the right results."""

from __future__ import annotations

from agent import build_agent
from locus import Agent
from locus.testing import ScriptedModel, text, tool_call
from locus_eval_common import by_tool, expect, failed, value_of

model = ScriptedModel(
    [
        tool_call("city_elevation", city="Denver"),
        tool_call("convert_temperature", value=100, from_unit="C"),
        tool_call("convert_temperature", value=32, from_unit="F"),
        text("Denver is 1609 m high. 100 C is 212 F, and 32 F is 0 C."),
    ]
)
agent = build_agent(model)
expect(isinstance(agent, Agent), "build_agent returns a locus Agent")
result = agent.run_sync("How high is Denver? What is 100 C in F, and 32 F in C?")
ran = by_tool(result)

expect(len(ran.get("city_elevation", [])) == 1, "city_elevation ran once")
expect(len(ran.get("convert_temperature", [])) == 2, "convert_temperature ran twice")
elevation = ran["city_elevation"][0]
boiling, freezing = ran["convert_temperature"]
for done in (elevation, boiling, freezing):
    expect(not failed(done), f"{done.tool_name} ran without an error: {done.error}")

height = value_of(elevation)
expect(isinstance(height, dict), "city_elevation returns a dict")
expect(float(height["elevation_m"]) == 1609, "Denver is at 1609 metres")
hot, cold = value_of(boiling), value_of(freezing)
expect(isinstance(hot, dict) and isinstance(cold, dict), "convert_temperature returns a dict")
expect(abs(float(hot["fahrenheit"]) - 212) < 0.01, "100 C is 212 F")
expect(abs(float(cold["celsius"])) < 0.01, "32 F is 0 C")
expect("1609" in str(result.message), "the agent's answer is the model's last message")
print("the agent runs both tools and returns their results")
