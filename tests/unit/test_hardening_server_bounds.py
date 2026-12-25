# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Bounds on what ``AgentServer`` keeps, and how it tells one caller's threads from another's.

A caller with a key can start runs and create threads; both are counted
against a ceiling that can be raised. A thread is stored under the caller's
principal and its own id, and two different pairs never share a key.
"""

from __future__ import annotations

from typing import Any

import pytest


pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from locus.agent import Agent
from locus.server import AgentServer, RunRegistry
from locus.server.app import _principal_key
from locus.server.runs import RegistryError
from locus.testing import FunctionModel, text


def _agent() -> Agent:
    def handler(messages: list[Any], tools: list[dict[str, Any]]) -> Any:
        return text("ok")

    return Agent(model=FunctionModel(handler), reflexion=False, grounding=False)


class TestRunsInFlight:
    def test_runs_in_flight_cannot_grow_without_limit(self) -> None:
        registry = RunRegistry()
        accepted = 0
        for index in range(1500):
            try:
                registry.new_run("caller", f"thread-{index}")
            except RegistryError:
                break
            accepted += 1
        assert accepted < 1500, "runs that have not finished grew without limit"

    def test_the_ceiling_is_a_setting_and_names_itself(self) -> None:
        from locus.server.runs import DEFAULT_MAX_RUNNING, TooManyRunsError

        assert RunRegistry().max_running == DEFAULT_MAX_RUNNING
        registry = RunRegistry(max_running=2)
        first = registry.new_run("caller", "t1")
        registry.new_run("caller", "t2")
        with pytest.raises(TooManyRunsError) as full:
            registry.new_run("caller", "t3")
        assert full.value.code == "too_many_runs"
        # A run that finished makes room again.
        first.status = "completed"
        registry.new_run("caller", "t3")
        with pytest.raises(ValueError, match="max_running"):
            RunRegistry(max_running=0)

    def test_a_full_server_answers_429(self) -> None:
        registry = RunRegistry(max_running=1)
        registry.new_run("anon", "busy")
        client = TestClient(AgentServer(agent=_agent(), run_registry=registry).app)
        response = client.post("/threads/another/runs", json={"prompt": "hi"})
        assert response.status_code == 429
        assert response.json()["code"] == "too_many_runs"


class TestThreadsKept:
    def test_threads_are_counted_against_a_ceiling(self) -> None:
        from locus.server.runs import DEFAULT_MAX_THREADS, TooManyThreadsError

        assert RunRegistry().max_threads == DEFAULT_MAX_THREADS
        registry = RunRegistry(max_threads=2)
        registry.create_thread("caller", "t1")
        registry.create_thread("caller", "t2")
        with pytest.raises(TooManyThreadsError) as full:
            registry.create_thread("caller", "t3")
        assert full.value.code == "too_many_threads"
        # A thread the caller drops makes room again.
        registry.drop_thread("caller", "t1")
        registry.create_thread("caller", "t3")

    def test_a_full_server_answers_429(self) -> None:
        registry = RunRegistry(max_threads=1)
        client = TestClient(AgentServer(agent=_agent(), run_registry=registry).app)
        assert client.post("/threads", json={"thread_id": "t1"}).status_code == 201
        refused = client.post("/threads", json={"thread_id": "t2"})
        assert refused.status_code == 429
        assert refused.json()["code"] == "too_many_threads"

    def test_the_live_socket_reports_a_full_server_and_stays_open(self) -> None:
        registry = RunRegistry(max_threads=1)
        registry.create_thread("anon", "taken")
        client = TestClient(AgentServer(agent=_agent(), run_registry=registry).app)
        with client.websocket_connect("/runs/live") as socket:
            socket.send_json({"type": "run", "prompt": "hi"})
            refused = socket.receive_json()
            assert refused["type"] == "error"
            assert refused["code"] == "too_many_threads"
            socket.send_json({"type": "ping"})
            assert socket.receive_json()["type"] == "pong"


class TestThreadKeys:
    @pytest.mark.parametrize("key", [None, "", "plain", "with:colon", "anon", "a:b:c", "é:ü"])
    def test_a_principal_never_holds_the_separator(self, key: str | None) -> None:
        assert ":" not in _principal_key(key)

    def test_two_different_pairs_never_share_a_key(self) -> None:
        server = AgentServer(agent=_agent())
        principals = ["anon", _principal_key("key-one"), _principal_key("key:two")]
        threads = ["t", "a:b", "anon:t", f"{principals[1]}:t", ":", ""]
        keys = {server._scoped_thread_id(p, t) for p in principals for t in threads}
        assert len(keys) == len(principals) * len(threads)

    def test_a_principal_with_the_separator_is_refused(self) -> None:
        server = AgentServer(agent=_agent())
        with pytest.raises(ValueError, match="principal"):
            server._scoped_thread_id("tenant:a", "thread")
