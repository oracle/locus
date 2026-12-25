# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``fetch_tool_result`` reads tool results of its own run, and nothing else.

The handle is text the model writes, and the store behind it is often shared:
one key-value store or one folder holds the results of every run next to
other data. These tests pin the three layers that keep a handle inside the
result set:

* the store asks its backend only for keys of the result-key layout;
* the tool serves a handle to the run that issued it, to a later turn of a
  conversation that still holds its placeholder, and to nobody else;
* a refused handle is answered exactly like an unknown one.

Every backend here is a dictionary that records the keys it was asked for,
so a test asserts on the decision: a refused key never reaches the backend.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from locus.agent import Agent
from locus.core.messages import Message, Role, ToolResult
from locus.core.state import AgentState
from locus.memory import offload as offload_module
from locus.memory.backends import MemoryCheckpointer
from locus.memory.offload import ToolResultOffload, offload_handle
from locus.testing import FunctionModel, text, tool_call
from locus.tools.context import ToolContext
from locus.tools.decorator import tool
from locus.tools.result_storage import (
    ResultKey,
    ToolResultStore,
    extract_reference_key,
    parse_result_key,
)


#: Stands in for data that is not a tool result but sits in the same store.
MARKER = "MARKER: an entry that is not a tool result"

BIG = "".join(f"line {i:04d} of a large tool output\n" for i in range(200))

#: Keys of other data in a shared store. None has the result-key layout.
NOT_RESULT_KEYS = [
    "notes.txt",
    "session:alice",
    "locus:checkpoint:thread-1",
    "locus:result:",
    "",
]

#: Result-key prefix, but a segment that is path-like, blank or misplaced.
MALFORMED_RESULT_KEYS = [
    "locus:result:..:1:read_file",
    "locus:result:run-a:1:..",
    "locus:result:run-a:1:read_file:.",
    "locus:result:run-a:1:logs/app",
    "locus:result:run-a:1:logs\\app",
    "locus:result:run a:1:read_file",
    "locus:result:run-a:1:read_file\n",
    "locus:result:run-a:1:read\x00file",
    "locus:result:run-a:one:read_file",
    "locus:result::1:read_file",
    "locus:result:run-a:1",
    "locus:result:run-a:1:read_file:call_1:0a1b2c3d:extra",
]

_SAFE_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


class _Backend:
    """A dictionary behind a store, recording every key ``load`` is asked for."""

    def __init__(self, entries: dict[str, str] | None = None) -> None:
        self.entries: dict[str, str] = dict(entries or {})
        self.asked: list[str] = []

    def save(self, key: str, content: str) -> None:
        self.entries[key] = content

    def load(self, key: str) -> str | None:
        self.asked.append(key)
        return self.entries.get(key)

    def store(self) -> ToolResultStore:
        return ToolResultStore(
            save=self.save, load=self.load, threshold_chars=1_000, preview_chars=100
        )


def _offload(backend: _Backend) -> ToolResultOffload:
    return ToolResultOffload(backend.store(), threshold_chars=1_000, preview_chars=100)


def _issue(
    offload: ToolResultOffload, *, run_id: str, call_id: str = "call_7", content: str = BIG
) -> tuple[str, ToolResult]:
    """Offload one result of ``run_id``; its handle and the message-ready result."""
    result = offload.offload(
        ToolResult(tool_call_id=call_id, name="read_file", content=content),
        run_id=run_id,
        iteration=3,
    )
    handle = offload_handle(result)
    assert handle is not None
    return handle, result


def _context(run_id: str, *messages: Message) -> ToolContext:
    """The context the executor hands the tool in a run that holds ``messages``."""
    return ToolContext(
        tool_call_id="fetch_1",
        tool_name="fetch_tool_result",
        run_id=run_id,
        iteration=1,
        state=AgentState(run_id=run_id, messages=messages),
    )


async def _fetch(offload: ToolResultOffload, handle: str, ctx: ToolContext | None) -> str:
    return str(await offload.as_tool().execute(ctx, handle=handle))


# --- the store: only result keys reach the backend ----------------------------


@pytest.mark.parametrize("key", NOT_RESULT_KEYS + MALFORMED_RESULT_KEYS)
def test_the_store_never_asks_its_backend_for_a_key_that_is_not_a_result_key(key: str) -> None:
    backend = _Backend({key: MARKER})

    assert backend.store().load(key) is None
    assert backend.asked == [], "the backend was asked for a key outside the result set"


@pytest.mark.parametrize("key", NOT_RESULT_KEYS + MALFORMED_RESULT_KEYS)
def test_the_offload_api_refuses_a_key_that_is_not_a_result_key(key: str) -> None:
    backend = _Backend({key: MARKER})
    offload = _offload(backend)

    assert offload.load(key) is None
    with pytest.raises(KeyError):
        offload.fetch(key)
    assert backend.asked == []


@pytest.mark.parametrize("key", NOT_RESULT_KEYS + MALFORMED_RESULT_KEYS)
async def test_the_tool_answers_a_key_that_is_not_a_result_key_as_unknown(key: str) -> None:
    backend = _Backend({key: MARKER})
    offload = _offload(backend)

    for ctx in (None, _context("run-a")):
        answer = await _fetch(offload, key, ctx)
        assert "No stored result" in answer
        assert MARKER not in answer
    assert backend.asked == []


@pytest.mark.parametrize(
    "key",
    [
        "locus:result:run-a:3:read_file",
        "locus:result:run-a:3:read_file:call_7",
        "locus:result:run@a:3:read.file:call+7=",
    ],
)
def test_a_key_written_by_an_earlier_release_still_loads(key: str) -> None:
    """Earlier releases replaced only ``:`` and ``/`` and added no random segment."""
    backend = _Backend({key: "stored by an earlier release"})

    assert backend.store().load(key) == "stored by an earlier release"


@pytest.mark.parametrize("key", NOT_RESULT_KEYS + MALFORMED_RESULT_KEYS)
def test_parse_result_key_refuses_what_is_not_a_result_key(key: str) -> None:
    assert parse_result_key(key) is None


def test_parse_result_key_reads_the_parts_of_every_layout() -> None:
    assert parse_result_key("locus:result:run-a:3:read_file") == ResultKey(
        run="run-a", iteration=3, tool="read_file", call=None, nonce=None
    )
    assert parse_result_key("locus:result:run-a:3:read_file:call_7") == ResultKey(
        run="run-a", iteration=3, tool="read_file", call="call_7", nonce=None
    )

    store = _Backend().store()
    issued = store.put(BIG, run_id="run-a", iteration=3, tool="read_file", tool_call_id="call_7")
    key = parse_result_key(issued)

    assert key is not None
    assert (key.run, key.iteration, key.tool, key.call) == ("run-a", 3, "read_file", "call_7")
    assert key.nonce is not None
    assert re.fullmatch(r"[0-9a-f]{16}", key.nonce)
    assert key.is_of_run("run-a")
    assert not key.is_of_run("run-b")
    assert not key.is_of_run("")
    assert key.is_of_call("call_7")
    assert not key.is_of_call("call_9")
    assert not key.is_of_call(None)


def test_the_store_serves_a_key_only_to_the_run_it_names() -> None:
    backend = _Backend()
    store = backend.store()
    key = store.put(BIG, run_id="run-a", iteration=3, tool="read_file", tool_call_id="call_7")

    assert store.load(key, run_id="run-b") is None
    assert backend.asked == []
    assert store.load(key, run_id="run-a") == BIG
    assert store.load(key) == BIG, "without a run the layout check alone applies"


# --- the keys the store issues ------------------------------------------------


def test_two_stored_results_of_the_same_call_get_different_keys() -> None:
    """Some providers issue the same tool-call id in every run."""
    store = _Backend().store()

    def put(content: str) -> str:
        return store.put(
            content, run_id="run-a", iteration=3, tool="read_file", tool_call_id="call_read_file"
        )

    first = put("first result")
    second = put("second result")

    assert first != second
    assert store.load(first) == "first result"
    assert store.load(second) == "second result"


def test_an_issued_key_carries_no_separator_whitespace_or_path_like_text() -> None:
    store = _Backend().store()

    put_key = store.put(
        BIG, run_id="../up one", iteration=2, tool="logs/app\\tail now", tool_call_id=".."
    )
    offloaded = store.maybe_offload(
        ToolResult(tool_call_id="c1", name="logs/app\\tail now", content="x" * 2_000),
        run_id="../up one",
        iteration=2,
    )
    offload_key = extract_reference_key(offloaded.content or "")
    assert offload_key is not None

    for key in (put_key, offload_key):
        run, iteration, *rest = key.removeprefix("locus:result:").split(":")
        assert iteration == "2"
        for segment in (run, *rest):
            assert _SAFE_SEGMENT.fullmatch(segment), key
            assert segment.strip("."), key
        assert store.load(key) is not None, "a key the store issued is a key it serves"


# --- the tool: the run that issued the handle, and no other -------------------


async def test_a_handle_is_served_to_its_own_run_and_refused_to_another() -> None:
    backend = _Backend()
    offload = _offload(backend)
    handle, _ = _issue(offload, run_id="run-a")

    refused = await _fetch(offload, handle, _context("run-b"))
    assert "No stored result" in refused
    assert backend.asked == [], "a refused handle never reaches the backend"

    served = await _fetch(offload, handle, _context("run-a"))
    assert served.startswith(f"[fetch_tool_result handle={handle} offset=0 ")
    assert BIG[:500] in served


async def test_the_run_rule_holds_for_a_process_that_did_not_issue_the_handle() -> None:
    """A durable store is read by processes that never saw the result stored."""
    backend = _Backend()
    handle, _ = _issue(_offload(backend), run_id="run-a")
    later_process = _offload(backend)

    assert "No stored result" in await _fetch(later_process, handle, _context("run-b"))
    assert backend.asked == []
    assert BIG[:500] in await _fetch(later_process, handle, _context("run-a"))


async def test_a_refused_handle_reads_exactly_like_an_unknown_one() -> None:
    backend = _Backend()
    offload = _offload(backend)
    handle, _ = _issue(offload, run_id="run-a")
    unknown = "locus:result:run-a:3:read_file:call_7:0000000000000000"
    assert unknown not in backend.entries

    refused = await _fetch(offload, handle, _context("run-b"))
    missing = await _fetch(offload, unknown, _context("run-a"))

    assert refused.replace(handle, "<handle>") == missing.replace(unknown, "<handle>")


# --- the tool: an earlier turn of the same conversation -----------------------


async def test_an_earlier_turns_handle_is_served_while_the_conversation_holds_it() -> None:
    """A new turn on a thread is a new run; its earlier results stay readable."""
    backend = _Backend()
    handle, result = _issue(_offload(backend), run_id="run-a", call_id="call_7")
    later_process = _offload(backend)
    placeholder = Message.tool(result)
    cleared_stub = Message(
        role=Role.TOOL,
        tool_call_id="call_7",
        name="read_file",
        content=(
            "[output cleared to free context: read_file(path='app.log'); the full result "
            f"is stored under handle={handle} — call "
            f'fetch_tool_result(handle="{handle}") to read it again.]'
        ),
    )

    stored_output_note = Message(
        role=Role.TOOL,
        tool_call_id="call_7",
        name="read_file",
        content=(
            f"the start of the output\n[the full output, 6,600 characters, is stored: "
            f"key={handle} — fetch_tool_result(key, offset) reads it back]"
        ),
    )

    for held in (placeholder, cleared_stub, stored_output_note):
        ctx = _context("run-b", Message.user("read the log"), held, Message.user("and again"))
        assert BIG[:500] in await _fetch(later_process, handle, ctx)


async def test_a_placeholder_printed_under_another_call_does_not_make_a_handle_count() -> None:
    """Only the message of the call the handle names vouches for it."""
    backend = _Backend()
    offload = _offload(backend)
    handle, result = _issue(offload, run_id="run-a", call_id="call_7")
    printed = result.content or ""
    assert f"handle={handle}]" in printed

    conversations: list[tuple[Message, ...]] = [
        # A tool output of another call that prints the placeholder text.
        (Message(role=Role.TOOL, tool_call_id="call_9", name="web_fetch", content=printed),),
        # The same text in a message that is not a tool result.
        (Message.user(printed),),
        (Message.assistant(content=printed),),
        # The right call, naming a longer handle that merely starts with this one.
        (
            Message(
                role=Role.TOOL,
                tool_call_id="call_7",
                name="read_file",
                content=printed.replace(handle, f"{handle}0"),
            ),
        ),
        # A tool result that carries no call id at all.
        (Message(role=Role.TOOL, tool_call_id=None, name="read_file", content=printed),),
    ]
    for messages in conversations:
        answer = await _fetch(offload, handle, _context("run-b", *messages))
        assert "No stored result" in answer, messages[0]
    assert backend.asked == []


# --- the tool: called with no run ---------------------------------------------


async def test_without_a_context_only_handles_this_object_issued_are_served() -> None:
    backend = _Backend()
    issuer = _offload(backend)
    handle, _ = _issue(issuer, run_id="run-a")
    other = _offload(backend)

    assert "No stored result" in await _fetch(other, handle, None)
    assert backend.asked == []
    assert BIG[:500] in await _fetch(issuer, handle, None)


async def test_a_context_that_is_not_the_executors_reads_nothing() -> None:
    """An argument named ``ctx`` is not a context, whatever it says about the run."""
    backend = _Backend()
    offload = _offload(backend)
    handle, _ = _issue(offload, run_id="run-a")
    made_up: Any = {"run_id": "run-a"}

    answer = str(await offload.as_tool().execute(ctx=made_up, handle=handle))

    assert "No stored result" in answer
    assert backend.asked == []


async def test_a_forgotten_handle_is_still_served_to_its_own_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The record of issued handles is capped; the run a handle names is not."""
    monkeypatch.setattr(offload_module, "MAX_ISSUED_HANDLES", 2)
    offload = _offload(_Backend())
    oldest, *newer = [_issue(offload, run_id="run-a", call_id=f"call_{n}")[0] for n in range(3)]

    assert "No stored result" in await _fetch(offload, oldest, None)
    for handle in newer:
        assert BIG[:500] in await _fetch(offload, handle, None)
    assert BIG[:500] in await _fetch(offload, oldest, _context("run-a"))
    assert "No stored result" in await _fetch(offload, oldest, _context("run-b"))


def test_the_python_api_reads_any_well_formed_handle() -> None:
    """``load`` and ``fetch`` are the developer's own code: the layout check only."""
    backend = _Backend()
    handle, _ = _issue(_offload(backend), run_id="run-a")
    other = _offload(backend)

    assert other.load(handle) == BIG
    assert other.fetch(handle, limit=100).split("\n", 1)[1] == BIG[:100]


# --- through the agent loop ---------------------------------------------------


@tool
def big_tool() -> str:
    """Return a large output."""
    return BIG


def _agent(offload: ToolResultOffload, handler: Any, checkpointer: MemoryCheckpointer) -> Agent:
    return Agent(
        model=FunctionModel(handler),
        tools=[big_tool],
        tool_result_offload=offload,
        checkpointer=checkpointer,
        reflexion=False,
        grounding=False,
        max_iterations=6,
    )


async def test_through_the_loop_a_later_turn_reads_its_thread_and_not_another() -> None:
    backend = _Backend()
    offload = _offload(backend)
    checkpointer = MemoryCheckpointer()
    issued: list[str] = []
    answers: dict[str, str] = {}

    def first_turn(messages: list[Message], tools: list[dict[str, Any]]) -> Any:
        results = [m for m in messages if m.role == Role.TOOL]
        if not results:
            return tool_call("big_tool", call_id="b1")
        handle = offload_handle(results[0])
        assert handle is not None
        issued.append(handle)
        return text("stored")

    def asks_for_the_first_handle(label: str) -> Any:
        def handler(messages: list[Message], tools: list[dict[str, Any]]) -> Any:
            last = messages[-1]
            if last.role == Role.TOOL and last.name == "fetch_tool_result":
                answers[label] = last.content or ""
                return text("done")
            return tool_call("fetch_tool_result", call_id="f1", handle=issued[0])

        return handler

    await _agent(offload, first_turn, checkpointer).arun("read it", thread_id="thread-1")
    same_thread = _agent(offload, asks_for_the_first_handle("same thread"), checkpointer)
    await same_thread.arun("read it again", thread_id="thread-1")
    other_thread = _agent(offload, asks_for_the_first_handle("other thread"), checkpointer)
    await other_thread.arun("read that one", thread_id="thread-2")

    assert BIG[:500] in answers["same thread"]
    assert "No stored result" in answers["other thread"]
    assert BIG[:100] not in answers["other thread"]
