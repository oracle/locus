# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Going back to before a turn: the conversation and the files."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from conftest import RecordingHost, say
from locus_code.engine import rewind
from locus_code.engine.session import Session


def write(path: str, content: str) -> list[dict[str, str]]:
    call = {"tool": "write", "args": {"path": path, "content": content}}
    return say("json " + json.dumps(call))


async def auto(project: Path, host: RecordingHost) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")


async def test_rewind_puts_back_the_conversation_and_the_files(
    project: Path, host: RecordingHost
) -> None:
    session = await auto(project, host)
    await session.prompt(write("a.txt", "one\n"))
    after_first = len((await session.checkpointer.load(session.id)).messages)
    await session.prompt(write("a.txt", "two\n"))
    await session.prompt(write("b.txt", "new\n"))
    assert (project / "a.txt").read_text() == "two\n" and (project / "b.txt").exists()

    await session.prompt(say("/rewind"))
    _severity, title, listed = host.notices[-1]
    assert title == "Turns you can go back to"
    assert listed.startswith('3: "json {') and "(1 file change)" in listed and '; 1: "' in listed

    await session.prompt(say("/rewind 2"))

    assert host.notices[-1][1].startswith("Back to before turn 2:")
    assert host.notices[-1][2] == "2 files put back. What commands changed is not undone."
    assert (project / "a.txt").read_text() == "one\n", "as the first turn left it"
    assert not (project / "b.txt").exists(), "a file a later turn created is gone"
    state = await session.checkpointer.load(session.id)
    assert len(state.messages) == after_first, "the model remembers the first turn only"
    assert [e["turn"] for e in session.store.shown() if e["kind"] == "user"] == [1]
    assert [m.turn for m in session.journal.marks()] == [1]

    await session.prompt(say("hello"))
    state = await session.checkpointer.load(session.id)
    told = [str(m.content) for m in state.messages if m.role == "user"][-1]
    assert "The user rewound the session to this point." in told
    await session.close()


async def test_a_file_someone_else_changed_since_is_left_as_it_is(
    project: Path, host: RecordingHost
) -> None:
    session = await auto(project, host)
    await session.prompt(write("a.txt", "one\n"))
    await session.prompt(write("a.txt", "two\n"))
    await session.prompt(write("c.txt", "kept?\n"))
    (project / "a.txt").write_text("mine\n")  # the person edits it themselves

    await session.prompt(say("/rewind 2"))

    assert (project / "a.txt").read_text() == "mine\n"
    assert not (project / "c.txt").exists()
    assert host.notices[-1][2] == (
        "1 file put back. Left as they are, changed since: a.txt. "
        "What commands changed is not undone."
    )
    await session.close()


async def test_rewinding_the_first_turn_leaves_an_empty_conversation(
    project: Path, host: RecordingHost
) -> None:
    session = await auto(project, host)
    await session.prompt(write("a.txt", "one\n"))

    await session.prompt(say("/rewind last"))

    assert not (project / "a.txt").exists()
    assert await session.checkpointer.load(session.id) is None
    assert session.store.shown() == [] or all(
        entry["kind"] == "notice" for entry in session.store.shown()
    )
    await session.prompt(say("/rewind"))
    assert host.notices[-1][:2] == ("info", "Nothing to rewind")
    await session.prompt(say("/rewind 7"))
    assert host.notices[-1][:2] == ("info", "Nothing to rewind")
    await session.close()


async def test_a_turn_that_is_not_there_is_refused(project: Path, host: RecordingHost) -> None:
    session = await auto(project, host)
    await session.prompt(write("a.txt", "one\n"))

    await session.prompt(say("/rewind 9"))

    assert host.notices[-1][:2] == ("warning", "No such turn")
    assert (project / "a.txt").read_text() == "one\n"
    await session.close()


def change(path: Path, before: str | None, after: str | None) -> SimpleNamespace:
    return SimpleNamespace(path=str(path), before=before, after=after)


def mark(turn: int) -> rewind.TurnMark:
    return rewind.TurnMark(turn=turn, label=f"turn {turn}", at="now")


def test_the_journal_undoes_several_changes_to_one_file_newest_first(tmp_path: Path) -> None:
    journal = rewind.Journal(tmp_path / "rewind")
    target = tmp_path / "f.txt"
    journal.begin(mark(1))
    journal.record(change(target, None, "a\n"))
    journal.begin(mark(2))
    journal.record(change(target, "a\n", "b\n"))
    journal.record(change(target, "b\n", "c\r\n"))
    target.write_text("c\n")  # the endings differ from what was recorded: not a change

    undone = journal.undo(2)

    assert target.read_text() == "a\n" and undone.restored == [str(target)] and not undone.left
    assert [m.turn for m in journal.marks()] == [1]
    assert journal.undo(1).restored == [str(target)] and not target.exists()


def test_the_journal_keeps_a_bounded_number_of_turns_and_skips_huge_files(tmp_path: Path) -> None:
    journal = rewind.Journal(tmp_path / "rewind")
    big = tmp_path / "big.bin"
    for turn in range(1, rewind.KEPT_TURNS + 3):
        dropped = journal.begin(mark(turn))
        journal.record(change(tmp_path / f"{turn}.txt", None, "x"))
        (tmp_path / f"{turn}.txt").write_text("x")
    assert dropped == [2] and len(journal.marks()) == rewind.KEPT_TURNS
    assert not (tmp_path / "rewind" / "turn-1.jsonl").exists()

    last = rewind.KEPT_TURNS + 2
    big.write_text("y" * 10)
    journal.record(change(big, "x" * (rewind.MAX_FILE_CHARS + 1), "y" * 10))
    undone = journal.undo(last)
    assert undone.left == [str(big)] and big.read_text() == "y" * 10, "too large to have kept"
    assert undone.restored == [str(tmp_path / f"{last}.txt")]

    reopened = rewind.Journal(tmp_path / "rewind")
    assert [m.turn for m in reopened.marks()][-1] == last - 1, "the journal is on disk"
