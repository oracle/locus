# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A small stock-keeping agent on the Locus SDK."""

from __future__ import annotations

import os
from typing import Any

from locus import Agent, tool

DEFAULT_MODEL = "oci:openai.gpt-oss-120b"

SYSTEM_PROMPT = (
    "You keep the stock of a small shop. Use the tools to look at the stock and to reserve "
    "items; never state a quantity you did not read from a tool."
)

#: What is on the shelf, by item.
STOCK: dict[str, int] = {"widget": 5, "gadget": 2}


@tool(read_only=True)
def stock_of(item: str) -> dict[str, Any]:
    """How many of an item are in stock.

    Args:
        item: The item's name, for example "widget".
    """
    return {"item": item, "in_stock": STOCK.get(item, 0)}


@tool
def reserve(item: str, quantity: int) -> dict[str, Any]:
    """Take a quantity of an item out of the stock for an order.

    Args:
        item: The item's name, for example "widget".
        quantity: How many to reserve.
    """
    STOCK[item] = STOCK[item] - quantity
    return {"item": item, "reserved": quantity, "left": STOCK[item]}


def build_agent(model: Any | None = None) -> Agent:
    """Build the agent. ``model`` is a model id or a model object (a test double)."""
    return Agent(
        model=model or os.environ.get("LOCUS_MODEL", DEFAULT_MODEL),
        tools=[stock_of, reserve],
        system_prompt=SYSTEM_PROMPT,
        max_iterations=8,
        reflexion=False,
        grounding=False,
    )
