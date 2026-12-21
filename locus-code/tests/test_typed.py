# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the person types while the agent works is read at its next step."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, Wire, say
from locus_code.engine import acp_agent, typed
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session


class Typing(RecordingHost):
    """A host whose person types while the agent works."""

    def __init__(self) -> None:
        super().__init__()
        #: What they typed and the agent has not read.
        self.queue: list[str] = []
        self.asked = 0

    async def typed(self) -> list[str]:
        self.asked += 1
        taken, self.queue = self.queue, []
        return taken


def read(call_id: str) -> Any:
    return tool_call("read", call_id=call_id, arguments={"path": "README.md"})


async def opened(project: Path, host: RecordingHost) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder")


def types(session_of: list[Session], host: Typing, *messages: str) -> None:
    """The person types ``messages`` now, and their interface says how many wait."""
    host.queue.extend(messages)
    session_of[0].typed_waiting(len(host.queue))


# ------------------------------------------------------------ in a session --


async def test_a_message_typed_while_the_agent_works_is_read_with_its_next_result(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Typing()
    holder: list[Session] = []
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if not results:
            # The person sees where this is going and types while the call runs.
            types(holder, host, "use tabs, not spaces")
            return read("r1")
        if len(results) == 1:
            return read("r2")
        return text("Done, with tabs.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)
    holder.append(session)

    result = await session.prompt(say("format the project"))

    assert result.text == "Done, with tabs."
    assert seen[0].startswith("# Demo project") or "Demo project" in seen[0]
    assert "The user typed this while you were working" in seen[0]
    assert seen[0].rstrip().endswith("- use tabs, not spaces]")
    assert "The user typed this" not in seen[1], "it is added to one result, once"
    assert host.asked == 1 and host.queue == []
    await session.close()


async def test_nothing_typed_means_nobody_is_asked(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Typing()

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        return read("r1") if not results else text("Read it.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    await session.prompt(say("read the readme"))

    assert host.asked == 0
    await session.close()


async def test_a_turn_that_ends_without_a_tool_call_leaves_the_message_with_the_person(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Typing()
    holder: list[Session] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        types(holder, host, "and the tests too")
        return text("Nothing to run.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)
    holder.append(session)

    await session.prompt(say("what would you run?"))

    assert host.asked == 0
    assert host.queue == ["and the tests too"], "their interface sends it as the next turn"
    assert session._typed.waiting == 0, "the next turn does not start with a stale count"
    await session.close()


async def test_a_count_that_arrives_between_turns_is_not_kept(project: Path) -> None:
    host = Typing()
    session = await opened(project, host)

    session.typed_waiting(3)

    assert session._typed.waiting == 0
    await session.close()


async def test_the_message_is_in_the_transcript_where_the_agent_read_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Typing()
    holder: list[Session] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not results:
            types(holder, host, "skip the vendor folder")
            return read("r1")
        return text("Skipped it.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)
    holder.append(session)
    await session.prompt(say("lint everything"))

    kinds = [(e.get("kind"), e.get("text")) for e in session.store.shown()]
    said = [text_ for kind, text_ in kinds if kind == "user"]
    assert said == ["lint everything", "skip the vendor folder"]
    assert kinds.index(("user", "skip the vendor folder")) < kinds.index(
        ("assistant", "Skipped it.")
    )

    again = Typing()
    session.host = again  # type: ignore[assignment]
    await session.replay()
    assert again.user == ["lint everything", "skip the vendor folder"]
    await session.close()


async def test_a_host_that_fails_to_hand_them_over_does_not_stop_the_turn(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(Typing):
        async def typed(self) -> list[str]:
            raise ConnectionError("the interface went away")

    host = Broken()
    holder: list[Session] = []
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if not results:
            holder[0].typed_waiting(1)
            return read("r1")
        return text("Read it.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)
    holder.append(session)

    result = await session.prompt(say("read the readme"))

    assert result.text == "Read it."
    assert "The user typed this" not in seen[0]
    await session.close()


async def test_empty_messages_are_dropped_and_a_very_long_one_is_cut(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Typing()
    holder: list[Session] = []
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if not results:
            types(holder, host, "   ", "x" * (typed.MAX_CHARS + 500))
            return read("r1")
        return text("Read it.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)
    holder.append(session)

    await session.prompt(say("read the readme"))

    note = seen[0].split("The user typed this", 1)[1]
    assert note.count("\n- ") == 1
    assert "x" * typed.MAX_CHARS in note and "x" * (typed.MAX_CHARS + 1) not in note
    await session.close()


# ---------------------------------------------------------------- the hook --


async def test_a_call_that_failed_carries_nothing_and_the_next_one_does() -> None:
    taken: list[int] = []

    async def take() -> list[str]:
        taken.append(1)
        return ["stop after this file"]

    hook = typed.Typed(take)
    hook.waiting = 1
    failed = SimpleNamespace(result=None)
    await hook.on_after_tool_call(failed)
    assert failed.result is None and not taken and hook.waiting == 1

    ended = SimpleNamespace(result="exit 0\nok")
    await hook.on_after_tool_call(ended)
    assert ended.result.startswith("exit 0\nok\n\n[The user typed this while you were working.")
    assert ended.result.endswith("- stop after this file]")
    assert hook.waiting == 0 and len(taken) == 1


async def test_two_calls_that_end_together_ask_once() -> None:
    asked = 0

    async def take() -> list[str]:
        nonlocal asked
        asked += 1
        await asyncio.sleep(0.01)
        return ["one message"]

    hook = typed.Typed(take)
    hook.waiting = 1
    first, second = SimpleNamespace(result="a"), SimpleNamespace(result="b")
    await asyncio.gather(hook.on_after_tool_call(first), hook.on_after_tool_call(second))

    assert asked == 1
    assert sorted("one message" in r.result for r in (first, second)) == [False, True]


# ---------------------------------------------------------------- the wire --


class Conn:
    """The engine's side of a connection, answering ``locus/typed`` from a script."""

    def __init__(self, answer: Any = None, *, hangs: bool = False) -> None:
        self.answer = answer
        self.hangs = hangs
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def ext_method(self, method: str, params: dict[str, Any]) -> Any:
        self.calls.append((method, params))
        if self.hangs:
            await asyncio.sleep(60)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def acp_host(conn: Conn) -> acp_agent.AcpHost:
    return acp_agent.AcpHost(conn, "s1", can_ask=True, owner=acp_agent.LocusCodeAgent())


async def test_the_client_is_asked_for_what_was_typed() -> None:
    conn = Conn({"messages": ["first", "second", 3, None]})

    assert await acp_host(conn).typed() == ["first", "second"]
    assert conn.calls == [("locus/typed", {"sessionId": "s1"})]


@pytest.mark.parametrize(
    "answer", [None, {}, {"messages": "one"}, [], RuntimeError("no such method")]
)
async def test_a_client_that_answers_anything_else_typed_nothing(answer: Any) -> None:
    assert await acp_host(Conn(answer)).typed() == []


async def test_a_client_that_does_not_answer_does_not_hold_the_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(acp_agent.host, "TYPED_SECONDS", 0.05)

    assert await asyncio.wait_for(acp_host(Conn(hangs=True)).typed(), 5) == []


async def test_the_count_a_client_sends_reaches_the_session() -> None:
    agent = acp_agent.LocusCodeAgent()
    counts: list[int] = []
    agent.sessions["s1"] = SimpleNamespace(typed_waiting=counts.append)  # type: ignore[assignment]

    await agent.ext_notification("locus/waiting", {"sessionId": "s1", "count": 2})
    await agent.ext_notification("locus/waiting", {"sessionId": "s1", "count": "many"})
    await agent.ext_notification("locus/waiting", {"sessionId": "s1", "count": True})
    await agent.ext_notification("locus/waiting", {"sessionId": "gone", "count": 1})
    await agent.ext_notification("locus/other", {"sessionId": "s1", "count": 9})

    assert counts == [2]


async def test_over_the_wire_a_typed_message_is_taken_and_read(home: Path, project: Path) -> None:
    wire = await Wire.start(home, "--model", "demo:coder")
    try:
        await wire.initialize()
        opened_ = await wire.request("session/new", {"cwd": str(project), "mcpServers": []})
        session_id = opened_["sessionId"]
        wire.handlers["_locus/typed"] = lambda params: {"messages": ["and say goodbye"]}

        command = {"tool": "bash", "args": {"command": "sleep 0.6; echo hello"}}
        turn = asyncio.create_task(wire.prompt(session_id, "json " + json.dumps(command)))
        # The person types once the command is running.
        await wire.until(
            lambda: any(u.get("status") == "in_progress" for u in wire.of("tool_call_update"))
        )
        await wire.notify("_locus/waiting", {"sessionId": session_id, "count": 1})
        result = await turn

        assert result["stopReason"] == "end_turn"
        asked = [params for method, params in wire.requests if method == "_locus/typed"]
        assert asked == [{"sessionId": session_id}]
        assert "hello" in wire.said() and "- and say goodbye]" in wire.said()

        # A session opened again shows the message as theirs.
        wire.updates.clear()
        await wire.request(
            "session/load", {"sessionId": session_id, "cwd": str(project), "mcpServers": []}
        )
        theirs = [u["content"]["text"] for u in wire.of("user_message_chunk")]
        assert theirs[-1] == "and say goodbye"
    finally:
        wire.proc.terminate()
        await wire.proc.wait()
