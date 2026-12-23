# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A question the agent does not wait for: ``ask_user`` with ``wait`` false."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import session as session_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.views import Question

QUESTION = {
    "question": "Which database should the service use?",
    "header": "Database",
    "options": [
        {"label": "Postgres", "description": "What the other services use"},
        {"label": "SQLite", "description": "No server to run"},
    ],
}


class SlowHost(RecordingHost):
    """A host whose person answers a question when the test says so."""

    can_wake = True
    interactive = True

    def __init__(self) -> None:
        super().__init__()
        self.asked = asyncio.Event()
        self.release = asyncio.Event()
        self.reply: list[str] | None = ["Postgres"]
        self.wakes: list[tuple[str, str, bool]] = []

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        self.questions.append(questions)
        self.asked.set()
        await self.release.wait()
        return self.reply

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        self.wakes.append((wake_id, title, withdrawn))


def ask(call_id: str = "a1", **more: Any) -> Any:
    return tool_call("ask_user", call_id=call_id, arguments={"questions": [QUESTION], **more})


def read(call_id: str) -> Any:
    return tool_call("read", call_id=call_id, arguments={"path": "README.md"})


async def opened(project: Path, host: RecordingHost) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder")


async def settled() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_the_agent_goes_on_and_the_answer_comes_in_with_a_later_result(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = SlowHost()
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if not results:
            return ask(wait=False)
        if len(results) == 1:
            # The person answers while the agent is at its next step.
            host.release.set()
            return read("r1")
        if len(results) == 2:
            return read("r2")
        return text("Using Postgres.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    result = await session.prompt(say("set up the service"))

    assert result.text == "Using Postgres."
    assert seen[0].startswith("Question q1 is with the user, and you were not made to wait.")
    carried = [r for r in seen[1:] if "The user answered question q1" in r]
    assert len(carried) == 1, "the answer is added to one result, once"
    assert "Which database should the service use?\n  Answer: Postgres" in carried[0]
    assert carried[0].startswith("# Demo project") or "Demo project" in carried[0]
    assert len(host.questions) == 1
    assert not session._asked and not host.wakes
    await session.close()


async def test_an_answer_that_comes_as_the_agent_finishes_sends_it_on_in_the_same_turn(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = SlowHost()
    prompts: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        prompts.append(prompt)
        if "As you were finishing" in prompt:
            return text("Postgres it is: the schema is written.")
        if not results:
            return ask(wait=False)
        host.release.set()
        return text("I did what I could without the answer.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    result = await session.prompt(say("set up the service"))

    assert result.text == "Postgres it is: the schema is written."
    assert "The user answered question q1" in prompts[-1]
    assert session.meta.turns == 1, "it is one turn, not two"
    assert not host.wakes
    await session.close()


async def test_an_answer_after_the_turn_asks_for_a_turn_and_starts_it_with_the_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = SlowHost()
    prompts: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        prompts.append(prompt)
        if "Nobody typed this message" in prompt:
            return text("Went on with Postgres.")
        if not results:
            return ask(wait=False)
        return text("Waiting for your answer on the database.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    first = await session.prompt(say("set up the service"))
    assert first.text == "Waiting for your answer on the database."
    assert list(session._asked) == ["q1"] and not host.wakes

    host.release.set()
    await settled()
    assert not session._asked
    ((wake_id, title, withdrawn),) = host.wakes
    assert title == "Going on: you answered a question" and not withdrawn

    second = await session.wake(wake_id)

    assert second.text == "Went on with Postgres."
    assert "The user answered question q1" in prompts[-1]
    assert "Answer: Postgres" in prompts[-1]
    await session.close()


async def test_a_dismissed_question_is_told_with_the_next_message_and_wakes_nobody(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = SlowHost()
    host.reply = None
    prompts: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        prompts.append(prompt)
        if not results and len(prompts) == 1:
            return ask(wait=False)
        return text("ok")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    await session.prompt(say("set up the service"))
    host.release.set()
    await settled()
    assert not host.wakes
    await session.prompt(say("go on"))

    assert "The user dismissed question q1 without answering" in prompts[-1]
    await session.close()


async def test_only_so_many_questions_wait_at_once(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = SlowHost()
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        if len(results) <= session_mod.QUESTIONS_WAITING:
            return ask(f"a{len(results)}", wait=False)
        return text("waiting")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await opened(project, host)

    await session.prompt(say("ask me everything"))

    assert all(r.startswith("Question q") for r in seen[: session_mod.QUESTIONS_WAITING])
    assert seen[-1].startswith("Error: 3 questions are waiting for the user already (q1, q2, q3)")
    assert len(session._asked) == session_mod.QUESTIONS_WAITING
    await session.close()
    await settled()
    assert not session._asked, "closing the session takes the questions back"


async def test_waiting_is_still_the_default(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen[:] = results
        return ask() if not results else text("SQLite then.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host.answers = ["SQLite"]
    session = await opened(project, host)

    await session.prompt(say("set up the service"))

    assert seen[0].startswith("The user answered:")
    assert "Answer: SQLite" in seen[0]
    assert not session._asked
    await session.close()
