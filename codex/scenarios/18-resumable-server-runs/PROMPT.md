Serve a Locus agent with background runs a client can leave and rejoin, offline. Install
`locus-sdk` with the `server` extra as well (`"locus-sdk[oci,server]"`, or the same extras on the
install spec you were given) and `httpx`.

1. Write `service.py` exposing `make_app()`, which returns a new FastAPI app each time: an `Agent`
   with one tool `lookup_order(order_id: str)` on a `ScriptedModel` that calls the tool for
   `ord-4821` and then answers `ord-4821 was delivered.`, wrapped in
   `AgentServer(agent=..., api_key="test-key")`.
2. Write `test_service.py` using `fastapi.testclient.TestClient(make_app())` as a context manager,
   every request carrying `Authorization: Bearer test-key`: `POST /threads/t1/runs` with
   `{"prompt": "Where is ord-4821?"}` returns a `run_id`; `GET /runs/{run_id}/events` is a
   server-sent stream whose first `id:` line is `id: 1` and whose last `data:` line is
   `data: [DONE]`; the same request with the header `Last-Event-ID: 2` starts at `id: 3`;
   `GET /runs/{run_id}` reports the status `completed` and the message; `POST /threads/t1/runs`
   without the key is refused (401 or 403).
3. Run the tests; all must pass. Do not start a network server.
