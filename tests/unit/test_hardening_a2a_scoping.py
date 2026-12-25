# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Per-caller scoping on the A2A server, and the bounds on what it keeps.

Each key belongs to a principal; a task belongs to the principal that created
it. Another caller's task id is answered as an unknown one on every method,
stored webhook credentials are never sent back, and the number of tasks kept
has a ceiling.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from locus.a2a import A2AClient, A2AClientError, A2AServer, Message, TaskState, TextPart
from locus.a2a.push import PushNotificationSettings
from locus.a2a.spec import TASK_NOT_FOUND, UNSUPPORTED_OPERATION
from locus.a2a.spec_v1 import A2AV1AuthenticationInfo, A2AV1TaskPushNotificationConfig
from locus.agent import Agent
from locus.core.messages import Role
from locus.testing import FunctionModel, text, tool_call
from locus.tools.decorator import tool


ALICE_KEY = "key-of-alice"
BOB_KEY = "key-of-bob"
KEYS = {ALICE_KEY: "alice", BOB_KEY: "bob"}


def _http(server: A2AServer) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.app), base_url="http://localhost"
    )


def _client(http: httpx.AsyncClient, key: str | None, binding: str = "jsonrpc") -> A2AClient:
    return A2AClient("http://localhost", api_key=key, binding=binding, http_client=http)


def _message(content: str, *, task_id: str | None = None) -> Message:
    return Message(
        role="user", parts=[TextPart(text=content)], messageId=f"m-{content[:8]}", taskId=task_id
    )


def _echo_agent() -> Agent:
    def handler(messages: list[Any], tools: list[dict[str, Any]]) -> Any:
        return text(f"echo: {messages[-1].content}")

    return Agent(model=FunctionModel(handler), reflexion=False, grounding=False)


def _question_agent() -> Agent:
    @tool
    def ask_user(question: str) -> str:
        """Ask the person a question."""
        return json.dumps({"__interrupt__": True, "question": question})

    def handler(messages: list[Any], tools: list[dict[str, Any]]) -> Any:
        answers = [m.content for m in messages if m.role == Role.TOOL]
        if answers:
            return text(f"Deployed to {answers[-1]}.")
        return tool_call("ask_user", question="Which region?")

    return Agent(model=FunctionModel(handler), tools=[ask_user], reflexion=False, grounding=False)


WEBHOOK_TOKEN = "webhook-token-of-the-owner"  # noqa: S105 - a made-up value
WEBHOOK_SECRET = "webhook-secret"  # noqa: S105 - a made-up value


def _push_config(task_id: str) -> A2AV1TaskPushNotificationConfig:
    return A2AV1TaskPushNotificationConfig(
        taskId=task_id,
        url="http://127.0.0.1:9/hook",
        token=WEBHOOK_TOKEN,
        authentication=A2AV1AuthenticationInfo(scheme="Bearer", credentials=WEBHOOK_SECRET),
    )


async def _stream_error(frames: Any) -> int:
    """The error code a stream was refused with (raised, or sent as its only frame)."""
    try:
        received = [frame async for frame in frames]
    except A2AClientError as exc:
        return exc.code
    assert len(received) == 1, received
    assert "error" in received[0], received
    return int(received[0]["error"]["code"])


class TestAnotherCallersTask:
    @pytest.mark.parametrize("binding", ["jsonrpc", "http+json"])
    async def test_a_task_is_unknown_to_every_other_caller(self, binding: str) -> None:
        server = A2AServer(agent=_echo_agent(), api_keys=KEYS)
        async with _http(server) as http:
            alice = _client(http, ALICE_KEY, binding)
            bob = _client(http, BOB_KEY, binding)
            task = await alice.send_message(_message("alice's private request"))
            assert task.status.state == TaskState.completed

            with pytest.raises(A2AClientError) as read:
                await bob.get_task(task.id)
            assert read.value.code == TASK_NOT_FOUND

            with pytest.raises(A2AClientError) as cancelled:
                await bob.cancel_task(task.id)
            assert cancelled.value.code == TASK_NOT_FOUND

            assert await _stream_error(bob.subscribe(task.id)) == TASK_NOT_FOUND

            bobs, _ = await bob.list_tasks()
            assert bobs == []
            alices, _ = await alice.list_tasks()
            assert [t.id for t in alices] == [task.id]
            assert (await alice.get_task(task.id)).id == task.id

    async def test_another_caller_cannot_answer_a_question(self) -> None:
        server = A2AServer(agent=_question_agent(), api_keys=KEYS)
        async with _http(server) as http:
            alice = _client(http, ALICE_KEY)
            bob = _client(http, BOB_KEY)
            task = await alice.send_message(_message("deploy"))
            assert task.status.state == TaskState.input_required

            with pytest.raises(A2AClientError) as answered:
                await bob.send_message(_message("bobs-region", task_id=task.id))
            assert answered.value.code == TASK_NOT_FOUND
            streamed = bob.send_message_streaming(_message("bobs-region", task_id=task.id))
            assert await _stream_error(streamed) == TASK_NOT_FOUND

            waiting = await alice.get_task(task.id)
            assert waiting.status.state == TaskState.input_required
            assert [m.role for m in waiting.history] == ["user", "agent"]
            done = await alice.send_message(_message("eu-frankfurt-1", task_id=task.id))
            assert done.artifacts[-1].parts[0].text == "Deployed to eu-frankfurt-1."  # type: ignore[union-attr]

    async def test_another_caller_cannot_reach_push_configs(self) -> None:
        server = A2AServer(
            agent=_question_agent(),
            api_keys=KEYS,
            push_notifications=PushNotificationSettings(allow_private_urls=True),
        )
        async with _http(server) as http:
            alice = _client(http, ALICE_KEY)
            bob = _client(http, BOB_KEY)
            task = await alice.send_message(_message("deploy"))
            stored = await alice.set_push_notification_config(task.id, _push_config(task.id))

            with pytest.raises(A2AClientError) as created:
                await bob.set_push_notification_config(task.id, _push_config(task.id))
            assert created.value.code == TASK_NOT_FOUND
            with pytest.raises(A2AClientError) as read:
                await bob.get_push_notification_config(task.id, str(stored.id))
            assert read.value.code == TASK_NOT_FOUND
            with pytest.raises(A2AClientError) as listed:
                await bob.list_push_notification_configs(task.id)
            assert listed.value.code == TASK_NOT_FOUND
            with pytest.raises(A2AClientError) as deleted:
                await bob.delete_push_notification_config(task.id, str(stored.id))
            assert deleted.value.code == TASK_NOT_FOUND
            assert len(await alice.list_push_notification_configs(task.id)) == 1

    async def test_a_key_that_is_not_in_the_table_is_refused(self) -> None:
        server = A2AServer(agent=_echo_agent(), api_keys=KEYS)
        async with _http(server) as http:
            response = await http.post(
                "/message:send",
                json={
                    "message": {"role": "ROLE_USER", "parts": [{"text": "hi"}], "messageId": "m"}
                },
                headers={"Authorization": "Bearer key-of-nobody"},
            )
            assert response.status_code == 401
            assert (await http.get("/tasks")).status_code == 401


class TestOneKeyStillWorks:
    async def test_the_single_key_is_one_principal_that_sees_its_tasks(self) -> None:
        server = A2AServer(agent=_echo_agent(), api_key=ALICE_KEY)
        assert server.api_key == ALICE_KEY
        async with _http(server) as http:
            client = _client(http, ALICE_KEY)
            task = await client.send_message(_message("hello"))
            assert (await client.get_task(task.id)).id == task.id
            listed, _ = await client.list_tasks()
            assert [t.id for t in listed] == [task.id]

    async def test_a_call_made_in_process_is_not_narrowed(self) -> None:
        server = A2AServer(agent=_echo_agent(), api_keys=KEYS)
        async with _http(server) as http:
            task = await _client(http, ALICE_KEY).send_message(_message("hello"))
        fetched = await server.handle_v1("GetTask", {"id": task.id})
        assert fetched["id"] == task.id
        listed = await server.handle_v1("ListTasks", {})
        assert [t["id"] for t in listed["tasks"]] == [task.id]

    def test_keys_and_principals_must_be_named(self) -> None:
        with pytest.raises(ValueError, match="api_keys"):
            A2AServer(agent=_echo_agent(), api_keys={"": "alice"})
        with pytest.raises(ValueError, match="api_keys"):
            A2AServer(agent=_echo_agent(), api_keys={"some-key": ""})


class TestStoredWebhookCredentials:
    async def test_push_credentials_are_never_sent_back(self) -> None:
        server = A2AServer(
            agent=_question_agent(),
            api_key=ALICE_KEY,
            push_notifications=PushNotificationSettings(allow_private_urls=True),
        )
        async with _http(server) as http:
            headers = {"Authorization": f"Bearer {ALICE_KEY}"}
            sent = await http.post(
                "/message:send",
                json={
                    "message": {
                        "role": "ROLE_USER",
                        "parts": [{"text": "deploy"}],
                        "messageId": "m",
                    }
                },
                headers=headers,
            )
            task_id = sent.json()["task"]["id"]
            body = _push_config(task_id).model_dump(exclude_none=True)
            created = await http.post(
                f"/tasks/{task_id}/pushNotificationConfigs", json=body, headers=headers
            )
            assert created.status_code == 200
            config_id = created.json()["id"]
            fetched = await http.get(
                f"/tasks/{task_id}/pushNotificationConfigs/{config_id}", headers=headers
            )
            listed = await http.get(f"/tasks/{task_id}/pushNotificationConfigs", headers=headers)

            answers = created.text + fetched.text + listed.text
            assert WEBHOOK_SECRET not in answers, "a stored webhook credential was sent back"
            assert WEBHOOK_TOKEN not in answers
            assert fetched.json()["url"] == "http://127.0.0.1:9/hook"
            assert fetched.json()["authentication"] == {"scheme": "Bearer"}

        # Delivery still uses what was stored.
        stored = server.push_notifications.get(task_id, config_id)  # type: ignore[union-attr]
        assert stored is not None
        assert stored.token == WEBHOOK_TOKEN


class TestTaskCeiling:
    async def test_the_oldest_finished_task_makes_room(self) -> None:
        server = A2AServer(agent=_echo_agent(), allow_unauthenticated=True, max_tasks=2)
        async with _http(server) as http:
            client = _client(http, None)
            first = await client.send_message(_message("one"))
            second = await client.send_message(_message("two"))
            third = await client.send_message(_message("three"))
            listed, _ = await client.list_tasks()
            assert {t.id for t in listed} == {second.id, third.id}
            with pytest.raises(A2AClientError) as gone:
                await client.get_task(first.id)
            assert gone.value.code == TASK_NOT_FOUND

    async def test_a_server_full_of_waiting_tasks_refuses_a_new_one(self) -> None:
        server = A2AServer(agent=_question_agent(), allow_unauthenticated=True, max_tasks=2)
        async with _http(server) as http:
            client = _client(http, None)
            first = await client.send_message(_message("one"))
            await client.send_message(_message("two"))
            with pytest.raises(A2AClientError) as full:
                await client.send_message(_message("three"))
            assert full.value.code == UNSUPPORTED_OPERATION
            assert "max_tasks" in full.value.message
            listed, _ = await client.list_tasks()
            assert len(listed) == 2
            # A task that is already there can still be answered.
            done = await client.send_message(_message("eu-frankfurt-1", task_id=first.id))
            assert done.status.state == TaskState.completed

    def test_the_ceiling_has_a_default_and_can_be_lifted(self) -> None:
        from locus.a2a.protocol import DEFAULT_MAX_TASKS

        assert A2AServer(agent=_echo_agent())._max_tasks == DEFAULT_MAX_TASKS
        assert A2AServer(agent=_echo_agent(), max_tasks=None)._max_tasks is None
        with pytest.raises(ValueError, match="max_tasks"):
            A2AServer(agent=_echo_agent(), max_tasks=0)
