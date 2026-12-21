# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Changes to one file take turns, and a file keeps its line endings."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC, RecordingHost, say
from locus_code.engine import filelock
from locus_code.engine.session import Session
from locus_code.engine.workspace import Workspace

HOLD = (
    "import asyncio, sys; sys.path.insert(0, sys.argv[1]);"
    "from locus_code.engine import filelock\n"
    "async def main():\n"
    "    async with filelock.writing([sys.argv[2]]):\n"
    "        print('held', flush=True); await asyncio.sleep(60)\n"
    "asyncio.run(main())"
)


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call ``tool`` with ``arguments``."""
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


async def session_in(project: Path) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    return session, host


# ------------------------------------------------------------ taking turns --


async def test_two_sessions_changing_one_file_at_once_lose_nothing_quietly(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write = Workspace.write_bytes

    def slowly(self: Workspace, path: str, data: bytes) -> None:
        # Long enough that, without turns, both would read before either wrote.
        time.sleep(0.05)
        write(self, path, data)

    monkeypatch.setattr(Workspace, "write_bytes", slowly)
    lost = []
    for trial in range(4):
        shared = project / f"shared{trial}.txt"
        shared.write_text("".join(f"line{n}\n" for n in range(200)))
        one, seen_one = await session_in(project)
        two, seen_two = await session_in(project)
        for session in (one, two):
            await session.prompt(call("read", path=shared.name))

        await asyncio.gather(
            one.prompt(call("edit", path=shared.name, old="line10\n", new="EDIT-ONE\n")),
            two.prompt(call("edit", path=shared.name, old="line150\n", new="EDIT-TWO\n")),
        )

        body = shared.read_text()
        done = [not host.by_tool("edit")[-1].is_error for host in (seen_one, seen_two)]
        kept = ["EDIT-ONE" in body, "EDIT-TWO" in body]
        # A change that was reported as made is in the file. The one that came
        # second is refused and says so: the file is not as that session read it.
        if done != kept or not any(done):
            lost.append((trial, done, kept))
        for host, made in zip((seen_one, seen_two), done, strict=True):
            if not made:
                assert "changed since you last read it" in host.by_tool("edit")[-1].summary
        await one.close()
        await two.close()

    assert not lost


async def test_holders_of_the_same_files_in_another_order_do_not_wait_for_ever(
    tmp_path: Path,
) -> None:
    a, b, c = (tmp_path / name for name in "abc")
    order: list[str] = []

    async def hold(name: str, *paths: Path) -> None:
        async with filelock.writing(paths):
            order.append(name)
            await asyncio.sleep(0.01)

    await asyncio.wait_for(
        asyncio.gather(hold("one", a, b), hold("two", b, a), hold("three", c, a, b)), 10
    )

    assert sorted(order) == ["one", "three", "two"]
    assert not filelock._TURNS, "nothing is kept once nobody is waiting"


@pytest.mark.skipif(filelock.fcntl is None, reason="needs advisory file locks")
async def test_another_process_changing_the_file_is_waited_for_and_not_for_ever(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "shared.txt"
    other = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(SRC), str(target)],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    try:
        assert other.stdout is not None and other.stdout.readline().strip() == "held"
        monkeypatch.setattr(filelock, "WAIT", 0.3)

        began = time.monotonic()
        async with filelock.writing([target]):
            waited = time.monotonic() - began
        assert 0.25 <= waited < 5, "it waited its turn, then went ahead"
    finally:
        other.kill()
        other.wait()

    began = time.monotonic()
    async with filelock.writing([target]):
        assert time.monotonic() - began < 0.25, "free again once the other process is gone"


# ------------------------------------------------------------ line endings --


async def test_an_edit_that_turns_one_line_into_several_keeps_crlf(project: Path) -> None:
    windows = project / "windows.txt"
    windows.write_bytes(b"alpha\r\nbeta\r\ngamma\r\n")
    unix = project / "unix.txt"
    unix.write_bytes(b"alpha\nbeta\ngamma\n")
    session, host = await session_in(project)

    for name in ("windows.txt", "unix.txt"):
        await session.prompt(call("read", path=name))
        await session.prompt(call("edit", path=name, old="beta", new="b1\nb2"))

    assert [view.status for view in host.by_tool("edit")] == ["completed", "completed"]
    assert windows.read_bytes() == b"alpha\r\nb1\r\nb2\r\ngamma\r\n"
    assert unix.read_bytes() == b"alpha\nb1\nb2\ngamma\n"
    # The file is as the session knows it: the next change needs no new read.
    await session.prompt(call("edit", path="windows.txt", old="gamma", new="g1\ng2"))
    assert windows.read_bytes() == b"alpha\r\nb1\r\nb2\r\ng1\r\ng2\r\n"
    await session.close()


def test_several_edits_to_a_crlf_file_each_keep_its_line_endings(tmp_path: Path) -> None:
    (tmp_path / "w.txt").write_bytes(b"one\r\ntwo\r\n")
    arguments: dict[str, Any] = {
        "path": "w.txt",
        "edits": [{"old": "one", "new": "1a\n1b"}, {"old": "two", "new": "2", "replace_all": True}],
    }

    filelock.keep_line_endings("multi_edit", arguments, tmp_path)

    assert arguments["edits"] == [
        {"old": "one", "new": "1a\r\n1b"},
        {"old": "two", "new": "2", "replace_all": True},
    ]
    untouched = {"path": "missing.txt", "new": "a\nb"}
    filelock.keep_line_endings("edit", untouched, tmp_path)
    assert untouched["new"] == "a\nb"
