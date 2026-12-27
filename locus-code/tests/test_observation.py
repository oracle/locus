# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The observation pack: large old tool outputs go as placeholders the agent reads back."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.memory.compaction import ContextCompactor
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session, observing
from locus_code.engine.settings import load_settings
from locus_code.engine.store import SessionStore

ID = re.compile(r"obs_[0-9a-f]{24}")
FILES = 8


def big_files(project: Path) -> None:
    """Files large enough to be archived: about 38 KB as ``read`` returns each."""
    for number in range(1, FILES + 1):
        lines = (f"file {number} line {n}: {'x' * 40}\n" for n in range(600))
        (project / f"big{number}.txt").write_text("".join(lines), encoding="utf-8")


def turned(home: Path, on: Any) -> None:
    (home / "settings.json").write_text(json.dumps({"observationPack": on}), encoding="utf-8")


class Reader:
    """The demo model on a script: reads one large file per call, then answers.

    Keeps the tool results as each call was sent them.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, recalls: bool = False) -> None:
        self.sent: list[list[str]] = []
        #: Every tool result in each request, the ones of earlier turns included.
        self.requests: list[list[str]] = []
        self.recalls = recalls
        answer = DemoModel.complete

        async def complete(model: Any, messages: Any, tools: Any = None, **more: Any) -> Any:
            if tools:
                held = [str(m.content) for m in messages if m.role.value == "tool"]
                self.requests.append(held)
            return await answer(model, messages, tools, **more)

        monkeypatch.setattr(DemoModel, "_script", self._script())
        monkeypatch.setattr(DemoModel, "complete", complete)

    def _script(self) -> Callable[..., Any]:
        def script(model: Any, request: Any, prompt: str, results: list[str], offered: Any) -> Any:
            self.sent.append(list(results))
            call = len(self.sent)
            if call <= FILES:
                return tool_call("read", call_id=f"call_{call}", path=f"big{call}.txt")
            found = ID.search(results[0]) if results else None
            if self.recalls and call == FILES + 1 and found is not None:
                return tool_call("obs_recall", call_id="call_recall", id=found.group(0), line=300)
            return text("Done.")

        return script


async def read_them_all(project: Path, host: RecordingHost | None = None) -> Session:
    session = await Session.create(
        cwd=project, host=host or RecordingHost(), model="demo:coder", mode="auto"
    )
    await session.prompt(say("read every big file"))
    return session


async def test_it_is_off_unless_the_settings_turn_it_on(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    reader = Reader(monkeypatch)
    session = await read_them_all(project)

    assert "obs_recall" not in session.status()["tools"]
    assert session.status()["observationPack"] == ""
    assert not ID.search("".join(reader.sent[-1])), "every output is sent as it was"
    assert not observing.archive_of(session.store.dir, session.id).exists()
    await session.close()


async def test_old_large_outputs_go_as_placeholders_and_are_read_back_whole(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    reader = Reader(monkeypatch, recalls=True)
    host = RecordingHost()
    session = await read_them_all(project, host)

    assert "obs_recall" in session.status()["tools"]
    last = reader.sent[-1]
    first = last[0]
    assert first.startswith("[large tool output archived to save context")
    assert "file 1 line 0:" in first and "file 1 line 599:" in first, "its first and last lines"
    assert len(first) < 3_000, "and not the 38 KB between them"
    assert "file 8 line 300:" in last[FILES - 1], "the newest output is still sent whole"

    # The agent read one back by the id its placeholder names: the exact text, from line 300.
    recalled = last[-1]
    assert recalled.startswith("[obs_recall id=obs_") and "file 1 line 299: " in recalled
    assert host.requests == [], "reading back what a tool already returned asks nobody"
    assert ("obs_recall", "completed", False) in [
        (view.tool, view.status, view.is_error) for view in host.tools.values()
    ]
    assert re.fullmatch(
        r"on · \d+ outputs archived, [\d,]+ KB not sent again, 1 read back",
        session.status()["observationPack"],
    )
    await session.close()


async def test_a_long_session_sends_less_with_it_than_without(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    Reader(monkeypatch)
    without = await read_them_all(project)
    turned(home, True)
    Reader(monkeypatch)
    with_it = await read_them_all(project)

    sent_without, sent_with = without.tokens.input, with_it.tokens.input
    assert sent_with < sent_without * 0.9, (sent_with, sent_without)
    await without.close()
    await with_it.close()


async def test_the_archive_is_kept_with_the_session_and_read_again_when_it_is_resumed(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    reader = Reader(monkeypatch)
    first = await read_them_all(project)
    found = ID.search(reader.sent[-1][0])
    assert found is not None
    archive = observing.archive_of(first.store.dir, first.id)
    assert archive.is_dir() and archive.is_relative_to(first.store.dir)
    await first.close()

    again = await Session.open(store=SessionStore(project, first.id), host=RecordingHost())
    recalled = await again._recall_tool().execute(id=found.group(0))

    assert "file 1 line 0: " in str(recalled)
    # A copy takes its placeholders with it, so it takes the archive they lead to.
    copy = await again.fork("another line of work")
    theirs = observing.archive_of(SessionStore(project, copy.session_id).dir, copy.session_id)
    assert sorted(p.name for p in theirs.rglob("*")) == sorted(p.name for p in archive.rglob("*"))
    await again.close()


async def test_compact_archives_what_it_clears(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    Reader(monkeypatch)
    session = await read_them_all(project)
    given: list[Any] = []
    real = ContextCompactor.compact

    async def compact(self: Any, *args: Any, **kwargs: Any) -> Any:
        given.append(kwargs.get("archive"))
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(ContextCompactor, "compact", compact)

    await session.prompt(say("/compact"))

    assert given and given[0] is not None, "what is cleared stays readable with obs_recall"
    await session.close()


async def test_a_subagent_reads_its_own_archive_and_not_the_sessions(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turned(home, True)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    # The SDK gives a subagent the tool that reads the subagent's archive.
    assert "obs_recall" not in [tool.name for tool in session._subagent_pool]
    assert "read" in [tool.name for tool in session._subagent_pool]
    await session.close()


async def test_the_options_are_held_to_what_makes_sense(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turned(home, {"enabled": True, "thresholdBytes": 5, "fullSends": "soon"})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    config = session.agent.config.observation_pack
    assert config.enabled and config.threshold_bytes == 2048, "not less than 2 KB"
    assert config.full_sends == 2, "what is not a number leaves the usual one"
    assert Path(str(config.directory)) == session.store.dir
    assert "observationPack.fullSends is not a number, so the usual one is used" in session.problems
    await session.close()

    # An object of options alone does not turn it on.
    turned(home, {"thresholdBytes": 4096})
    assert load_settings(project).observation_pack.get("enabled") is None
    off = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert off.status()["observationPack"] == "" and "obs_recall" not in off.status()["tools"]
    await off.close()


async def test_a_result_that_is_dropped_beside_the_pack_is_not_lost(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus_code.engine import dropped

    big_files(project)
    turned(home, True)
    Reader(monkeypatch)
    session = await read_them_all(project)
    seen = session._dropped._seen
    swapped = [item for item in seen.values() if ID.search(item.content[:400])]
    whole = [item for item in seen.values() if not ID.search(item.content[:400])]
    assert swapped and whole, "the drop tool sees both kinds"

    # One that is still sent whole is dropped as before: its text is kept under the key.
    said = session._dropped.drop(whole[0].call_id, "done with it")
    assert said.startswith("Dropped ")
    kept = session.store.kept_result(dropped.key_for(whole[0].call_id))
    assert kept is not None and "line 300:" in kept

    # One that already goes as a placeholder: whether the note is worth it or not,
    # the id that reads the exact text back is still within reach.
    said = session._dropped.drop(swapped[0].call_id)
    found = ID.search(swapped[0].content)
    assert found is not None
    if said.startswith("Dropped "):
        kept = session.store.kept_result(dropped.key_for(swapped[0].call_id))
        assert kept is not None and found.group(0) in kept
    else:
        assert "too short to be worth a note" in said
    recalled = await session._recall_tool().execute(id=found.group(0), line=300)
    assert "line 299: " in str(recalled)
    await session.close()


async def test_the_placeholders_hold_when_the_agent_is_built_again(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    reader = Reader(monkeypatch)
    session = await read_them_all(project)
    before = [bool(ID.search(result[:400])) for result in reader.requests[-1]]
    assert any(before)

    # Another model: the agent, and its pack, are made anew.
    await session.set_model("demo:backup")
    await session.prompt(say("go on"))

    after = [bool(ID.search(result[:400])) for result in reader.requests[-1]]
    assert len(after) >= len(before)
    for was, still in zip(before, after, strict=False):
        assert still or not was, "what went as a placeholder does not go whole again"
    assert "obs_recall" in session.status()["tools"]
    await session.close()


async def test_going_back_leaves_the_archive_readable(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big_files(project)
    turned(home, True)
    reader = Reader(monkeypatch)
    session = await read_them_all(project)
    found = ID.search(reader.sent[-1][0])
    assert found is not None
    await session.prompt(say("one more turn"))

    await session.prompt(say("/rewind last"))

    # The turn is undone; what was archived before it is still read back.
    recalled = await session._recall_tool().execute(id=found.group(0))
    assert "file 1 line 0: " in str(recalled)
    await session.close()
