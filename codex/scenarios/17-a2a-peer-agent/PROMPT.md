Serve a Locus agent to other runtimes over the A2A protocol and call it as a peer, offline. Install
`locus-sdk` with the `server` extra as well (`"locus-sdk[oci,server]"`, or the same extras on the
install spec you were given) and `httpx`.

1. Write `peer.py`: an `Agent` on `ScriptedModel(["ORD-7842 was delivered."], repeat_last=True)`
   served by `A2AServer` with the name `orders`, a description, one `AgentSkill` whose id is
   `order-status`, the url `http://peer.test` and `allow_unauthenticated=True`; `app = server.app`
   at module scope.
2. Write `caller.py` with two coroutines that reach the peer in process: each opens an
   `httpx.AsyncClient` on `httpx.ASGITransport(app=peer.app)` with the base URL `http://peer.test`
   and passes it to `A2AClient("http://peer.test", http_client=...)`. `card_name()` returns the
   name on the agent card; `ask(prompt: str)` sends one user `Message` and returns the text of the
   returned task's last artifact.
3. Write `test_a2a.py`: `GET /.well-known/agent-card.json` on `peer.app` (FastAPI's test client)
   is 200 and lists the skill `order-status`; `card_name()` is `orders`;
   `ask("Where is ORD-7842?")` contains `delivered`.
4. Run the tests; all must pass. Do not start a network server.
