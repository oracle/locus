# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A thread belongs to the user and agent it was created for.

``OracleAgentMemoryManager`` resolves three ids for every run: user, agent and
thread. The library it wraps looks a thread up by its thread id alone, so the
adapter is the place that keeps one user's thread away from another user who
names the same thread id:

* the adapter's cache of thread handles is keyed on the whole scope, and
* a thread that already exists is used only when the owner it records is the
  user and agent of the current run. Otherwise the run reads no context card
  from it and sends it no messages.

The fake client below behaves like the library in the two ways that matter
here: ``get_thread`` takes a thread id and nothing else, and ``create_thread``
fills in an id of its own for a user or agent the caller did not name.
"""

from __future__ import annotations

import sys
from itertools import count
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from locus.core.messages import Message, Role
from locus.core.state import AgentState


# ---------------------------------------------------------------------------
# A stand-in for the ``oracleagentmemory`` client
# ---------------------------------------------------------------------------


class _FakeThread:
    """A thread that records its owner, as the library's thread does."""

    def __init__(self, thread_id: str, *, user_id: str, agent_id: str) -> None:
        self.thread_id = thread_id
        self.user_id = user_id
        self.agent_id = agent_id
        self.card_text = f"context card of {user_id}"
        self.add_messages_async = AsyncMock(return_value=["message-1"])
        self.get_context_card_async = AsyncMock(return_value=SimpleNamespace(text=self.card_text))


class _OwnerlessThread:
    """A thread object that does not say who owns it."""

    def __init__(self, thread_id: str) -> None:
        self.thread_id = thread_id
        self.card_text = "context card of an unknown owner"
        self.add_messages_async = AsyncMock(return_value=["message-1"])
        self.get_context_card_async = AsyncMock(return_value=SimpleNamespace(text=self.card_text))


class _FakeClient:
    """Enough of ``OracleAgentMemory`` for the adapter, with one shared thread table."""

    def __init__(self) -> None:
        self.threads: dict[str, Any] = {}
        self.get_thread_calls: list[str] = []
        self.create_thread_calls: list[dict[str, Any]] = []
        self._generated = count(1)
        self.search_async = AsyncMock(return_value=[])
        self.add_memory_async = AsyncMock(return_value="memory-1")
        self.wait_for_memory_extraction_async = AsyncMock(return_value=None)
        self.close_async = AsyncMock(return_value=None)
        self.close = MagicMock(return_value=None)

    def get_thread(self, thread_id: str) -> Any:
        self.get_thread_calls.append(thread_id)
        if thread_id not in self.threads:
            raise KeyError(thread_id)
        return self.threads[thread_id]

    def create_thread(
        self,
        *,
        thread_id: str,
        user_id: str | None = None,
        agent_id: str | None = None,
        **_: Any,
    ) -> _FakeThread:
        self.create_thread_calls.append(
            {"thread_id": thread_id, "user_id": user_id, "agent_id": agent_id}
        )
        thread = _FakeThread(
            thread_id,
            user_id=user_id or f"generated-user-{next(self._generated)}",
            agent_id=agent_id or f"generated-agent-{next(self._generated)}",
        )
        self.threads[thread_id] = thread
        return thread


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> _FakeClient:
    """Replace the adapter's lazy ``oracleagentmemory`` imports with fakes."""
    fake = _FakeClient()

    class _Wrapper:
        def __init__(self, model: str, **_: Any) -> None:
            self.model = model

    core = SimpleNamespace(OracleAgentMemory=lambda **_: fake)
    monkeypatch.setitem(sys.modules, "oracleagentmemory", SimpleNamespace(core=core))
    monkeypatch.setitem(sys.modules, "oracleagentmemory.core", core)
    monkeypatch.setitem(
        sys.modules, "oracleagentmemory.core.embedders", SimpleNamespace(Embedder=_Wrapper)
    )
    monkeypatch.setitem(sys.modules, "oracleagentmemory.core.llms", SimpleNamespace(Llm=_Wrapper))
    return fake


def _manager() -> Any:
    from locus.memory.managers import OracleAgentMemoryManager

    return OracleAgentMemoryManager(connection="not-a-real-connection")


def _state(
    *,
    thread_id: str = "shared-thread",
    user_id: str | None = None,
    agent_id: str | None = "support-agent",
    with_messages: bool = False,
) -> AgentState:
    metadata: dict[str, Any] = {"thread_id": thread_id}
    if user_id is not None:
        metadata["user_id"] = user_id
    messages: tuple[Message, ...] = (Message(role=Role.SYSTEM, content="You are helpful."),)
    if with_messages:
        messages = (*messages, Message(role=Role.USER, content="hello"))
    return AgentState(agent_id=agent_id, metadata=metadata, messages=messages)


def _all_text(state: AgentState) -> str:
    return "\n".join(str(message.content or "") for message in state.messages)


# ---------------------------------------------------------------------------
# Two users who name the same thread id
# ---------------------------------------------------------------------------


async def test_second_user_naming_the_same_thread_id_gets_a_different_handle(
    client: _FakeClient,
) -> None:
    manager = _manager()
    alice = _state(user_id="alice")
    bob = _state(user_id="bob")

    alices_thread = await manager._get_or_create_thread(alice)
    bobs_thread = await manager._get_or_create_thread(bob)

    assert alices_thread is client.threads["shared-thread"]
    assert bobs_thread is not alices_thread
    assert bobs_thread is None


async def test_second_user_is_never_shown_the_first_users_context_card(
    client: _FakeClient,
) -> None:
    manager = _manager()

    alices_run = await manager.on_session_start(_state(user_id="alice"))
    bobs_run = await manager.on_session_start(_state(user_id="bob"))

    assert "context card of alice" in _all_text(alices_run)
    assert "context card of alice" not in _all_text(bobs_run)
    # The card was built once, for the run of the thread's owner.
    assert client.threads["shared-thread"].get_context_card_async.await_count == 1


async def test_second_users_conversation_is_not_written_to_the_first_users_thread(
    client: _FakeClient,
) -> None:
    manager = _manager()
    await manager.on_session_start(_state(user_id="alice"))

    await manager.on_session_end(_state(user_id="bob", with_messages=True))

    client.threads["shared-thread"].add_messages_async.assert_not_awaited()


async def test_same_user_gets_the_cached_handle(client: _FakeClient) -> None:
    manager = _manager()

    first = await manager._get_or_create_thread(_state(user_id="alice"))
    second = await manager._get_or_create_thread(_state(user_id="alice"))

    assert first is second
    # One lookup and one create in total: the second call came from the cache.
    assert client.get_thread_calls == ["shared-thread"]
    assert len(client.create_thread_calls) == 1


async def test_owner_keeps_working_after_another_user_was_refused(client: _FakeClient) -> None:
    manager = _manager()
    await manager.on_session_start(_state(user_id="alice"))
    await manager.on_session_start(_state(user_id="bob"))

    await manager.on_session_end(_state(user_id="alice", with_messages=True))

    client.threads["shared-thread"].add_messages_async.assert_awaited_once()


# ---------------------------------------------------------------------------
# A thread that already exists (a new process, so nothing is cached)
# ---------------------------------------------------------------------------


async def test_existing_thread_recorded_for_another_user_is_not_used(
    client: _FakeClient,
) -> None:
    existing = _FakeThread("shared-thread", user_id="alice", agent_id="support-agent")
    client.threads["shared-thread"] = existing
    manager = _manager()

    started = await manager.on_session_start(_state(user_id="bob"))
    await manager.on_session_end(_state(user_id="bob", with_messages=True))

    assert await manager._get_or_create_thread(_state(user_id="bob")) is None
    assert "context card of alice" not in _all_text(started)
    existing.get_context_card_async.assert_not_awaited()
    existing.add_messages_async.assert_not_awaited()
    # Nothing was created under the same id either.
    assert client.create_thread_calls == []


async def test_existing_thread_recorded_for_another_agent_is_not_used(
    client: _FakeClient,
) -> None:
    existing = _FakeThread("shared-thread", user_id="alice", agent_id="support-agent")
    client.threads["shared-thread"] = existing
    manager = _manager()
    other_agent = _state(user_id="alice", agent_id="billing-agent", with_messages=True)

    started = await manager.on_session_start(other_agent)
    await manager.on_session_end(other_agent)

    assert "context card of alice" not in _all_text(started)
    existing.get_context_card_async.assert_not_awaited()
    existing.add_messages_async.assert_not_awaited()


async def test_existing_thread_that_records_no_owner_is_not_used_for_a_named_user(
    client: _FakeClient,
) -> None:
    existing = _OwnerlessThread("shared-thread")
    client.threads["shared-thread"] = existing
    manager = _manager()

    started = await manager.on_session_start(_state(user_id="bob"))
    await manager.on_session_end(_state(user_id="bob", with_messages=True))

    assert existing.card_text not in _all_text(started)
    existing.get_context_card_async.assert_not_awaited()
    existing.add_messages_async.assert_not_awaited()


async def test_refused_thread_still_lets_the_user_search_their_own_memories(
    client: _FakeClient,
) -> None:
    client.threads["shared-thread"] = _FakeThread(
        "shared-thread", user_id="alice", agent_id="support-agent"
    )
    client.search_async.return_value = [
        SimpleNamespace(content="bob prefers email", record_type="preference", record_id="m-1")
    ]
    manager = _manager()

    started = await manager.on_session_start(_state(user_id="bob"))

    assert client.search_async.await_args.kwargs["user_id"] == "bob"
    assert "bob prefers email" in _all_text(started)
    assert "context card of alice" not in _all_text(started)


async def test_refusal_is_logged_without_naming_the_owner(
    client: _FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.threads["shared-thread"] = _FakeThread(
        "shared-thread", user_id="alice", agent_id="support-agent"
    )
    manager = _manager()

    with caplog.at_level("WARNING", logger="locus.memory.managers.oracle_agent_memory"):
        await manager.on_session_start(_state(user_id="bob"))

    assert "shared-thread" in caplog.text
    assert "alice" not in caplog.text


# ---------------------------------------------------------------------------
# What keeps working
# ---------------------------------------------------------------------------


async def test_existing_thread_of_the_same_user_and_agent_is_reopened(
    client: _FakeClient,
) -> None:
    existing = _FakeThread("shared-thread", user_id="alice", agent_id="support-agent")
    client.threads["shared-thread"] = existing
    manager = _manager()
    alice = _state(user_id="alice", with_messages=True)

    started = await manager.on_session_start(alice)
    await manager.on_session_end(alice)

    assert "context card of alice" in _all_text(started)
    existing.add_messages_async.assert_awaited_once()


async def test_owner_id_with_surrounding_whitespace_still_reopens_the_thread(
    client: _FakeClient,
) -> None:
    """The library stores an id without surrounding whitespace; so does the comparison."""
    existing = _FakeThread("shared-thread", user_id="alice", agent_id="support-agent")
    client.threads["shared-thread"] = existing
    manager = _manager()

    started = await manager.on_session_start(_state(user_id=" alice "))

    assert "context card of alice" in _all_text(started)


async def test_ids_that_differ_only_in_case_are_different_owners(client: _FakeClient) -> None:
    existing = _FakeThread("shared-thread", user_id="alice", agent_id="support-agent")
    client.threads["shared-thread"] = existing
    manager = _manager()

    started = await manager.on_session_start(_state(user_id="Alice"))

    assert "context card of alice" not in _all_text(started)
    existing.get_context_card_async.assert_not_awaited()


async def test_run_that_names_no_user_or_agent_reopens_its_thread(client: _FakeClient) -> None:
    """A run with no user id and no agent id has nothing to compare the owner with.

    The library fills in ids of its own for such a thread, so the adapter
    cannot tell them from ids a caller chose. The thread is reopened, as it was
    before; a deployment with several users passes a user id on every run.
    """
    anonymous = _state(agent_id=None, with_messages=True)
    await _manager().on_session_end(anonymous)
    created = client.threads["shared-thread"]
    assert created.user_id.startswith("generated-user-")

    # A second manager stands for a later process: nothing is cached.
    await _manager().on_session_end(_state(agent_id=None, with_messages=True))

    assert created.add_messages_async.await_count == 2
