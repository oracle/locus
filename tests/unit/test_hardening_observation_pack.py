# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ObservationPack archive is the user's own, and a read is checked.

The archive holds tool outputs as plain text, so these tests pin what keeps
it to the user who runs the agent and what keeps a recall exact:

* the default folder is a per-user one, created for that user only, closed
  when it was open to others, and refused when it is a link or belongs to
  somebody else;
* every folder the archive creates is ``0700`` and every file ``0600``, also
  under a directory the caller names;
* no folder level and no file is used through a symbolic link, the ledger
  files included, and the request still goes out when one is refused;
* ``recall`` returns bytes only when they match the record written beside
  the object, and the record matches the id;
* an object without a record is not served, is sent whole again, and gets
  its record when the same output is stored again.

Everything lives under ``tmp_path``: the system's temp folder is replaced for
the tests that use the default, and the files a planted link points at are
marker files of the test's own.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from locus.core.messages import Message, Role, ToolCall
from locus.memory.observation_pack import (
    OBSERVATION_ID_KEY,
    Observation,
    ObservationArchive,
    ObservationPack,
    SwapCostModel,
)


#: Modes, links, FIFOs and user ids are checked where the platform has them.
posix_only = pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes, links and user ids"
)

#: Swaps as soon as an output is due: no batching, no pricing.
EAGER = SwapCostModel(min_batch_bytes=0, horizon_requests=1_000_000)

#: Never swaps on its own: shows only what an earlier process already swapped.
NEVER = SwapCostModel(min_batch_bytes=10**9)

MARKER = "MARKER: a file that is not part of the archive\n"


def _big(tag: str, lines: int = 400) -> str:
    return "\n".join(f"{tag} line {n}: é ✓ {'x' * 30}" for n in range(lines))


def _history(outputs: list[str]) -> list[Message]:
    """System, task, then one call and result per output."""
    messages = [Message.system("instructions"), Message.user("task")]
    for n, text in enumerate(outputs):
        call = ToolCall(id=f"c{n}", name="read", arguments={"path": f"f{n}"})
        messages.append(Message.assistant(f"step {n}", tool_calls=[call]))
        messages.append(Message(role=Role.TOOL, tool_call_id=f"c{n}", name="read", content=text))
    return messages


def _old(history: list[Message]) -> list[Message]:
    """``history`` two requests later: its outputs are due under the default ``full_sends``."""
    return [*history, Message.assistant("1"), Message.assistant("2")]


def _cut_history(cut: str) -> list[Message]:
    """A history whose one tool output is ``cut``, an output cut on arrival."""
    call = ToolCall(id="d", name="dump")
    return [
        Message.system("instructions"),
        Message.user("task"),
        Message.assistant("x", tool_calls=[call]),
        Message(role=Role.TOOL, tool_call_id="d", name="dump", content=cut),
    ]


def _pack(directory: Path | None, **kwargs: Any) -> ObservationPack:
    kwargs.setdefault("cost_model", EAGER)
    kwargs.setdefault("full_sends", 0)
    return ObservationPack(directory=directory, **kwargs)


def _placeholders(messages: list[Message]) -> list[str]:
    return [
        str(m.metadata[OBSERVATION_ID_KEY]) for m in messages if OBSERVATION_ID_KEY in m.metadata
    ]


def _recall_all(pack: ObservationPack, obs_id: str, session: str = "s") -> str:
    """Every page of ``obs_id``, joined."""
    offset, chunks = 0, []
    while True:
        page, details = pack.recall(session, obs_id, offset=offset)
        chunks.append(page.split("\n", 2)[2])
        if details["eof"]:
            return "".join(chunks)
        offset = details["next_offset"]


def _mode(path: Path) -> str:
    """The permission bits of ``path`` itself: who may read, write and enter it."""
    return oct(os.lstat(path).st_mode & (stat.S_IRWXU | stat.S_IRWXG | stat.S_IRWXO))


def _default_name() -> str:
    """The default folder's name: per user where the temp folder is shared."""
    getuid = getattr(os, "getuid", None)
    return "locus-observation-pack" if getuid is None else f"locus-observation-pack-{getuid()}"


def _objects(directory: Path, session: str = "s") -> Path:
    return directory / session / "observation-pack" / "objects"


def _record_of(directory: Path, obs_id: str, session: str = "s") -> Path:
    return _objects(directory, session) / f"{obs_id}.json"


@pytest.fixture
def temp_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stands in for the system's temp folder, so the default never touches the real one."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def open_umask() -> Iterator[None]:
    """A umask that lets group and others in: only the archive's own modes keep them out."""
    previous = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(previous)


# ---------------------------------------------------------------------------
# The default folder
# ---------------------------------------------------------------------------


def test_constructing_a_pack_creates_and_requires_nothing(temp_folder: Path) -> None:
    pack = ObservationPack()
    assert isinstance(pack.directory, Path)
    assert pack.directory.parent == temp_folder
    assert list(temp_folder.iterdir()) == []


def test_the_default_folder_is_named_for_the_user(temp_folder: Path) -> None:
    assert ObservationPack().directory == temp_folder / _default_name()


def test_where_there_are_no_user_ids_the_default_folder_has_no_suffix(
    temp_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Windows has no user ids, and its temp folder already belongs to one user.
    monkeypatch.delattr(os, "getuid", raising=False)
    pack = _pack(None)
    assert pack.directory == temp_folder / "locus-observation-pack"
    assert _placeholders(pack.project(_history([_big("a")]), session="s"))


@posix_only
def test_the_default_folder_is_created_for_the_user_only(
    temp_folder: Path, open_umask: None
) -> None:
    pack = _pack(None)
    assert _placeholders(pack.project(_history([_big("a")]), session="s"))
    assert pack.directory.is_dir()
    assert _mode(pack.directory) == "0o700"


@posix_only
def test_a_default_folder_open_to_others_is_closed(temp_folder: Path, open_umask: None) -> None:
    pack = _pack(None)
    pack.directory.mkdir()
    pack.directory.chmod(0o755)
    assert _placeholders(pack.project(_history([_big("a")]), session="s"))
    assert _mode(pack.directory) == "0o700"


@posix_only
def test_a_default_folder_that_is_a_link_is_refused_and_the_output_goes_whole(
    temp_folder: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    pack = _pack(None)
    pack.directory.symlink_to(elsewhere, target_is_directory=True)
    history = _history([_big("a")])

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert list(elsewhere.iterdir()) == []


@posix_only
def test_a_default_folder_of_another_user_is_refused_and_the_output_goes_whole(
    temp_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The folder under this user's name is there, but somebody else made it.
    # Answering a different user id stands in for that: the folder the test
    # creates then belongs to "another user".
    someone_else = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: someone_else)
    pack = _pack(None)
    pack.directory.mkdir(mode=0o700)
    history = _history([_big("a")])

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert list(pack.directory.iterdir()) == []


@posix_only
def test_a_directory_inside_the_default_folder_closes_it_to_others_too(
    temp_folder: Path, open_umask: None
) -> None:
    # A subagent's pack lives at <default>/<session>/subagents, and may be
    # the first to use the default folder.
    default = temp_folder / _default_name()
    default.mkdir()
    default.chmod(0o755)
    pack = _pack(default / "parent" / "subagents")

    assert _placeholders(pack.project(_history([_big("a")]), session="s"))
    assert _mode(default) == "0o700"
    assert {_mode(path) for path in default.rglob("*") if path.is_dir()} == {"0o700"}


@posix_only
def test_a_directory_inside_the_default_folder_gets_the_same_checks(
    temp_folder: Path, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    default = temp_folder / _default_name()
    default.symlink_to(elsewhere, target_is_directory=True)
    pack = _pack(default / "parent" / "subagents")
    history = _history([_big("a")])

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert list(elsewhere.iterdir()) == []


# ---------------------------------------------------------------------------
# What the archive creates
# ---------------------------------------------------------------------------


@posix_only
@pytest.mark.parametrize("given", ["archive", "not/there/yet"])
def test_everything_the_archive_creates_is_for_the_user_only(
    tmp_path: Path, open_umask: None, given: str
) -> None:
    (tmp_path / "archive").mkdir(mode=0o700)
    directory = tmp_path / given
    pack = _pack(directory)
    sent = pack.project(_history([_big("a")]), session="s")
    obs_id = _placeholders(sent)[0]
    pack.recall("s", obs_id)

    root = directory / "s" / "observation-pack"
    made = sorted(path for path in tmp_path.rglob("*") if path != tmp_path / "archive")
    names = {path.relative_to(root).as_posix() for path in root.rglob("*")}
    assert {"objects", f"objects/{obs_id}.txt", "swapped.txt", "ledger.jsonl"} <= names
    open_to_others = {
        path.relative_to(tmp_path).as_posix(): _mode(path)
        for path in made
        if _mode(path) != ("0o700" if path.is_dir() else "0o600")
    }
    assert open_to_others == {}
    assert f"objects/{obs_id}.json" in names


@posix_only
def test_a_directory_the_caller_named_is_used_as_it_is_even_through_a_link(
    tmp_path: Path, open_umask: None
) -> None:
    # The directory is the caller's choice, link or not. What the archive
    # creates below it is checked and closed to others all the same.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    (tmp_path / "archive").symlink_to(elsewhere, target_is_directory=True)
    pack = _pack(tmp_path / "archive")
    text = _big("a")

    obs_id = _placeholders(pack.project(_history([text]), session="s"))[0]

    assert pack.stats("s").fail_open == 0
    assert _recall_all(pack, obs_id) == text
    made = sorted(elsewhere.rglob("*"))
    assert made
    assert {_mode(path) for path in made if path.is_dir()} == {"0o700"}
    assert {_mode(path) for path in made if not path.is_dir()} == {"0o600"}


@posix_only
@pytest.mark.parametrize("level", ["archive/s", "archive/s/observation-pack"])
def test_a_folder_level_that_is_a_link_is_refused_and_the_output_goes_whole(
    tmp_path: Path, level: str
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    link = tmp_path / level
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(elsewhere, target_is_directory=True)
    pack = _pack(tmp_path / "archive")
    history = _history([_big("a")])

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert list(elsewhere.iterdir()) == []


@posix_only
def test_a_recall_does_not_read_through_a_folder_that_became_a_link(tmp_path: Path) -> None:
    pack = _pack(tmp_path / "archive")
    obs_id = _placeholders(pack.project(_history([_big("a")]), session="s"))[0]
    objects = _objects(tmp_path / "archive")
    moved = tmp_path / "moved"
    objects.rename(moved)
    objects.symlink_to(moved, target_is_directory=True)

    with pytest.raises(OSError, match="symbolic link"):
        pack.recall("s", obs_id)


# ---------------------------------------------------------------------------
# The ledger files
# ---------------------------------------------------------------------------


@posix_only
@pytest.mark.parametrize("name", ["ledger.jsonl", "swapped.txt"])
@pytest.mark.parametrize("refused_on_open", [True, False])
def test_a_link_planted_at_a_ledger_file_is_not_written_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, refused_on_open: bool
) -> None:
    if not refused_on_open:
        # A platform whose open cannot refuse a link: the path is looked at first.
        monkeypatch.delattr(os, "O_NOFOLLOW")
    root = tmp_path / "s" / "observation-pack"
    root.mkdir(parents=True)
    marker = tmp_path / "marker.txt"
    marker.write_text(MARKER)
    (root / name).symlink_to(marker)
    pack = _pack(tmp_path)
    text = _big("a")
    history = _history([text])

    sent = pack.project(history, session="s")
    assert marker.read_text() == MARKER
    # The request still goes out, packed: only the record of it is lost.
    assert len(sent) == len(history)
    obs_id = _placeholders(sent)[0]
    assert _recall_all(pack, obs_id) == text
    assert marker.read_text() == MARKER
    assert (root / name).is_symlink()


@posix_only
def test_a_swapped_set_behind_a_link_reads_as_empty(tmp_path: Path) -> None:
    history = _old(_history([_big("a")]))
    first = ObservationPack(directory=tmp_path, cost_model=EAGER)
    assert _placeholders(first.project(history, session="s"))
    listing = tmp_path / "s" / "observation-pack" / "swapped.txt"
    planted = tmp_path / "planted.txt"
    planted.write_text(listing.read_text())
    listing.unlink()
    listing.symlink_to(planted)

    fresh = ObservationPack(directory=tmp_path, cost_model=NEVER)
    assert not _placeholders(fresh.view(history, session="s"))


@posix_only
def test_a_ledger_file_that_is_not_a_regular_file_is_not_written_to(tmp_path: Path) -> None:
    root = tmp_path / "s" / "observation-pack"
    root.mkdir(parents=True)
    pipe = root / "ledger.jsonl"
    os.mkfifo(pipe)
    # Both ends held open here, without blocking: an open of the pipe returns
    # at once, and whatever is written to it can be read back below.
    held = os.open(pipe, os.O_RDWR | os.O_NONBLOCK)
    try:
        pack = _pack(tmp_path)
        history = _history([_big("a")])
        assert _placeholders(pack.project(history, session="s"))
        try:
            written = os.read(held, 65_536)
        except BlockingIOError:
            written = b""
    finally:
        os.close(held)
    assert written == b""


# ---------------------------------------------------------------------------
# A read is checked
# ---------------------------------------------------------------------------


def test_an_untouched_object_is_recalled_exactly_and_a_changed_one_is_not(tmp_path: Path) -> None:
    text = _big("a")
    pack = _pack(tmp_path)
    obs_id = _placeholders(pack.project(_history([text]), session="s"))[0]
    assert _recall_all(pack, obs_id) == text

    stored = _objects(tmp_path) / f"{obs_id}.txt"
    changed = stored.read_bytes().replace(b"a line 7:", b"a line 8:")
    assert len(changed) == stored.stat().st_size
    stored.write_bytes(changed)

    with pytest.raises(OSError, match="does not match its record"):
        pack.recall("s", obs_id)
    assert pack.stats("s").recalled_bytes == len(text.encode())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tool", "write"),
        ("tool_call_id", "c9"),
        ("sha256", hashlib.sha256(b"something else").hexdigest()),
    ],
)
def test_an_object_whose_record_was_changed_is_not_recalled(
    tmp_path: Path, field: str, value: str
) -> None:
    pack = _pack(tmp_path)
    obs_id = _placeholders(pack.project(_history([_big("a")]), session="s"))[0]
    record = _record_of(tmp_path, obs_id)
    assert record.is_file(), "an archived object has a record beside it"
    fields = json.loads(record.read_text())
    assert fields[field] != value
    record.write_text(json.dumps({**fields, field: value}))

    with pytest.raises(OSError, match="does not match its record"):
        pack.recall("s", obs_id)


def test_bytes_and_record_changed_together_still_do_not_match_the_id(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    obs_id = _placeholders(pack.project(_history([_big("a")]), session="s"))[0]
    record = _record_of(tmp_path, obs_id)
    assert record.is_file(), "an archived object has a record beside it"
    other = _big("b").encode()
    (_objects(tmp_path) / f"{obs_id}.txt").write_bytes(other)
    fields = json.loads(record.read_text())
    record.write_text(json.dumps({**fields, "sha256": hashlib.sha256(other).hexdigest()}))

    with pytest.raises(OSError, match="does not match its record"):
        pack.recall("s", obs_id)


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"tool": 1}', '{"tool": "read"}'])
def test_an_object_whose_record_cannot_be_read_is_not_recalled(
    tmp_path: Path, content: str
) -> None:
    pack = _pack(tmp_path)
    obs_id = _placeholders(pack.project(_history([_big("a")]), session="s"))[0]
    record = _record_of(tmp_path, obs_id)
    assert record.is_file(), "an archived object has a record beside it"
    record.write_text(content)

    with pytest.raises(OSError, match="cannot be read"):
        pack.recall("s", obs_id)


@posix_only
def test_a_link_planted_at_a_record_is_not_written_through(tmp_path: Path) -> None:
    text = _big("a")
    history = _history([text])
    # The id the output will get, from a pack that archives somewhere else.
    obs_id = _placeholders(_pack(tmp_path / "other").project(history, session="s"))[0]
    objects = _objects(tmp_path / "archive")
    objects.mkdir(parents=True)
    marker = tmp_path / "marker.txt"
    marker.write_text(MARKER)
    (objects / f"{obs_id}.json").symlink_to(marker)
    pack = _pack(tmp_path / "archive")

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert marker.read_text() == MARKER


def test_an_observation_whose_id_is_not_its_own_is_not_stored(tmp_path: Path) -> None:
    # The id has to follow from the tool, the call and the content: an object
    # stored under any other id could never be checked when it is read.
    message = Message(role=Role.TOOL, tool_call_id="c0", name="read", content=_big("a"))
    observation = Observation.of(message)
    archive = ObservationArchive(tmp_path / "archive")
    for other in (
        replace(observation, tool_call_id="c1"),
        replace(observation, tool_name="write"),
        replace(observation, id="obs_0123456789abcdef01234567"),
    ):
        with pytest.raises(ValueError, match="is not the id of this tool output"):
            archive.store(other)
    assert not (tmp_path / "archive").exists()

    archive.store(observation)
    assert archive.read(observation.id) == observation.data


def test_an_archive_checks_only_folders_it_lies_in(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not inside"):
        ObservationArchive(tmp_path / "archive", top=tmp_path / "elsewhere")


# ---------------------------------------------------------------------------
# An object without a record
# ---------------------------------------------------------------------------


def test_an_object_without_a_record_is_not_served_until_it_is_stored_again(
    tmp_path: Path,
) -> None:
    text = _big("a")
    history = _old(_history([text]))
    first = ObservationPack(directory=tmp_path, cost_model=EAGER)
    obs_id = _placeholders(first.project(history, session="s"))[0]
    # As an earlier release left it: the object, and no record beside it.
    record = _record_of(tmp_path, obs_id)
    record.unlink(missing_ok=True)

    with pytest.raises(OSError, match="no record"):
        first.recall("s", obs_id)

    # A new process does not count it as swapped: the output goes whole.
    waiting = ObservationPack(directory=tmp_path, cost_model=NEVER)
    assert not _placeholders(waiting.view(history, session="s"))
    assert waiting.project(history, session="s") == history

    # Stored again from the output in hand, it gets its record and is served.
    again = ObservationPack(directory=tmp_path, cost_model=EAGER)
    assert _placeholders(again.project(history, session="s")) == [obs_id]
    assert record.is_file()
    assert _recall_all(again, obs_id) == text
    assert len(list(_objects(tmp_path).glob("*.txt"))) == 1


def test_a_changed_object_without_a_record_does_not_get_one(tmp_path: Path) -> None:
    history = _old(_history([_big("a")]))
    first = ObservationPack(directory=tmp_path, cost_model=EAGER)
    obs_id = _placeholders(first.project(history, session="s"))[0]
    record = _record_of(tmp_path, obs_id)
    record.unlink(missing_ok=True)
    (_objects(tmp_path) / f"{obs_id}.txt").write_text("something else")

    again = ObservationPack(directory=tmp_path, cost_model=EAGER)
    assert again.project(history, session="s") == history
    assert again.stats("s").fail_open == 1
    assert not record.exists()


# ---------------------------------------------------------------------------
# Outputs archived on arrival
# ---------------------------------------------------------------------------

WHOLE = _big("h", lines=2_000)


def _intake(pack: ObservationPack) -> tuple[str, str]:
    """``WHOLE`` archived on arrival: the cut text sent instead, and the archive id."""
    cut = pack.intake(WHOLE, tool_name="dump", tool_call_id="d", session="s", limit=20_000)
    assert cut is not None
    return cut, cut.split("archived as ", 1)[1].split()[0]


def test_an_output_archived_on_arrival_is_checked_like_any_other(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    cut, obs_id = _intake(pack)
    assert _recall_all(pack, obs_id) == WHOLE

    stored = _objects(tmp_path) / f"{obs_id}.txt"
    stored.write_bytes(stored.read_bytes().replace(b"h line 900:", b"h line 901:"))

    with pytest.raises(OSError, match="does not match its record"):
        pack.recall("s", obs_id)
    # The cut text is not swapped for a placeholder that leads nowhere.
    history = _cut_history(cut)
    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1


def test_a_cut_output_without_a_record_gets_one_when_it_is_packed(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    cut, obs_id = _intake(pack)
    record = _record_of(tmp_path, obs_id)
    record.unlink(missing_ok=True)

    with pytest.raises(OSError, match="no record"):
        pack.recall("s", obs_id)

    # The message names the tool and the call, and the copy on disk gives the
    # hash: together they must give the id, and then the record is written.
    assert _placeholders(pack.project(_cut_history(cut), session="s")) == [obs_id]
    assert record.is_file()
    assert _recall_all(pack, obs_id) == WHOLE


def test_a_changed_cut_output_without_a_record_stays_as_it_was_sent(tmp_path: Path) -> None:
    pack = _pack(tmp_path)
    cut, obs_id = _intake(pack)
    record = _record_of(tmp_path, obs_id)
    record.unlink(missing_ok=True)
    (_objects(tmp_path) / f"{obs_id}.txt").write_text("something else")
    history = _cut_history(cut)

    assert pack.project(history, session="s") == history
    assert pack.stats("s").fail_open == 1
    assert not record.exists()
