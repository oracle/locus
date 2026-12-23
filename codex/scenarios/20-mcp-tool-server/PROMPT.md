Publish a Locus agent's tools over the Model Context Protocol and consume them from a second agent,
offline, over stdio. Install `locus-sdk` with the `mcp` extra as well (`"locus-sdk[oci,mcp]"`, or the
same extras on the install spec you were given) and `fastmcp`.

1. Write `billing_server.py`: an `Agent` on a `ScriptedModel` with one tool
   `lookup_invoice(invoice_id: str)` returning `{"invoice_id": ..., "status": "paid",
   "amount_usd": 120.0}`, published with `LocusMCPServer(agent=..., name="billing-tools")`.
   `python billing_server.py` serves it with `transport="stdio"`; importing the module starts
   nothing.
2. Write `consumer.py` exposing `client() -> MCPClient`, which starts that server as a subprocess
   (`server_command=[sys.executable, "billing_server.py"]`) and narrows it with
   `allowed_tools=["lookup_invoice"]`, and `async def invoice_status(invoice_id: str) -> str`,
   which connects the client, turns the listed tools into Locus tools, runs an `Agent` on a
   `FunctionModel` that calls `lookup_invoice` and then answers `status: <status>` from the tool
   result, closes the client and returns the agent's message.
3. Write `test_consumer.py`: `invoice_status("INV-1")` is `status: paid`; a connected client lists
   `lookup_invoice` and nothing else, although the server also publishes `run_agent`; calling
   `run_agent` through the client raises `MCPToolNotAllowedError`. Close every client you connect.
4. Run the tests; all must pass.
