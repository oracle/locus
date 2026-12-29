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
from locus_code.engine import dropped, fitting, models
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

FILES = 12
KEY = re.compile(r'fetch_tool_result\(key="([^"]+)"\)')
READ = "[This result was cleared when the conversation was compacted to make room: "
UNREAD = "[This result was cleared before you could read it: "
HELD = "[Held back, not read yet: "
GONE = "[Before you answer: the conversation was just compacted to make room, and "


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


async def test_a_step_that_asks_for_more_than_fits_is_given_what_fits_and_the_rest_is_held(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(monkeypatch, all_at_once)
    host = RecordingHost()
    session = await run(project, host)

    last = model.requests[-1]
    whole = [result for result in last if " line 239: " in result]
    held = model.notes(HELD)
    assert whole and held and len(whole) + len(held) == FILES
    # In the order they were asked for: the first files whole, the later ones held.
    assert [" line 0: " in result for result in last] == [True] * len(whole) + [False] * len(held)
    assert "file 1 line 0: " in whole[0]
    # Nothing was cleared before the model could read it, and no room had to be made.
    assert not model.notes(UNREAD) and not compacted(host)
    for note in held:
        assert "This step had already brought back as much as fits" in note
        key = KEY.search(note)
        assert key is not None
        kept = session.store.kept_result(key.group(1))
        assert kept is not None and " line 239: " in kept, "kept whole, to be read later"
    await session.close()


async def test_what_was_held_is_read_in_later_steps_a_few_at_a_time(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def steps(call: int, results: list[str]) -> Any:
        if call == 1:
            return all_at_once(call, results)
        waiting = [KEY.search(note) for note in results if note.startswith(HELD)]
        keys = [found.group(1) for found in waiting if found is not None]
        if call == 2 and keys:
            # A model that asks for everything at once again.
            calls = [
                ToolCall(id=f"fetch_{n}", name="fetch_tool_result", arguments={"key": key})
                for n, key in enumerate(keys)
            ]
            return ModelResponse(
                message=Message.assistant(content=None, tool_calls=calls),
                usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                stop_reason="tool_calls",
            )
        return text("Done.")

    model = Scripted(monkeypatch, steps)
    session = await run(project)

    fetched = [r for r in model.requests[-1] if "\n[fetch_tool_result" in r[:120]]
    assert fetched, "the pages it asked for came back, as many as fit"
    # Each says which file it is a page of: the page itself names only a key.
    page = re.compile(r"\[A page of the result of read \(big\d+\.txt\):\]\n\[fetch_tool_result")
    assert all(page.match(r) for r in fetched)
    assert len({r[: r.index("\n")] for r in fetched}) == len(fetched), "each its own file"
    assert not model.notes(UNREAD), "and again none was cleared unread"
    # A page that did not fit is not kept a second time: it is asked for again.
    again = [r for r in model.requests[-1] if "Ask for it again in a later step" in r]
    assert all("fetch_tool_result(key=" not in note for note in again)
    await session.close()


async def test_a_window_with_room_holds_nothing_back(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(models, "working_window", lambda details: 1_000_000)
    model = Scripted(monkeypatch, all_at_once)
    host = RecordingHost()
    session = await run(project, host)

    assert len([r for r in model.requests[-1] if " line 239: " in r]) == FILES
    assert not model.notes(HELD) and not compacted(host) and session._dropped.count == 0
    await session.close()


async def test_results_cleared_before_the_model_read_them_say_so_and_are_kept(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The step is not held to what fits, as when the figures cannot be had: room is
    # then made by clearing, and what was cleared unread still has a way back.
    async def through(self: Any, event: Any) -> None:
        return None

    monkeypatch.setattr(fitting.Fitting, "on_after_tool_call", through)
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


def told(request: list[str]) -> list[tuple[int, str]]:
    """Where a request says which results of the turn went, and what it says."""
    return [(n, r[r.index(GONE) :]) for n, r in enumerate(request) if GONE in r]


async def test_the_model_is_told_after_the_newest_result_which_results_of_the_turn_went(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Scripted(monkeypatch, one_at_a_time)
    host = RecordingHost()
    session = await run(project, host)

    assert compacted(host)
    first = next(n for n, request in enumerate(model.requests) if told(request))
    request = model.requests[first]
    cleared = [r for r in request if r.startswith(READ)]
    assert cleared, "the compaction cleared results of the turn that was reading them"
    (where, said) = told(request)[0]
    assert where == len(request) - 1, "it follows the newest result, where the model is looking"
    assert request[where].startswith("     1\tfile "), "and that result is still whole before it"
    count = (
        "1 result of this turn is"
        if len(cleared) == 1
        else f"{len(cleared)} results of this turn are"
    )
    key = dropped.key_for("read_1")
    assert said.startswith(
        f"{GONE}{count} no longer in it. Each is read back with the call beside it:\n"
        f'- read (big1.txt): fetch_tool_result(key="{key}")\n'
    )
    assert "The note in the place of each has its lines nearest to the request" in said
    assert "Read back one at a time, and write down what you need from each" in said
    # It stays where it was said, word for word: nothing the model was sent changes later.
    for later in model.requests[first + 1 :]:
        assert (where, said) in told(later)
        assert later[: len(request)] == request
    # A result is named once, the step after it went.
    named = [
        name
        for request in model.requests[-1:]
        for _, said in told(request)
        for name in re.findall(r"read \((big\d+\.txt)\)", said)
    ]
    assert len(named) == len(set(named))
    assert set(named) == {f"big{n}.txt" for n in range(1, len(model.notes(READ)) + 1)}
    await session.close()


async def test_results_of_a_finished_turn_go_first_and_no_one_is_told(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = FILES // 3

    def steps(call: int, results: list[str]) -> Any:
        # The first turn reads a third of the files and answers; the second reads the rest,
        # which is more than a compaction keeps for being new.
        if call <= first:
            return tool_call("read", call_id=f"read_{call}", path=f"big{call}.txt")
        if call == first + 1:
            return text("The first files are read.")
        if call <= FILES + 1:
            return tool_call("read", call_id=f"read_{call - 1}", path=f"big{call - 1}.txt")
        return text("Done.")

    model = Scripted(monkeypatch, steps)
    host = RecordingHost()
    session = await run(project, host)
    assert not compacted(host), "the first turn fits"
    await session.prompt(say("now the others"))

    assert compacted(host), "the second turn filled the window"
    # The request after the first compaction: room was made from the first turn alone.
    after = next(request for request in model.requests if any(r.startswith(READ) for r in request))
    cleared = [r for r in after if r.startswith(READ)]
    assert len(cleared) == first, "the results of the first turn were cleared"
    assert all(f"(big{n}.txt)" in r for n, r in enumerate(cleared, start=1))
    whole = [r for r in after[first:] if r.startswith("     1\tfile ")]
    assert len(whole) == len(after) - first > 3, "and more of the second than a clearing keeps"
    assert not told(after), "nothing of the turn in progress went, so there is nothing to say"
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


# ------------------------------------------------------------ what fits --


def test_the_note_for_a_held_result_says_how_to_read_it() -> None:
    kept = fitting.held_note("read", "big7.txt", 15_489, dropped.key_for("read_7"))
    again = fitting.held_note("fetch_tool_result", "", 16_000, None)

    assert kept.startswith(HELD + "15,489 characters from read (big7.txt).")
    assert f'fetch_tool_result(key="{dropped.key_for("read_7")}")' in kept
    assert "write down what you need from each" in kept
    # A page that was read back is not kept a second time.
    assert "Ask for it again in a later step" in again and "key=" not in again


def test_the_note_for_a_held_result_ends_with_its_lines_nearest_to_the_request() -> None:
    near = dropped.near("one\nthe ERROR line\nthree", frozenset({"error"}))
    kept = fitting.held_note("read", "big7.txt", 15_489, dropped.key_for("read_7"), near)
    again = fitting.held_note("fetch_tool_result", "", 16_000, None, near)

    for note in (kept, again):
        assert note.endswith(
            " Of its lines, the nearest to the request:\nthe ERROR line\n"
            "These are some of its lines, not the result: read it back for what they do not show.]"
        )
    assert dropped.near("one\ntwo\nthree", frozenset({"error"})) == ""


async def test_a_held_result_carries_the_line_the_request_names(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One line of the last file says what the request asks about.
    last = project / f"big{FILES}.txt"
    last.write_text(
        last.read_text(encoding="utf-8").replace(" line 120: ", " line 120 ERROR code=E-4411: "),
        encoding="utf-8",
    )
    model = Scripted(monkeypatch, all_at_once)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    await session.prompt(say("read every big file and list the code of the ERROR line"))

    held = model.notes(HELD)
    assert held and f"(big{FILES}.txt)" in held[-1]
    assert "Of its lines, the nearest to the request:\n" in held[-1]
    assert f"file {FILES} line 120 ERROR code=E-4411: " in held[-1]
    # The files that hold no such line are held with the note alone.
    assert all("nearest to the request" not in note for note in held[:-1])
    await session.close()


async def test_each_run_has_room_of_its_own(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    model = Scripted(monkeypatch, lambda call, results: text("Done."))
    session = await run(project)
    hook = fitting.of(session)
    assert fitting.of(session) is hook, "one for the session, whatever agents it builds"
    answer = SimpleNamespace(message=Message.assistant(content="ok"), usage={})
    big = "x" * 400_000

    async def step(thread: str, call: str) -> str:
        run_ = SimpleNamespace(thread_id=thread)
        await hook.on_before_model_call(SimpleNamespace(messages=[], tools=None, run=run_))
        await hook.on_after_model_call(SimpleNamespace(response=answer, messages=[], run=run_))
        said = []
        for n in range(2):
            event = SimpleNamespace(
                tool_name="read",
                tool_call_id=f"{call}_{n}",
                arguments={"path": "big.txt"},
                result=big,
                run=run_,
            )
            await hook.on_after_tool_call(event)
            said.append(event.result)
        return "".join("whole " if result is big else "held " for result in said)

    # The first result of a step goes through whatever its size; the second does not
    # fit. A subagent's step is counted apart from the agent's own.
    assert await step(session.id, "main") == "whole held "
    assert await step(f"{session.id}:explore-1", "sub") == "whole held "
    assert session.store.kept_result(dropped.key_for("sub_1")) == big
    assert model.requests, "the session ran"
    await session.close()


async def test_a_note_for_a_held_result_is_not_taken_for_the_result(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A later compaction clears old results, notes included. The note for a held
    # result must come back as it was: its key must go on naming the result.
    model = Scripted(monkeypatch, all_at_once)
    session = await run(project)
    held = model.notes(HELD)
    key = KEY.search(held[0])
    assert key is not None
    before = session.store.kept_result(key.group(1))

    model.steps = one_at_a_time_from(len(model.requests))
    await session.prompt(say("now read them one at a time"))

    assert session.store.kept_result(key.group(1)) == before, "the result, not its note"
    assert held[0] in model.requests[-1], "and the note stands as it was"
    await session.close()


def one_at_a_time_from(done: int) -> Any:
    """Read the files one per step, as a second turn: enough to make room more than once."""

    def steps(call: int, results: list[str]) -> Any:
        n = call - done
        if n <= FILES:
            return tool_call("read", call_id=f"again_{n}", path=f"big{n}.txt")
        return text("Done.")

    return steps


async def test_a_short_result_is_never_held_back_and_old_runs_are_forgotten(
    project: Path, small_window: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    Scripted(monkeypatch, lambda call, results: text("Done."))
    session = await run(project)
    hook = fitting.of(session)
    answer = SimpleNamespace(message=Message.assistant(content="ok"), usage={})

    async def begin(thread: str) -> Any:
        run_ = SimpleNamespace(thread_id=thread)
        await hook.on_before_model_call(SimpleNamespace(messages=[], tools=None, run=run_))
        await hook.on_after_model_call(SimpleNamespace(response=answer, messages=[], run=run_))
        return run_

    async def result(run_: Any, call: str, content: str) -> str:
        event = SimpleNamespace(
            tool_name="bash", tool_call_id=call, arguments={}, result=content, run=run_
        )
        await hook.on_after_tool_call(event)
        return "whole" if event.result is content else "held"

    main = await begin(session.id)
    assert await result(main, "c1", "x" * 400_000) == "whole"  # fills the step
    assert await result(main, "c2", "x" * 50_000) == "held"
    # A few words would be replaced by a longer note: they go through.
    assert await result(main, "c3", "exit 0") == "whole"
    assert await result(main, "c4", "x" * (dropped.MIN_CHARS - 1)) == "whole"
    assert session.store.kept_result(dropped.key_for("c3")) is None

    # Many subagents later the record is no longer than its limit, and the run that
    # is in the middle of a step is still held to what fits.
    for n in range(fitting.MAX_RUNS + 20):
        await begin(f"{session.id}:sub-{n}")
        if n % 50 == 0:
            assert await result(main, f"again_{n}", "x" * 50_000) == "held"
    assert len(hook._steps) == fitting.MAX_RUNS and session.id in hook._steps
    await session.close()
