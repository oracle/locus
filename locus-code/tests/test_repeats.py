# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An answer a model gives twice in one reply is shown once."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from locus.core.events import ModelChunkEvent

from conftest import RecordingHost, say
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session, repeats

# What a model on Oracle Cloud wrote in one reply, three times over: the
# answer, a thought, the answer again.
WRITTEN_TWICE = [
    (
        "It defines a LEVELS dictionary of item quantities and provides an `in_stock(item)` "
        "function that returns whether the item has at least one unit available.",
        'User asked: "And what does shop/stock.py hold today? One sentence." Already answered. '
        "Probably done.",
        "It contains a `LEVELS` dict of item quantities and an `in_stock(item)` function that "
        "checks if an item\u2019s quantity is greater than zero.",
    ),
    (
        "shop/stock.py currently defines a LEVELS dictionary of item quantities and provides an "
        "`in_stock(item)` function that returns whether the item has a positive stock level.",
        'The user asked: "And what does shop/stock.py hold today? One sentence."\n\nWe responded '
        "with a one-sentence description. That seems fine. No further action needed.",
        "It defines a `LEVELS` dictionary of item quantities and an `in_stock(item)` function "
        "that checks if an item\u2019s stock is greater than zero.",
    ),
    (
        "It defines a LEVELS dictionary of item quantities and provides an `in_stock(item)` "
        "function that returns whether the item has at least one unit available.",
        'We need to answer: "And what does shop/stock.py hold today? One sentence."\n\nWe have '
        "file content. Provide one sentence summarizing. Already done. Should be fine",
        "`shop/stock.py` defines a `LEVELS` dictionary of item quantities and an "
        "`in_stock(item)` function that returns `True` if the specified item has a positive "
        "stock level, otherwise `False`.",
    ),
]
ANSWER, LOOKING_BACK, AGAIN = WRITTEN_TWICE[0]
MORE = (
    "One more thing: `LEVELS` has no entry for plums, so `in_stock('plum')` raises KeyError; "
    "the caller in shop/shipping.py does not catch it."
)


@pytest.mark.parametrize(("first", "thought", "second"), WRITTEN_TWICE)
def test_the_real_second_copies_are_seen_as_such(first: str, thought: str, second: str) -> None:
    assert repeats.announced(thought)
    assert repeats.restates(second, first)


@pytest.mark.parametrize(
    "thought",
    [
        "We need to read shop/stock.py.",
        "Now summarize the changes for the user.",
        "The user wants one sentence. Let me write it.",
        "I should also mention that tests were not run.",
        "",
    ],
)
def test_a_thought_that_plans_what_comes_next_announces_no_second_copy(thought: str) -> None:
    assert not repeats.announced(thought)


def test_text_that_says_something_else_is_no_second_copy() -> None:
    assert not repeats.restates(MORE, ANSWER)
    assert not repeats.restates("Next, run the tests with pytest -q.", "Done: the file is written.")
    assert not repeats.restates("", ANSWER) and not repeats.restates(AGAIN, "")
    # A second copy is about as long as the first: much more is something new.
    assert not repeats.restates(f"{AGAIN} {MORE} {MORE}", ANSWER)
    assert not repeats.may_repeat(f"{AGAIN} {MORE} {MORE}", ANSWER)
    assert repeats.may_repeat(AGAIN[:20], ANSWER)


def replying(*parts: tuple[str, str]) -> Any:
    """A model whose one reply is ``parts`` in order: ``("content", …)`` or ``("reasoning", …)``."""

    async def stream(
        self: DemoModel, messages: list[Any], tools: Any = None, **kwargs: Any
    ) -> AsyncIterator[ModelChunkEvent]:
        for kind, text in parts:
            for piece in re.findall(r"\S+\s*|\s+", text):
                yield ModelChunkEvent(**{kind: piece})
        yield ModelChunkEvent(
            done=True, usage={"prompt_tokens": 40, "completion_tokens": 30}, stop_reason="end_turn"
        )

    return stream


def said(session: Session) -> list[dict[str, Any]]:
    lines = session.store.transcript_path.read_text(encoding="utf-8").splitlines()
    return [entry for entry in map(json.loads, lines) if entry["kind"] == "assistant"]


async def test_an_answer_written_twice_in_one_reply_is_shown_once(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        DemoModel,
        "stream",
        replying(("content", ANSWER), ("reasoning", LOOKING_BACK), ("content", AGAIN)),
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        result = await session.prompt(say("what does shop/stock.py hold today?"))
    finally:
        await session.close()

    assert result.error is None
    assert list(host.texts.values()) == [ANSWER]
    assert result.text == ANSWER
    assert "".join(host.thoughts) == LOOKING_BACK
    # The record of the session keeps what was left out, beside the answer.
    assert [(entry["text"], entry.get("left_out")) for entry in said(session)] == [(ANSWER, AGAIN)]


async def test_text_after_such_a_thought_that_says_something_new_is_shown(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        DemoModel,
        "stream",
        replying(("content", ANSWER), ("reasoning", LOOKING_BACK), ("content", MORE)),
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        result = await session.prompt(say("what does shop/stock.py hold today?"))
    finally:
        await session.close()

    assert list(host.texts.values()) == [ANSWER + MORE]
    assert result.text == ANSWER + MORE
    assert [entry.get("left_out") for entry in said(session)] == [None]


async def test_text_after_any_other_thought_is_shown_as_it_arrives(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a thought that looks back at the answer holds the next text back."""
    seen: list[str] = []

    class Watching(RecordingHost):
        async def agent_text(self, text: str, message_id: str) -> None:
            seen.append(text)
            await super().agent_text(text, message_id)

    monkeypatch.setattr(
        DemoModel,
        "stream",
        replying(
            ("content", ANSWER), ("reasoning", "Now add what the caller does."), ("content", AGAIN)
        ),
    )
    host = Watching()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("what does shop/stock.py hold today?"))
    finally:
        await session.close()

    assert list(host.texts.values()) == [ANSWER + AGAIN]
    # Piece by piece, as the model wrote it: nothing waited for the end of the reply.
    assert len(seen) == len(re.findall(r"\S+\s*|\s+", ANSWER)) + len(
        re.findall(r"\S+\s*|\s+", AGAIN)
    )


async def test_held_text_that_grows_past_a_second_copy_is_shown_before_the_reply_ends(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = f"{AGAIN} {MORE} {MORE}"
    shown_at: list[int] = []

    class Watching(RecordingHost):
        async def agent_text(self, text: str, message_id: str) -> None:
            await super().agent_text(text, message_id)
            shown_at.append(len(self.texts[message_id]))

    monkeypatch.setattr(
        DemoModel,
        "stream",
        replying(("content", ANSWER), ("reasoning", LOOKING_BACK), ("content", long)),
    )
    host = Watching()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("what does shop/stock.py hold today?"))
    finally:
        await session.close()

    assert list(host.texts.values()) == [ANSWER + long]
    # The held text came in one piece once it was too long for a second copy,
    # and the rest piece by piece after it.
    after = [size for size in shown_at if size > len(ANSWER)]
    assert len(after) > 1
    assert after[0] - len(ANSWER) > len(ANSWER) * repeats.LONGER
