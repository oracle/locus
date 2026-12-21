# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The workflow the session built: each ticket goes to the step of its class."""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path

from locus.multiagent import StateGraph
from locus_eval_common import expect
from ticket_graph import build_graph, run_ticket

TICKETS = {
    "billing": "I was charged twice, please refund the payment on my last invoice.",
    "technical": "The app shows an error and crashes at login: this looks like a bug.",
    "other": "Hello, what are the opening hours of your office?",
}

expect(isinstance(build_graph(), StateGraph), "build_graph returns a locus StateGraph")
for category, ticket in TICKETS.items():
    state = run_ticket(ticket)
    if inspect.isawaitable(state):
        state = asyncio.run(state)
    expect(isinstance(state, dict), "run_ticket returns a dict")
    found = state.get("category")
    expect(found == category, f"{ticket!r} is {category}, not {found}")
    summary = state.get("summary")
    expect(isinstance(summary, str) and bool(summary.strip()), "the summary step wrote a summary")

diagram = Path("GRAPH.md")
expect(diagram.is_file(), "GRAPH.md was written")
drawn = diagram.read_text(encoding="utf-8").lower()
expect("mermaid" in drawn or "graph " in drawn or "flowchart" in drawn, "GRAPH.md is Mermaid")
for category in TICKETS:
    expect(category in drawn, f"the diagram shows the {category} step")
print("the graph sends each ticket to the step of its class")
