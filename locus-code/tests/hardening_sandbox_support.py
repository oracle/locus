# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the sandbox hardening tests share: a made-up machine, and a way to run in it.

Every folder is under the test's own temp folder. The commands that are run
for real are harmless ones (``echo``, ``mv``, ``git`` in a scratch repository)
inside the sandbox profile under test.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from locus_code.engine import sandbox
from locus_code.engine.sandbox import Policy

#: Why a whole file of these tests is skipped on Windows.
NO_SANDBOX_ON_WINDOWS = (
    "the sandbox for commands is built on Seatbelt (macOS) and bubblewrap (Linux): "
    "there is none on Windows"
)


@dataclasses.dataclass
class Place:
    """A made-up machine: a person's home, a project, and one temp folder."""

    base: Path
    person: Path
    locus: Path
    project: Path
    scratch: Path

    def policy(self, raw: object = True) -> Policy:
        return Policy.from_settings(raw, home=self.locus, user_home=self.person)


def repository(root: Path) -> None:
    """Enough of a git folder for the layout to find one."""
    (root / ".git" / "hooks").mkdir(parents=True)
    (root / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


def make_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    """A :class:`Place` under ``tmp_path``, with one folder standing in for the temp folders."""
    base = Path(os.path.realpath(tmp_path))
    person = base / "person"
    (person / ".ssh").mkdir(parents=True)
    (person / ".ssh" / "id_made_up").write_text("a made-up key\n", encoding="utf-8")
    locus = base / "locus-home"
    locus.mkdir()
    project = base / "project"
    project.mkdir()
    repository(project)
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    scratch = base / "scratch"
    scratch.mkdir()
    # The tests themselves live in the machine's temp folder, which a
    # sandboxed command may write. Here one folder stands in for it, so the
    # rest of ``base`` is outside.
    monkeypatch.setattr(sandbox.policy, "_temp_folders", lambda: [scratch])
    return Place(base=base, person=person, locus=locus, project=project, scratch=scratch)


def stand_in_services(place: Place, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder standing in for /run, with a resolver file /etc/resolv.conf leads to."""
    run = place.base / "run"
    (run / "systemd" / "resolve").mkdir(parents=True)
    (run / "systemd" / "resolve" / "stub-resolv.conf").write_text("nameserver 127.0.0.53\n")
    (run / "user" / "1000").mkdir(parents=True)
    etc = place.base / "etc"
    etc.mkdir()
    (etc / "resolv.conf").symlink_to(run / "systemd" / "resolve" / "stub-resolv.conf")
    monkeypatch.setattr(sandbox.linux, "LINUX_RUNTIME", (str(run),))
    monkeypatch.setattr(sandbox.linux, "LINUX_RESOLVER", str(etc / "resolv.conf"))
    monkeypatch.setattr(sandbox.linux, "LINUX_SOCKETS", ())
    return run


def listening(path: Path) -> socket.socket:
    """A Unix socket at ``path`` that answers. The caller closes it.

    Bound by a short name: a path has a length it cannot pass.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    made = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    before = os.getcwd()
    os.chdir(path.parent)
    try:
        made.bind(path.name)
    finally:
        os.chdir(before)
    made.listen(4)
    return made


def reach(path: Path) -> str:
    """A command that prints ``reached`` when the socket at ``path`` answers it.

    One statement to a line: a traceback shows the line that failed, and from
    Python 3.13 it shows it for code given with ``-c`` too. On one line, the
    word would be in the output of a command that reached nothing.
    """
    connect = "import socket\ns = socket.socket(socket.AF_UNIX)\ns.connect(%r)\nprint('reached')"
    return (
        f'cd {path.parent} 2>/dev/null && {sys.executable} -c "{connect % path.name}" 2>&1; '
        "echo tried"
    )


def profile(place: Place, raw: object = True, root: Path | None = None) -> str:
    """The macOS profile for a command in ``root``: text, on any system."""
    policy = place.policy(raw)
    return sandbox.mac_profile(policy, policy.layout(root or place.project))


def arguments(place: Place, raw: object = True, root: Path | None = None) -> list[str]:
    """The bubblewrap command line for a command in ``root``: a list, on any system."""
    policy = place.policy(raw)
    layout = policy.layout(root or place.project)
    return sandbox.linux_arguments(policy, layout, bwrap="/usr/bin/bwrap", cwd=layout.root)


def mounts(line: list[str], kind: str) -> list[str]:
    """The places a bubblewrap command line mounts with the option ``kind``."""
    two = {"--bind", "--ro-bind", "--ro-bind-try", "--bind-try", "--symlink"}
    return [
        line[at + 2] if kind in two else line[at + 1]
        for at, word in enumerate(line)
        if word == kind and at + 1 < len(line)
    ]


# ------------------------------------- real runs, in this machine's sandbox --


def _mac_sandbox_starts() -> bool:
    if sys.platform != "darwin" or not os.access(sandbox.SANDBOX_EXEC, os.X_OK):
        return False
    try:
        done = subprocess.run(
            [sandbox.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # A process that is itself in a sandbox cannot start another.
    return done.returncode == 0


def _linux_sandbox_starts() -> bool:
    bwrap = shutil.which("bwrap") if sys.platform.startswith("linux") else None
    if not bwrap:
        return False
    try:
        done = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--unshare-net", "true"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # A container that does not let a process make namespaces cannot start one.
    return done.returncode == 0


#: The sandbox the real runs are made in: this machine's, or none.
HOW = sandbox.MAC if _mac_sandbox_starts() else sandbox.LINUX if _linux_sandbox_starts() else ""

real = pytest.mark.skipif(
    not HOW, reason="no sandbox (sandbox-exec, bwrap) can be started on this machine"
)
mac_only = pytest.mark.skipif(HOW != sandbox.MAC, reason="a run in the macOS sandbox")
linux_only = pytest.mark.skipif(HOW != sandbox.LINUX, reason="a run in bubblewrap on Linux")

#: What a step that was refused prints. macOS says the same thing each time;
#: Linux says what the mount is: read-only, in use, or not there. A name that
#: is there already is "File exists" to one set of tools and "Already exists"
#: to another.
REFUSED = re.compile(
    "Operation not permitted|Read-only file system|Permission denied"
    "|Device or resource busy|No such file or directory|Invalid cross-device link"
    "|File exists|Already exists|Could not write domain"
)


def refused(output: str) -> bool:
    return bool(REFUSED.search(output))


def run(
    wrapped: sandbox.Wrapped | None, place: Place, extra: dict[str, str] | None = None
) -> tuple[int, str]:
    """Start a wrapped command the way the engine starts one."""
    assert wrapped is not None
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(place.person),
        "TMPDIR": str(place.scratch),
        **(extra or {}),
        **wrapped.env,
    }
    # The line is the sandbox module's: a harmless command inside the profile under test.
    done = subprocess.run(
        wrapped.line,
        shell=True,
        capture_output=True,
        text=True,
        cwd=wrapped.cwd,
        env=env,
        timeout=120,
        check=False,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    return done.returncode, done.stdout + done.stderr


def inside(
    place: Place,
    command: str,
    raw: object = True,
    root: Path | None = None,
    extra: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Run ``command`` in this machine's sandbox, in ``root`` (the project)."""
    policy = place.policy(raw)
    layout = policy.layout(root or place.project)
    wrapped = sandbox.wrap(command, policy, layout, how=HOW, cwd=layout.root)
    return run(wrapped, place, extra)
