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
from locus.memory.compaction import CLEARED_OUTPUT_KEY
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


# ------------------------------------------- what a compaction took of the turn --


def cleared(message: Message, said: str = "returned 5000 characters") -> Message:
    """``message`` as the SDK leaves a result it cleared."""
    return message.model_copy(
        update={
            "content": f"[output cleared to free context: {said}. Call the tool again if you "
            "need it.]",
            "metadata": {CLEARED_OUTPUT_KEY: True},
        }
    )


def test_a_cleared_result_is_named_with_the_call_that_reads_it_back() -> None:
    key = dropped.key_for("call_4")
    known = {key: "read (logs/log04.txt)"}
    read = dropped.Seen("call_4", "read", "logs/log04.txt", "stub", {"path": "logs/log04.txt"})
    page = dropped.Seen("call_8", dropped.FETCH, key, "stub", {"key": key, "offset": 16000})
    first = dropped.Seen("call_9", dropped.FETCH, key, "stub", {"key": key})
    other = dropped.Seen("call_10", dropped.FETCH, "obs_1", "stub", {"key": "obs_1"})

    assert dropped.way_back(read, True, known) == (
        "read (logs/log04.txt)",
        f'fetch_tool_result(key="{key}")',
    )
    # A page is named for the result it is a page of, and read from it again.
    assert dropped.way_back(page, False, known) == (
        "read (logs/log04.txt), from character 16,000",
        f'fetch_tool_result(key="{key}", offset=16000)',
    )
    assert dropped.way_back(first, True, known)[1] == f'fetch_tool_result(key="{key}", offset=0)'
    # What is not kept here has its way back in the stub that stands for it.
    assert dropped.way_back(read, False, known) == ("read (logs/log04.txt)", dropped.IN_ITS_PLACE)
    assert dropped.way_back(other, False, known) == (
        "fetch_tool_result (obs_1)",
        dropped.IN_ITS_PLACE,
    )


def test_the_note_after_a_compaction_lists_each_result_on_a_line() -> None:
    one = dropped.gone_note([("read (a.txt)", 'fetch_tool_result(key="k1")')])
    many = dropped.gone_note(
        [(f"read ({n}.txt)", f'fetch_tool_result(key="k{n}")') for n in range(dropped.NAMED + 2)]
    )

    assert one.startswith(
        "[Before you answer: the conversation was just compacted to make room, and 1 result of "
        "this turn is no longer in it. Each is read back with the call beside it:\n"
        '- read (a.txt): fetch_tool_result(key="k1")\n'
        "The note in the place of each has its lines nearest to the request, where it has such "
        "lines: what those lines show, you have seen. For anything else read the result back. "
        "A long result comes a page at a time: go on from the next_offset a page names until "
        "it says end. Read back one at a time"
    )
    assert f"and {dropped.NAMED + 2} results of this turn are no longer in it." in many
    assert many.count("\n- read (") == dropped.NAMED
    assert "\n- and 2 more, each named by the note in its place\n" in many


LINES = "These are some of its lines, not the result: read it back for what they do not show.]"


def a_log(error_at: int = 120) -> str:
    """Three hundred lines alike, and one that says what stopped."""
    rows = [f"{n:4d}\tINFO worker flushed batch {n}" for n in range(1, 301)]
    rows[error_at - 1] = f"{error_at:4d}\tERROR worker stopped: code=E-4411"
    return "\n".join(rows)


def test_a_note_carries_the_lines_of_the_result_nearest_to_the_request() -> None:
    item = dropped.Seen("call_4", "read", "logs/log04.txt", a_log())
    plain = dropped.cleared_note(item, read=True)
    asked = [Message(role=Role.USER, content="List the code of the ERROR line of each file.")]

    note = dropped.cleared_note(item, read=True, said=dropped.asked(asked, 0))

    assert note == (
        plain[:-1] + " Of its lines, the nearest to the request:\n"
        " 120\tERROR worker stopped: code=E-4411\n" + LINES
    )
    # Words that are all over the result, or nowhere in it, add no lines.
    for words in ("Which worker flushed a batch?", "Summarize it.", ""):
        said = dropped.asked([Message(role=Role.USER, content=words)], 0)
        assert dropped.cleared_note(item, read=True, said=said) == plain
    assert dropped.asked(asked, -1) == frozenset(), "no request, no words"


async def test_a_cleared_result_of_the_turn_at_work_has_those_lines_and_an_older_one_has_not(
    tmp_path: Path,
) -> None:
    kept = Kept()
    holder = dropped.Dropped(tmp_path / "dropped.json", kept)
    first = conversation(("call_1", "read", a_log(40)))
    messages = [
        *first,
        Message(role=Role.ASSISTANT, content="Read."),
        Message(role=Role.USER, content="Now list the code of the ERROR line of each file."),
        *conversation(("call_2", "read", a_log(120)), ("call_3", "read", LONG))[1:],
    ]
    await sent(holder, messages)
    await holder.on_before_compaction(SimpleNamespace(messages=messages))
    # The compaction clears everything but the newest result.
    after = [
        cleared(m) if m.role == Role.TOOL and m.tool_call_id != "call_3" else m for m in messages
    ]

    request = await sent(holder, after)

    older, of_the_turn = request[2].content, request[6].content
    assert older.endswith(f'fetch_tool_result(key="{dropped.key_for("call_1")}").]')
    assert of_the_turn.endswith(
        f'fetch_tool_result(key="{dropped.key_for("call_2")}"). Of its lines, the nearest to '
        "the request:\n 120\tERROR worker stopped: code=E-4411\n" + LINES
    )
    # Both are kept whole, and the notes stay as they were said.
    assert kept.saved[dropped.key_for("call_2")] == a_log(120)
    assert [m.content for m in await sent(holder, after)] == [m.content for m in request]


async def test_a_result_that_was_a_note_already_is_not_one_the_compaction_took(
    tmp_path: Path,
) -> None:
    kept = Kept()
    holder = dropped.Dropped(tmp_path / "dropped.json", kept)
    messages = conversation(("call_1", "read", LONG), ("call_2", "read", LONG))
    key = dropped.key_for("call_2")
    page = ToolCall(id="call_3", name=dropped.FETCH, arguments={"key": key, "offset": 0})
    messages += [
        Message(role=Role.ASSISTANT, content="", tool_calls=[page]),
        Message(role=Role.TOOL, content=LONG, tool_call_id="call_3"),
        *conversation(("call_4", "read", LONG))[1:],
    ]
    # The second result was held back: a note stands for it, and the page is its content.
    holder.stand("call_2", "[Held back, not read yet: 3,800 characters from read (call_2.txt).]")
    await sent(holder, messages)
    await holder.on_before_compaction(SimpleNamespace(messages=messages))
    # The compaction clears everything but the newest result.
    after = [
        cleared(m) if m.role == Role.TOOL and m.tool_call_id != "call_4" else m for m in messages
    ]
    after[6] = cleared(messages[6], f"fetch_tool_result(key='{key}', offset=0) returned 3800")

    request = await sent(holder, after)

    said = request[-1].content
    assert said.startswith(LONG), "the newest result is whole, and the note follows it"
    assert not request[6].content.startswith("[A page of"), "a cleared page is a stub, not a page"
    assert "and 2 results of this turn are no longer in it." in said
    assert f'\n- read (call_1.txt): fetch_tool_result(key="{dropped.key_for("call_1")}")\n' in said
    # The page is named for the file it is a page of; the held-back note is not named.
    assert (
        f'\n- read (call_2.txt), from character 0: fetch_tool_result(key="{key}", offset=0)\n'
        in said
    )
    assert said.count("\n- ") == 2
    assert request[4].content.startswith("[Held back, not read yet"), "its note still stands"
    # The next step says nothing new, and the note stays where it was said.
    again = await sent(holder, after)
    assert [m.content for m in again] == [m.content for m in request]


async def test_a_page_read_back_says_which_call_it_is_a_page_of(tmp_path: Path) -> None:
    holder = dropped.Dropped(tmp_path / "dropped.json", Kept())
    messages = conversation(("call_1", "read", LONG))
    pages = [
        ToolCall(id="call_2", name=dropped.FETCH, arguments={"key": dropped.key_for("call_1")}),
        ToolCall(id="call_3", name=dropped.FETCH, arguments={"key": "another:store:key"}),
    ]
    messages += [
        Message(role=Role.ASSISTANT, content="", tool_calls=pages),
        Message(
            role=Role.TOOL, content="[fetch_tool_result handle=k]\nlines", tool_call_id="call_2"
        ),
        Message(
            role=Role.TOOL, content="[fetch_tool_result handle=o]\nlines", tool_call_id="call_3"
        ),
    ]

    request = await sent(holder, messages)

    assert request[4].content == (
        "[A page of the result of read (call_1.txt):]\n[fetch_tool_result handle=k]\nlines"
    )
    assert request[5].content == "[fetch_tool_result handle=o]\nlines", "not one kept here"
    assert request[2].content == LONG
    # It is the same line every time, and the conversation itself is as it was.
    assert [m.content for m in await sent(holder, messages)] == [m.content for m in request]
    assert messages[4].content == "[fetch_tool_result handle=k]\nlines"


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
