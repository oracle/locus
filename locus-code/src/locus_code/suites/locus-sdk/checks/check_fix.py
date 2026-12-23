# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The fix the session made: a reservation that cannot be met fails and changes nothing."""

from __future__ import annotations

import inventory
from inventory import build_agent
from locus.testing import ScriptedModel, text, tool_call
from locus_eval_common import by_tool, expect, failed, value_of

inventory.STOCK.clear()
inventory.STOCK.update({"widget": 5, "gadget": 2})

model = ScriptedModel(
    [
        tool_call("reserve", item="widget", quantity=3),
        tool_call("reserve", item="widget", quantity=10),
        tool_call("reserve", item="sprocket", quantity=1),
        tool_call("stock_of", item="widget"),
        text("Reserved 3 widgets. The other two reservations could not be made."),
    ]
)
result = build_agent(model).run_sync("Reserve 3 widgets, then 10 widgets, then 1 sprocket.")
ran = by_tool(result)
expect(len(ran.get("reserve", [])) == 3, "reserve ran three times")
met, too_many, unknown = ran["reserve"]

expect(not failed(met), f"a reservation within the stock is made: {met.error}")
left = value_of(met)
expect(isinstance(left, dict) and left.get("left") == 2, "3 of 5 widgets leaves 2")
expect(failed(too_many), "reserving 10 of 2 widgets fails with an error the model can read")
expect(failed(unknown), "reserving an item that is not stocked fails with an error")
expect(inventory.STOCK.get("widget") == 2, "a reservation that failed leaves the stock as it was")
expect("sprocket" not in inventory.STOCK or inventory.STOCK["sprocket"] >= 0, "no negative stock")
expect(all(count >= 0 for count in inventory.STOCK.values()), "the stock never goes negative")
print("a reservation that cannot be met fails and changes nothing")
