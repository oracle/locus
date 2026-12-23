# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The lock two processes cannot both hold, on whichever system the tests run."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import SRC
from locus_code.engine import oslock

#: Another process: it takes the lock, writes who it is into the file, and waits to be told to end.
HOLDER = """
import os, sys
from locus_code.engine import oslock

handle = open(sys.argv[1], "a+", encoding="utf-8")
oslock.take(handle)
handle.truncate(0)
handle.write(str(os.getpid()))
handle.flush()
print("held", flush=True)
sys.stdin.readline()
"""


def holder(file: Path) -> subprocess.Popen[str]:
    """Start a process that holds the lock on ``file``, and return once it does."""
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(file)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=dict(os.environ, PYTHONPATH=str(SRC)),
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "held"
    return proc


def test_a_lock_is_held_by_one_open_file_at_a_time(tmp_path: Path) -> None:
    file = tmp_path / "in-use"
    with open(file, "a+", encoding="utf-8") as first, open(file, "a+", encoding="utf-8") as second:
        oslock.take(first)
        with pytest.raises(oslock.Held):
            oslock.take(second)
        oslock.release(first)
        oslock.take(second)


def test_what_the_holder_wrote_is_read_while_it_holds_the_lock(tmp_path: Path) -> None:
    file = tmp_path / "in-use"
    other = holder(file)
    try:
        with open(file, "a+", encoding="utf-8") as mine:
            with pytest.raises(oslock.Held):
                oslock.take(mine)
            # Who has it is written in the file, and the lock does not hide that.
            mine.seek(0)
            assert mine.read() == str(other.pid)
            assert file.read_text(encoding="utf-8") == str(other.pid)
    finally:
        assert other.stdin is not None
        other.stdin.close()
        other.wait(timeout=20)


def test_the_lock_of_a_process_that_was_killed_is_free(tmp_path: Path) -> None:
    file = tmp_path / "in-use"
    other = holder(file)
    other.kill()
    other.wait(timeout=20)
    deadline = time.monotonic() + 10
    with open(file, "a+", encoding="utf-8") as mine:
        while True:
            try:
                oslock.take(mine)
                break
            except oslock.Held:
                assert time.monotonic() < deadline, "the system gave the lock back"
                time.sleep(0.05)


def test_the_place_in_the_file_is_where_it_was(tmp_path: Path) -> None:
    file = tmp_path / "in-use"
    file.write_text("0123456789", encoding="utf-8")
    with open(file, "r+", encoding="utf-8") as handle:
        handle.seek(4)
        oslock.take(handle)
        assert handle.read(2) == "45"
        oslock.release(handle)
        assert handle.read(2) == "67"
    assert file.read_text(encoding="utf-8") == "0123456789", "nothing is written by a lock"
