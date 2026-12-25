# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A server with no API key answers callers on this machine only.

``AgentServer`` and ``A2AServer`` built with no key are for work on one
machine. These tests hold both applications to that: a request from another
address, one whose ``Host`` does not name this machine, and one a page from
another site started are all refused, on HTTP routes and on the
``/runs/live`` socket. Routes that read a raw body parse it only when the
request declares JSON.
"""

from __future__ import annotations

import json
from typing import Any

import pytest


pytest.importorskip("fastapi")

import httpx
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from locus.a2a import A2AServer
from locus.agent import Agent
from locus.server import AgentServer
from locus.testing import FunctionModel, text


LOCAL = ("127.0.0.1", 50123)
ELSEWHERE = ("203.0.113.9", 50123)
OTHER_SITE = "https://other-site.example"
SEND = {"message": {"role": "ROLE_USER", "parts": [{"text": "hi"}], "messageId": "m1"}}


class _Calls:
    """Counts the turns the agent ran."""

    def __init__(self) -> None:
        self.count = 0


def _agent(calls: _Calls) -> Agent:
    def handler(messages: list[Any], tools: list[dict[str, Any]]) -> Any:
        calls.count += 1
        return text("ok")

    return Agent(model=FunctionModel(handler), reflexion=False, grounding=False)


def _http(app: Any, client: tuple[str, int] = LOCAL) -> httpx.AsyncClient:
    """A caller at ``client`` that reaches the app on its loopback address."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=client), base_url="http://127.0.0.1:8000"
    )


class TestTheRules:
    """``local_refusal`` on its own: one rule per case."""

    @staticmethod
    def _scope(
        *,
        client: tuple[str, int] | None = LOCAL,
        server: tuple[str, int | None] | None = ("127.0.0.1", 8000),
        **headers: str,
    ) -> dict[str, Any]:
        raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
        return {"type": "http", "client": client, "server": server, "headers": raw}

    @pytest.mark.parametrize(
        "host", ["localhost", "localhost:8000", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST:1"]
    )
    def test_loopback_hosts_are_answered(self, host: str) -> None:
        from locus.server.local import local_refusal

        assert local_refusal(self._scope(host=host)) is None

    @pytest.mark.parametrize(
        "host",
        [
            "app.other-site.example:8000",
            "192.168.1.20:8000",
            "localhost.other-site.example",
            "localhost:8000@other-site.example",
            "[::1]other-site.example",
            "",
        ],
    )
    def test_any_other_host_is_refused(self, host: str) -> None:
        from locus.server.local import local_refusal

        refusal = local_refusal(self._scope(host=host))
        assert refusal is not None
        assert "Host" in refusal

    def test_a_request_with_no_host_is_refused(self) -> None:
        from locus.server.local import local_refusal

        assert local_refusal(self._scope()) is not None

    @pytest.mark.parametrize("peer", ["203.0.113.9", "10.0.0.7", "2001:db8::1", "192.168.1.20"])
    def test_a_caller_from_another_address_is_refused(self, peer: str) -> None:
        from locus.server.local import local_refusal

        refusal = local_refusal(self._scope(client=(peer, 4000), host="localhost:8000"))
        assert refusal == "the caller is not on this machine"

    @pytest.mark.parametrize("peer", ["127.0.0.1", "127.8.9.1", "::1", "::ffff:127.0.0.1"])
    def test_loopback_callers_are_answered(self, peer: str) -> None:
        from locus.server.local import local_refusal

        assert local_refusal(self._scope(client=(peer, 4000), host="localhost:8000")) is None

    @pytest.mark.parametrize(
        "origin", ["http://localhost:3000", "http://127.0.0.1:5173", "http://[::1]:3000"]
    )
    def test_a_local_page_may_call(self, origin: str) -> None:
        from locus.server.local import local_refusal

        assert local_refusal(self._scope(host="localhost:8000", origin=origin)) is None

    @pytest.mark.parametrize("origin", [OTHER_SITE, "null", "http://localhost.other-site.example"])
    def test_a_page_from_elsewhere_may_not(self, origin: str) -> None:
        from locus.server.local import local_refusal

        refusal = local_refusal(self._scope(host="localhost:8000", origin=origin))
        assert refusal is not None
        assert "Origin" in refusal

    def test_a_request_the_browser_marks_cross_site_is_refused(self) -> None:
        from locus.server.local import local_refusal

        scope = self._scope(host="localhost:8000", sec_fetch_site="cross-site")
        assert local_refusal(scope) is not None
        same = self._scope(host="localhost:8000", sec_fetch_site="same-origin")
        assert local_refusal(same) is None

    def test_an_in_process_caller_is_known_by_the_name_it_used(self) -> None:
        from locus.server.local import local_refusal

        in_process = self._scope(client=("testclient", 50000), server=("testserver", 80))
        in_process["headers"] = [(b"host", b"testserver")]
        assert local_refusal(in_process) is None
        # A network server reports its socket address, never a name from the request.
        network = self._scope(host="testserver")
        assert local_refusal(network) is not None

    @pytest.mark.parametrize(
        ("content_type", "is_json"),
        [
            ("application/json", True),
            ("application/json; charset=utf-8", True),
            ("Application/A2A+JSON", True),
            ("text/plain", False),
            ("application/x-www-form-urlencoded", False),
            ("multipart/form-data; boundary=x", False),
            ("", False),
            (None, False),
        ],
    )
    def test_what_counts_as_a_json_body(self, content_type: str | None, is_json: bool) -> None:
        from locus.server.local import is_json_media_type

        assert is_json_media_type(content_type) is is_json


class TestAgentServerWithNoKey:
    async def test_a_request_for_another_host_does_not_reach_the_agent(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls)).app
        async with _http(app) as http:
            response = await http.post(
                "/invoke", json={"prompt": "hi"}, headers={"Host": "app.other-site.example:8000"}
            )
        assert calls.count == 0, "a request addressed to another host ran the agent"
        assert response.status_code == 403
        assert "answers callers on this machine only" in response.json()["detail"]
        assert "LOCUS_SERVER_API_KEY" in response.json()["detail"]

    async def test_a_page_from_another_site_does_not_reach_the_agent(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls)).app
        async with _http(app) as http:
            response = await http.post(
                "/invoke", json={"prompt": "hi"}, headers={"Origin": OTHER_SITE}
            )
            preflight = await http.options(
                "/invoke",
                headers={"Origin": OTHER_SITE, "Access-Control-Request-Method": "POST"},
            )
        assert calls.count == 0, "a request from a page of another site ran the agent"
        assert response.status_code == 403
        assert preflight.status_code == 403

    async def test_a_caller_from_another_address_does_not_reach_the_agent(self) -> None:
        """The application keeps to loopback even when something else serves it."""
        calls = _Calls()
        app = AgentServer(agent=_agent(calls)).app
        async with _http(app, client=ELSEWHERE) as http:
            response = await http.post("/invoke", json={"prompt": "hi"})
            health = await http.get("/health")
        assert calls.count == 0, "a caller from another address ran the agent with no key"
        assert response.status_code == 403
        # The liveness probe is public by design.
        assert health.status_code == 200

    async def test_a_local_caller_is_served(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls)).app
        async with _http(app) as http:
            plain = await http.post("/invoke", json={"prompt": "hi"})
            from_local_page = await http.post(
                "/invoke", json={"prompt": "hi"}, headers={"Origin": "http://localhost:3000"}
            )
        assert plain.status_code == 200
        assert from_local_page.status_code == 200
        assert calls.count == 2

    @pytest.mark.parametrize("route", ["/ag-ui", "/vercel-ai"])
    async def test_a_raw_body_is_read_only_as_json(self, route: str) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls)).app
        body = {
            "threadId": "t1",
            "runId": "r1",
            "id": "t1",
            "messages": [{"id": "m1", "role": "user", "content": "hi", "parts": []}],
        }
        async with _http(app) as http:
            response = await http.post(
                route, content=json.dumps(body), headers={"Content-Type": "text/plain"}
            )
            untyped = await http.post(route, content=json.dumps(body))
        assert calls.count == 0, "a body that was not sent as JSON ran the agent"
        assert response.status_code == 415
        assert untyped.status_code == 415

    def test_the_live_socket_refuses_a_page_from_another_site(self) -> None:
        calls = _Calls()
        client = TestClient(AgentServer(agent=_agent(calls)).app)

        def run_a_turn() -> None:
            with client.websocket_connect("/runs/live", headers={"Origin": OTHER_SITE}) as socket:
                socket.send_json({"type": "run", "thread_id": "t1", "prompt": "hi"})
                for _ in range(50):
                    if socket.receive_json().get("type") == "run_finished":
                        break

        with pytest.raises(WebSocketDisconnect):
            run_a_turn()
        assert calls.count == 0, "a page from another site drove the live socket"

    def test_the_live_socket_serves_a_local_page(self) -> None:
        client = TestClient(AgentServer(agent=_agent(_Calls())).app)
        with client.websocket_connect(
            "/runs/live", headers={"Origin": "http://localhost:3000"}
        ) as socket:
            socket.send_json({"type": "ping"})
            assert socket.receive_json()


class TestAgentServerWithAKeyOrBehindAProxy:
    async def test_a_key_is_what_decides(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls), api_key="server-key").app
        async with _http(app, client=ELSEWHERE) as http:
            headers = {"Host": "agents.example.com", "Authorization": "Bearer server-key"}
            served = await http.post("/invoke", json={"prompt": "hi"}, headers=headers)
            refused = await http.post(
                "/invoke", json={"prompt": "hi"}, headers={"Host": "agents.example.com"}
            )
        assert served.status_code == 200
        assert refused.status_code == 401
        assert calls.count == 1

    async def test_allow_unauthenticated_lifts_the_checks(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls), allow_unauthenticated=True).app
        async with _http(app, client=ELSEWHERE) as http:
            response = await http.post(
                "/invoke", json={"prompt": "hi"}, headers={"Host": "agents.example.com"}
            )
        assert response.status_code == 200

    async def test_the_raw_body_rule_holds_with_a_key(self) -> None:
        calls = _Calls()
        app = AgentServer(agent=_agent(calls), api_key="server-key").app
        async with _http(app) as http:
            response = await http.post(
                "/ag-ui",
                content="{}",
                headers={"Content-Type": "text/plain", "Authorization": "Bearer server-key"},
            )
        assert response.status_code == 415


class TestA2AServerWithNoKey:
    async def test_a_request_for_another_host_starts_no_task(self) -> None:
        calls = _Calls()
        server = A2AServer(agent=_agent(calls))
        async with _http(server.app) as http:
            rest = await http.post(
                "/message:send", json=SEND, headers={"Host": "app.other-site.example:8000"}
            )
            rpc = await http.post(
                "/",
                json={"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": SEND},
                headers={"Origin": OTHER_SITE},
            )
        assert calls.count == 0, "a request that was not for this machine started a task"
        assert rest.status_code == 403
        assert rpc.status_code == 403
        assert "LOCUS_A2A_API_KEY" in rest.json()["detail"]

    async def test_a_caller_from_another_address_starts_no_task(self) -> None:
        calls = _Calls()
        server = A2AServer(agent=_agent(calls))
        async with _http(server.app, client=ELSEWHERE) as http:
            response = await http.post("/message:send", json=SEND)
            card = await http.get("/.well-known/agent-card.json")
        assert calls.count == 0
        assert response.status_code == 403
        assert card.status_code == 403

    async def test_a_raw_body_is_read_only_as_json(self) -> None:
        calls = _Calls()
        server = A2AServer(agent=_agent(calls))
        async with _http(server.app) as http:
            as_text = await http.post(
                "/message:send", content=json.dumps(SEND), headers={"Content-Type": "text/plain"}
            )
            untyped = await http.post("/message:send", content=json.dumps(SEND))
            as_a2a_json = await http.post(
                "/message:send",
                content=json.dumps(SEND),
                headers={"Content-Type": "application/a2a+json"},
            )
        assert as_text.status_code == 400
        assert untyped.status_code == 400
        assert "application/json" in as_text.json()["error"]["message"]
        assert as_a2a_json.status_code == 200
        assert calls.count == 1, "a body that was not sent as JSON started a task"

    async def test_a_local_caller_is_served(self) -> None:
        calls = _Calls()
        server = A2AServer(agent=_agent(calls))
        async with _http(server.app) as http:
            response = await http.post("/message:send", json=SEND)
            # A request with no body needs no media type.
            task_id = response.json()["task"]["id"]
            cancelled = await http.post(f"/tasks/{task_id}:cancel")
        assert response.status_code == 200
        assert cancelled.status_code == 400  # finished already: reached the handler

    def test_grpc_is_not_bound_beyond_this_machine_with_no_key(self) -> None:
        server = A2AServer(agent=_agent(_Calls()), grpc_port=7422)
        with pytest.raises(RuntimeError, match="without an API key"):
            server.grpc_server("0.0.0.0", 0)  # noqa: S104 - the bind that must be refused


class TestA2AServerWithAKey:
    async def test_the_raw_body_rule_holds_with_a_key(self) -> None:
        calls = _Calls()
        server = A2AServer(agent=_agent(calls), api_key="a2a-key")
        async with _http(server.app, client=ELSEWHERE) as http:
            headers = {"Authorization": "Bearer a2a-key", "Host": "agents.example.com"}
            as_text = await http.post(
                "/message:send",
                content=json.dumps(SEND),
                headers={**headers, "Content-Type": "text/plain"},
            )
            as_json = await http.post("/message:send", json=SEND, headers=headers)
        assert as_text.status_code == 400
        assert as_json.status_code == 200
        assert calls.count == 1
