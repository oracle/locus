# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Stopping a command the agent waits on: its shell starts nothing more, and a stop cannot fail."""

from __future__ import annotations

import signal
import sys
import threading
import time
from pathlib import Path

import pytest
from locus.harness import JobError

from locus_code.engine.workspace import Workspace


def started(workspace: Workspace, command: str) -> tuple[threading.Thread, list]:
    """Run ``command`` as the agent's tool does, and return once it is running."""
    results: list = []
    thread = threading.Thread(target=lambda: results.append(workspace.run(command, timeout=30)))
    thread.start()
    deadline = time.monotonic() + 10
    while not workspace.waited() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert workspace.waited(), "the command started"
    time.sleep(0.2)
    return thread, results


def test_a_stopped_command_does_not_go_on_to_its_next_step(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    mark = tmp_path / "second-step-ran"
    # Named from the folder the command runs in: a path of Windows is not one a shell reads.
    thread, results = started(workspace, f"sleep 30; touch {mark.name}; echo finished")
    (handle, _) = workspace.waited()[0]
    shell = workspace._shells[handle]

    began = time.monotonic()
    assert workspace.interrupt() == 1
    thread.join(10)

    assert time.monotonic() - began < 5
    assert not thread.is_alive()
    # The shell was killed outright: it cannot have started the step after the one it was in.
    if sys.platform == "win32":
        # No signal there: the job the shell is in was ended, and 1 is what a job leaves.
        assert shell.proc.returncode == 1
    else:
        assert shell.proc.returncode == -signal.SIGKILL
    assert not mark.exists()
    assert b"finished" not in results[0].output


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "Windows has no signal that asks a program without a console to end: "
        "the job ends the command and what it started at once"
    ),
)
def test_what_the_command_started_gets_time_to_end_quietly(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    left = tmp_path / "cleaned-up"
    ready = tmp_path / "ready"
    script = tmp_path / "worker.sh"
    script.write_text(
        f"trap 'touch {left}; exit 0' TERM\ntouch {ready}\nsleep 30 &\nwait\n", encoding="utf-8"
    )
    thread, _ = started(workspace, f"sh {script}; echo finished")
    deadline = time.monotonic() + 10
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ready.exists(), "the worker is listening for the signal"

    assert workspace.interrupt() == 1
    thread.join(10)

    # The worker was asked to end, not killed outright: its handler ran.
    assert left.exists()


def test_a_stop_the_system_refuses_is_still_a_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    thread, _ = started(workspace, "sleep 30")
    real = Workspace.kill_background

    def refused(self: Workspace, handle: str) -> object:
        real(self, handle)
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(Workspace, "kill_background", refused)

    assert workspace.interrupt() == 1
    thread.join(10)
    assert not thread.is_alive()


def test_a_command_that_is_gone_is_not_counted(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    # Waited on a moment ago, and collected since: there is nothing to stop.
    workspace._foreground.add("sh999")
    with pytest.raises(JobError):
        workspace.kill_background("sh999")

    assert workspace.interrupt() == 0
