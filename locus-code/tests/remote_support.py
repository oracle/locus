# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A host for the tests of a remote workspace: a folder of this machine, reached as one.

The workspace is the SDK's real backend, running real commands with ``sh``
and reading real files. Only the connection is stood in for: where a session
would open SSH, it is handed this.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import Any

import pytest

from locus_code.engine import remote
from locus_code.engine.remote import workspace as remote_workspace

ADDRESS = "ssh://deploy@build-box/srv/app"


class ShellSession:
    """The three things the SDK asks of a connection, done on this machine."""

    def __init__(self) -> None:
        self.closed = False

    def exec(self, command: str, *, timeout: float) -> tuple[int | None, bytes]:
        proc = subprocess.Popen(
            ["sh", "-c", command],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            out, _ = proc.communicate()
            return None, out or b""
        return proc.returncode, out or b""

    def upload_file(self, path: str, data: bytes) -> None:
        Path(path).write_bytes(data)

    def download_file(self, path: str) -> bytes:
        return Path(path).read_bytes()


class Host:
    """The folder that plays the host, and every connection made to it."""

    def __init__(self, folder: Path, state: Path) -> None:
        self.folder = folder
        self.state = state
        self.connected: list[remote.Target] = []
        self.backends: list[Any] = []
        self.closed = 0

    def connect(self, target: remote.Target, env: Any = None) -> Any:
        self.connected.append(target)
        host = self

        class Workspace(remote_workspace.SessionWorkspace):
            def _destroy(self) -> None:
                host.closed += 1

        backend = Workspace(
            ShellSession(),
            root=str(self.folder),
            label="ssh:build-box",
            isolated=True,
            state_dir=str(self.state),
            env=dict(env or {}),
        )
        self.backends.append(backend)
        return backend


@pytest.fixture
def host_machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Host:
    """A host with a small project on it. A session started for ``ADDRESS`` works there."""
    folder = (tmp_path / "host" / "srv" / "app").resolve()
    (folder / "docs").mkdir(parents=True)
    (folder / "README.md").write_text("# The app on the host\n", encoding="utf-8")
    (folder / ".env").write_text("TOKEN=on-the-host\n", encoding="utf-8")
    (folder.parent / "outside.txt").write_text("not in the workspace\n", encoding="utf-8")
    made = Host(folder, tmp_path / "host" / "state")
    monkeypatch.setattr(remote, "connect", made.connect)
    monkeypatch.setenv(remote.ENV, ADDRESS)
    return made
