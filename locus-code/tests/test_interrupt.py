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


# ---------------------------------------------- a time limit, and kill_shell --


def kept_shell(workspace: Workspace, monkeypatch: pytest.MonkeyPatch) -> dict:
    """Keep hold of the shell of the next command ``run`` collects."""
    seen: dict = {}
    release = workspace.release_background

    def keep(handle: str) -> None:
        seen["shell"] = workspace._shells[handle]
        release(handle)

    monkeypatch.setattr(workspace, "release_background", keep)
    return seen


def killed_outright(shell: object) -> bool:
    """Whether the shell was killed, not asked to end: it cannot have started a next step."""
    code = shell.proc.returncode  # type: ignore[attr-defined]
    # No signal on Windows: the job the shell is in was ended, and 1 is what a job leaves.
    return bool(code == 1 if sys.platform == "win32" else code == -signal.SIGKILL)


def test_a_command_past_its_time_limit_does_not_go_on_to_its_next_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = Workspace(tmp_path)
    mark = tmp_path / "second-step-ran"
    seen = kept_shell(workspace, monkeypatch)

    # The person's own command, as `!` runs it: of `make test; git push`, the push.
    result = workspace.run(f"sleep 30; touch {mark.name}; echo finished", timeout=0.5)

    assert result.timed_out and result.exit_code is None
    assert killed_outright(seen["shell"])
    assert not mark.exists() and b"finished" not in result.output


def test_a_command_that_ran_on_past_its_limit_is_ended_the_same_way(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    mark = tmp_path / "second-step-ran"
    # As the agent's tool does: started, waited on for its time, and left to run on.
    job = workspace.start_background(f"sleep 30; touch {mark.name}", foreground=True)
    assert workspace.wait_background(job.handle, 0.3).running
    shell = workspace._shells[job.handle]

    ended = workspace.kill_background(job.handle)  # kill_shell

    assert not ended.running and killed_outright(shell)
    assert not mark.exists()
    workspace.release_background(job.handle)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signal that asks")
def test_a_server_started_in_the_background_is_still_asked_to_end(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    left, ready = tmp_path / "cleaned-up", tmp_path / "ready"
    script = tmp_path / "server.sh"
    script.write_text(
        f"trap 'touch {left}; exit 0' TERM\ntouch {ready}\nsleep 30 &\nwait\n", encoding="utf-8"
    )
    # Not waited on: a server. Its own shell is the program that cleans up after itself.
    job = workspace.start_background(f"exec sh {script}")
    deadline = time.monotonic() + 10
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ready.exists(), "the server is listening for the signal"

    ended = workspace.kill_background(job.handle)

    assert not ended.running
    assert left.exists(), "it was asked to end, and its handler ran"
    workspace.release_background(job.handle)


def test_ending_a_command_does_not_fail_on_a_signal_the_system_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.harness.local import LocalBackend

    real = LocalBackend.kill_background

    def refused(self: LocalBackend, handle: str) -> object:
        # As macOS answers the last signal to a group of finished processes.
        real(self, handle)
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(LocalBackend, "kill_background", refused)
    workspace = Workspace(tmp_path)

    result = workspace.run("sleep 30; echo finished", timeout=0.5)
    assert result.timed_out and b"finished" not in result.output

    # A server too: it is over, which is what was asked for.
    job = workspace.start_background("sleep 30")
    time.sleep(0.2)
    assert not workspace.kill_background(job.handle).running
    workspace.release_background(job.handle)


def test_a_signal_refused_while_the_command_still_runs_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.harness.local import LocalBackend

    def refused(self: LocalBackend, handle: str) -> object:
        raise PermissionError(1, "Operation not permitted")  # and nothing was ended

    workspace = Workspace(tmp_path)
    job = workspace.start_background("sleep 30")
    time.sleep(0.2)
    real = LocalBackend.kill_background
    monkeypatch.setattr(LocalBackend, "kill_background", refused)

    with pytest.raises(PermissionError):
        workspace.kill_background(job.handle)

    monkeypatch.setattr(LocalBackend, "kill_background", real)
    workspace.kill_background(job.handle)
    workspace.release_background(job.handle)
