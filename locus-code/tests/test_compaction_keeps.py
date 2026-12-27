# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What an automatic compaction clears is kept whole, and the model is told how to read it.

Every test runs a real compaction: a model with a small context window reads
files until the agent has to make room.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from locus.core.messages import Message, ToolCall
from locus.models.base import ModelResponse
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import dropped, models
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

FILES = 12
KEY = re.compile(r'fetch_tool_result\(key="([^"]+)"\)')
READ = "[This result was cleared when the conversation was compacted to make room: "
UNREAD = "[This result was cleared before you could read it: "


@pytest.fixture
def small_window(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dozen files that together fill the window of the model."""
    for number in range(1, FILES + 1):
        lines = (f"file {number} line {n}: {'x' * 40}\n" for n in range(240))
        (project / f"big{number}.txt").write_text("".join(lines), encoding="utf-8")
    monkeypatch.setattr(models, "working_window", lambda details: 60_000)


class Scripted:
    """The demo model on a script, keeping every tool result each request carried."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, steps: Any) -> None:
        self.requests: list[list[str]] = []
        self.steps = steps
        answer = DemoModel.complete

        async def complete(model: Any, messages: Any, tools: Any = None, **more: Any) -> Any:
            if tools:
                held = [str(m.content) for m in messages if m.role.value == "tool"]
                self.requests.append(held)
            return await answer(model, messages, tools, **more)

        def script(model: Any, request: Any, prompt: str, results: list[str], offered: Any) -> Any:
            return self.steps(len(self.requests), self.requests[-1])

        monkeypatch.setattr(DemoModel, "complete", complete)
        monkeypatch.setattr(DemoModel, "_script", script)

    def notes(self, start: str) -> list[str]:
        return [result for result in self.requests[-1] if result.startswith(start)]


def one_at_a_time(call: int, results: list[str]) -> Any:
    if call <= FILES:
        return tool_call("read", call_id=f"read_{call}", path=f"big{call}.txt")
    return text("Done.")


def all_at_once(call: int, results: list[str]) -> Any:
    """Every file in one step: more than the window holds."""
    if call > 1:
        return text("Done.")
    calls = [
        ToolCall(id=f"read_{n}", name="read", arguments={"path": f"big{n}.txt"})
        for n in range(1, FILES + 1)
    ]
    return ModelResponse(
        message=Message.assistant(content=None, tool_calls=calls),
        usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        stop_reason="tool_calls",
    )


async def run(project: Path, host: RecordingHost | None = None) -> Session:
    session = await Session.create(
        cwd=project, host=host or RecordingHost(), model="demo:coder", mode="auto"
    )
    await session.prompt(say("read every big file"))
    return session


def compacted(host: RecordingHost) -> bool:
    return any(title == "Conversation compacted" for _, title, _ in host.notices)


async def test_a_result_compaction_cleared_is_kept_whole_under_a_key(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(monkeypatch, one_at_a_time)
    host = RecordingHost()
    session = await run(project, host)

    assert compacted(host), "the files filled the window: the agent made room by itself"
    cleared = model.notes(READ)
    assert cleared, "results it had read were cleared, and say so"
    assert not model.notes(UNREAD) and not model.notes("[output cleared to free context")
    first = cleared[0]
    assert "characters from read (big1.txt)" in first and "a page at a time" in first
    # Nothing is lost: the text is in the session's store, under the key the note names.
    key = KEY.search(first)
    assert key is not None and key.group(1) == dropped.key_for("read_1")
    kept = session.store.kept_result(key.group(1))
    assert kept is not None and "file 1 line 0: " in kept and "file 1 line 239: " in kept
    assert "file 12 line 5: " in "".join(model.requests[-1]), "the newest result is sent whole"
    await session.close()


async def test_the_agent_reads_a_cleared_result_back_by_its_key(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def steps(call: int, results: list[str]) -> Any:
        if call <= FILES:
            return one_at_a_time(call, results)
        if call == FILES + 1:
            found = KEY.search(next(r for r in results if r.startswith(READ)))
            assert found is not None
            return tool_call("fetch_tool_result", call_id="fetch_1", key=found.group(1))
        return text("Done.")

    model = Scripted(monkeypatch, steps)
    session = await run(project)

    assert "file 1 line 0: " in model.requests[-1][-1], "the page it asked for came back"
    await session.close()


async def test_results_cleared_before_the_model_read_them_say_so_and_are_kept(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(monkeypatch, all_at_once)
    host = RecordingHost()
    session = await run(project, host)

    assert compacted(host)
    unread = model.notes(UNREAD)
    assert unread, "more came back in one step than the window holds"
    assert not model.notes(READ), "none of them had been sent to the model"
    assert all("one at a time, each in a step of its own" in note for note in unread)
    for note in unread:
        key = KEY.search(note)
        assert key is not None
        kept = session.store.kept_result(key.group(1))
        assert kept is not None and " line 239: " in kept, "kept whole, though never read"
    await session.close()


async def test_the_notes_stand_when_the_session_is_taken_up_again(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(monkeypatch, one_at_a_time)
    first = await run(project)
    before = model.notes(READ)
    assert before
    await first.close()
    assert json.loads((first.store.dir / "dropped.json").read_text())

    model.steps = lambda call, results: text("Still here.")
    again = await Session.open(store=SessionStore(project, first.id), host=RecordingHost())
    await again.prompt(say("go on"))

    assert model.notes(READ)[: len(before)] == before, "the same notes, with the same keys"
    assert not model.notes("[output cleared to free context")
    await again.close()


async def test_with_the_observation_pack_on_every_cleared_result_still_has_a_way_back(
    project: Path, home: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / "settings.json").write_text(json.dumps({"observationPack": True}), encoding="utf-8")
    model = Scripted(monkeypatch, one_at_a_time)
    host = RecordingHost()
    session = await run(project, host)

    assert compacted(host)
    # What the pack archived names the id obs_recall reads; what it did not take is
    # kept under a key. Either way, none is left with "call the tool again" alone.
    last = model.requests[-1]
    assert not [result for result in last if result.startswith("[output cleared to free context")]
    whole = [result for result in last if " line 239: " in result]
    by_id = [result for result in last if "obs_" in result[:600] and result not in whole]
    by_key = model.notes(READ)
    assert len(whole) + len(by_id) + len(by_key) == len(last) == FILES
    assert by_id or by_key
    await session.close()


def test_the_note_says_whether_the_result_was_read() -> None:
    item = dropped.Seen("call_9", "bash", "make test", "x" * 5000)

    read, unread = dropped.cleared_note(item, read=True), dropped.cleared_note(item, read=False)

    assert read.startswith(READ + "5,000 characters from bash (make test).")
    assert unread.startswith(UNREAD) and "one at a time, each in a step of its own" in unread
    assert "one at a time" not in read
    for note in (read, unread):
        assert f'fetch_tool_result(key="{dropped.key_for("call_9")}")' in note
