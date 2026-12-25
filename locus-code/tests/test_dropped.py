# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``drop_tool_result``: one result out of the conversation, and still kept."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.core.messages import Message, Role, ToolCall
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import dropped
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

LONG = "line of a long file\n" * 200


def conversation(*results: tuple[str, str, str]) -> list[Message]:
    """A user message, then one call and its result for each ``(id, tool, content)``."""
    messages = [Message(role=Role.USER, content="go")]
    for call_id, name, content in results:
        call = ToolCall(id=call_id, name=name, arguments={"path": f"{call_id}.txt"})
        messages.append(Message(role=Role.ASSISTANT, content="", tool_calls=[call]))
        messages.append(Message(role=Role.TOOL, content=content, tool_call_id=call_id))
    return messages


class Kept:
    def __init__(self) -> None:
        self.saved: dict[str, str] = {}

    def __call__(self, key: str, content: str) -> None:
        self.saved[key] = content


async def sent(holder: dropped.Dropped, messages: list[Message]) -> list[Message]:
    event = SimpleNamespace(messages=messages)
    await holder.on_before_model_call(event)
    return list(event.messages)


# ---------------------------------------------------------------- by itself --


async def test_the_longest_results_are_listed_with_their_ids(tmp_path: Path) -> None:
    holder = dropped.Dropped(tmp_path / "dropped.json", Kept())
    assert "nothing worth dropping" in holder.listing()
    await sent(
        holder, conversation(("a", "read", LONG), ("b", "bash", "ok"), ("c", "grep", LONG * 2))
    )
    listing = holder.listing()
    lines = [line for line in listing.splitlines() if line.startswith("- call_id ")]
    assert lines == [
        f"- call_id c: {len(LONG) * 2:,} characters from grep (c.txt)",
        f"- call_id a: {len(LONG):,} characters from read (a.txt)",
    ]


async def test_a_dropped_result_is_kept_and_a_note_is_sent_in_its_place(tmp_path: Path) -> None:
    kept = Kept()
    holder = dropped.Dropped(tmp_path / "dropped.json", kept)
    messages = conversation(("a", "read", LONG), ("b", "bash", LONG))
    assert await sent(holder, messages) == messages, "nothing dropped: sent as it is"

    said = holder.drop("a", "the file was read\nand summarized")
    assert said.startswith(f"Dropped {len(LONG):,} characters from read (a.txt).")
    assert 'under the key "locus:result:dropped:0:drop_tool_result:a"' in said
    assert kept.saved == {"locus:result:dropped:0:drop_tool_result:a": LONG}

    out = await sent(holder, messages)
    assert out[2].content.startswith("[This result was taken out of the conversation")
    assert "Reason: the file was read and summarized." in out[2].content
    assert 'fetch_tool_result(key="locus:result:dropped:0:drop_tool_result:a")' in out[2].content
    assert out[4].content == LONG, "the other result is untouched"
    assert messages[2].content == LONG, "the conversation itself is not changed"
    assert len(out[2].content) < 400
    assert holder.count == 1


async def test_what_cannot_be_dropped_is_refused_in_plain_words(tmp_path: Path) -> None:
    kept = Kept()
    holder = dropped.Dropped(tmp_path / "dropped.json", kept)
    await sent(holder, conversation(("a", "read", LONG), ("b", "bash", "short")))
    assert holder.drop("zzz").startswith("Error: no result with call_id zzz")
    assert holder.drop("b").startswith("Error: that result is 5 characters, too short")
    assert not holder.drop("a").startswith("Error")
    assert holder.drop("a") == "Error: the result of a was dropped already."
    assert list(kept.saved) == ["locus:result:dropped:0:drop_tool_result:a"]


async def test_what_was_dropped_stays_dropped_in_a_session_opened_again(tmp_path: Path) -> None:
    path = tmp_path / "dropped.json"
    first = dropped.Dropped(path, Kept())
    messages = conversation(("call/1 x", "read", LONG))
    await sent(first, messages)
    first.drop("call/1 x")
    assert dropped.key_for("call/1 x") == "locus:result:dropped:0:drop_tool_result:call-1-x"

    again = dropped.Dropped(path, Kept())
    out = await sent(again, messages)
    assert out[2].content.startswith("[This result was taken out")
    assert "nothing worth dropping" in again.listing()

    path.write_text("not json")
    broken = dropped.Dropped(path, Kept())
    assert (await sent(broken, messages))[2].content == LONG


def test_the_result_line() -> None:
    assert dropped.summary("Dropped 4,000 characters from read (a.txt). From the next step on") == (
        "Dropped 4,000 characters from read (a.txt)"
    )
    listing = "The longest results in the conversation. Drop one…:\n- call_id a: 1\n- call_id b: 2"
    assert dropped.summary(listing) == "2 listed"
    assert dropped.summary("Error: no result with call_id x is in the conversation.").startswith(
        "Error: no result"
    )


# -------------------------------------------------------------- in a session --


async def test_the_agent_drops_a_result_and_reads_it_back(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "big.txt").write_text(LONG)
    seen: list[list[str]] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen.append(list(results))
        step = len(results)
        if step == 0:
            return tool_call("read", call_id="r1", arguments={"path": "big.txt"})
        if step == 1:
            return tool_call("drop_tool_result", call_id="d1", arguments={})
        if step == 2:
            arguments = {"call_id": "r1", "reason": "read and done with"}
            return tool_call("drop_tool_result", call_id="d2", arguments=arguments)
        if step == 3:
            return tool_call(
                "fetch_tool_result",
                call_id="f1",
                arguments={"key": "locus:result:dropped:0:drop_tool_result:r1"},
            )
        return text("Done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "drop_tool_result" in session.status()["tools"]
    await session.prompt(say("go"))

    assert host.requests == [], "its own bookkeeping is not asked about"
    assert "line of a long file" in seen[1][0]
    assert "- call_id r1:" in seen[2][1] and "from read (big.txt)" in seen[2][1]
    # From the step after the drop, the note stands where the file was.
    assert seen[3][0].startswith("[This result was taken out of the conversation")
    assert "Reason: read and done with." in seen[3][0]
    assert seen[3][2].startswith("Dropped ")
    # And it reads back whole.
    assert "line of a long file" in seen[4][3]

    listed, dropped_view = host.by_tool("drop_tool_result")
    assert listed.title == "Drop result" and listed.summary == "1 listed"
    assert dropped_view.title == "Drop result(r1)"
    assert (dropped_view.summary or "").startswith("Dropped ")

    # The saved conversation still has the file; the next turn is sent the note.
    state = await session.agent.get_state(session.id)
    assert any("line of a long file" in str(m.content) for m in state.messages)
    session_id = session.id
    await session.close()

    seen.clear()
    reopened = await Session.open(
        store=SessionStore(project.resolve(), session_id), host=RecordingHost()
    )
    assert reopened._dropped.count == 1
    await reopened.close()


async def test_a_subagent_is_not_given_the_tool(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    from locus_code.engine import tools as tools_mod

    assert dropped.NAME in tools_mod.MAIN_ONLY
    await session.close()
