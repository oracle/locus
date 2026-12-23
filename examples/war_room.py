#!/usr/bin/env python3
# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An incident war room: three agents in a pipeline, on OCI Generative AI.

The first agent reads the metrics and the logs, the second acts, the third
reports. Each one receives what the one before it wrote.

    export OCI_PROFILE=DEFAULT OCI_REGION=us-chicago-1
    python examples/war_room.py

Other ways to sign in to Oracle Cloud: https://locusagents.ai/how-to/oci-models/

The service the agents work on is a stand-in held in this file: four tools
over a few fixed readings. The run therefore needs a model and nothing else,
and a tool returns the same reading every time. Which tools an agent calls,
and what the last agent writes, is the model's to decide.
"""

import asyncio

from locus import tool
from locus.agent import Agent
from locus.agent.composition import SequentialPipeline


METRICS = {
    "p99_latency": "4.2 s now, 0.8 s before 14:02",
    "error_rate": "6.1 % now, 0.2 % before 14:02",
    "db_pool_in_use": "4 of 4 since 14:02, 9 of 32 before",
}
LOGS = [
    "14:02 deploy v412: db_pool_size 32 -> 4",
    "14:02 pool exhausted, 4 of 4 connections in use (318 times)",
    "14:02 timeout waiting for a database connection (211 times)",
]
RELEASES = ["v411", "v412"]


@tool
def query_metrics(service: str, metric: str) -> str:
    """Read one metric of a service: p99_latency, error_rate or db_pool_in_use."""
    return METRICS.get(metric, f"{service} has no metric {metric}; metrics: {', '.join(METRICS)}")


@tool
def search_logs(service: str, query: str) -> str:
    """Search the last hour of a service's logs. Without a match, the whole hour."""
    matches = [line for line in LOGS if query.lower() in line.lower()]
    return "\n".join(matches or LOGS)


@tool
def scale_up(service: str, replicas: int) -> str:
    """Run a service on more replicas."""
    return f"{service} now runs on {replicas} replicas; db_pool_in_use is unchanged"


@tool
def rollback(service: str, version: str) -> str:
    """Put a service back on an earlier release."""
    if version not in RELEASES:
        return f"{service} has no release {version}; releases: {', '.join(RELEASES)}"
    return f"{service} is back on {version}: db_pool_size 32, p99 0.8 s after two minutes"


async def main() -> None:
    model = "oci:openai.gpt-oss-120b"  # OCI, day 0

    diagnose = Agent(
        model=model,
        tools=[query_metrics, search_logs],
        system_prompt="Find what changed.",
    )
    mitigate = Agent(
        model=model,
        tools=[scale_up, rollback],
        system_prompt="Fix it, smallest step.",
    )
    brief = Agent(model=model, system_prompt="Report it in two sentences.")

    war_room = SequentialPipeline(agents=[diagnose, mitigate, brief])
    result = await war_room.run("checkout p99 hit 4.2s: fix and brief")
    print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())
