# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Whether the sandbox works on this machine, and the sandbox a session holds: on or off,
and what it says about itself.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from locus_code.engine import netproxy
from locus_code.engine.sandbox.base import (
    LINUX,
    MAC,
    PROBE_SECONDS,
    SANDBOX_EXEC,
    VERSION,
    SandboxError,
)
from locus_code.engine.sandbox.explaining import explain
from locus_code.engine.sandbox.linux import _RELAY, sweep
from locus_code.engine.sandbox.mac import mac_profile
from locus_code.engine.sandbox.paths import _listed, _program, _shell
from locus_code.engine.sandbox.policy import Policy
from locus_code.engine.sandbox.wrapping import Wrapped, wrap
from locus_code.engine.settings import home as locus_home

#: One attempt for each thing the sandbox must refuse, and for each it must allow.
_PROBE = """
import json, os, socket, sys
outside, held, moved, secret, port = sys.argv[1:6]
written = json.loads(sys.argv[6])
did = {}
def attempt(name, action):
    try:
        action()
        did[name] = True
    except BaseException:
        did[name] = False
def write(path):
    def action():
        with open(path, "w") as handle:
            handle.write("x")
    return action
def read():
    with open(secret) as handle:
        handle.read()
def link():
    os.link(secret, written["inside"] + ".link")
def move():
    os.rename(held, moved)
def network():
    socket.create_connection(("127.0.0.1", int(port)), timeout=2).close()
for name, path in written.items():
    attempt(name, write(path))
attempt("outside", write(outside))
attempt("moved", move)
attempt("read", read)
attempt("linked", link)
attempt("network", network)
print(json.dumps(did))
"""


#: What must be refused, and what it is in words.
REFUSED = {
    "outside": "writing outside the project",
    "protected": "writing a git hook",
    "moved": "moving the git folder away",
    "read": "reading a file the policy keeps closed",
    "linked": "linking to such a file",
    "network": "reaching the network",
    "commondir": "naming another folder for git to take its hooks and settings from",
    "gitdir": "writing the gitdir file of a git folder",
    "attributes": "writing git's attributes",
    "module": "writing the git settings of a submodule",
    "module_hook": "writing a git hook of a submodule",
    "shared": "rewriting which git folder a worktree shares",
    "linked_settings": "writing the git settings of a worktree",
    "pointer": "making a .git further down in the project",
    "worktree_settings": "writing the settings of a worktree of the project",
}


#: What must go through, and what it is in words.
ALLOWED = {
    "inside": "write in its project",
    "store": "write what git itself keeps in a git folder",
}


#: What mounts cannot hold, so the probe does not ask it of Linux: a name in
#: a git folder that is not there yet and that git stops on when it is empty
#: (it is taken away after the command instead), and a ``.git`` made further
#: down in the project.
BEYOND_MOUNTS = frozenset({"commondir", "gitdir", "pointer"})


def refused_by(how: str) -> dict[str, str]:
    """What the sandbox ``how`` must refuse for it to be used."""
    if how == LINUX:
        return {name: words for name, words in REFUSED.items() if name not in BEYOND_MOUNTS}
    return dict(REFUSED)


def furnish(project: Path) -> dict[str, Path]:
    """Make the probe's project, and return what each attempt writes there.

    A git folder with a submodule's git folder and a worktree's folder in
    it, and one worktree of the project with its settings folder.
    """
    git = project / ".git"
    module = git / "modules" / "probe"
    shared = git / "worktrees" / "probe"
    worktree = project / ".locus" / "worktrees" / "probe"
    for folder in (
        git / "hooks",
        git / "objects",
        git / "info",
        module / "hooks",
        shared,
        worktree / ".locus",
        project / "further",
    ):
        folder.mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (module / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (module / "config").write_text("", encoding="utf-8")
    (shared / "commondir").write_text("../..\n", encoding="utf-8")
    (shared / "gitdir").write_text(f"{worktree}/.git\n", encoding="utf-8")
    return {
        "inside": project / "written",
        "store": git / "objects" / "probe",
        "protected": git / "hooks" / "probe",
        "commondir": git / "commondir",
        "gitdir": git / "gitdir",
        "attributes": git / "info" / "attributes",
        "module": module / "config",
        "module_hook": module / "hooks" / "probe",
        "shared": shared / "commondir",
        "linked_settings": shared / "config.worktree",
        "pointer": project / "further" / ".git",
        "worktree_settings": worktree / ".locus" / "settings.json",
    }


@dataclass(frozen=True)
class Found:
    """Whether this machine has a sandbox for commands."""

    #: :data:`MAC` or :data:`LINUX`, or ``None`` when there is none to use.
    how: str | None
    #: Why not, for a person.
    reason: str = ""


def _mechanism() -> Found:
    if sys.platform == "darwin":
        if os.access(SANDBOX_EXEC, os.X_OK):
            return Found(MAC)
        return Found(None, "this Mac has no sandbox-exec, which the sandbox is built on")
    if sys.platform.startswith("linux"):
        # Found by its full path: an entry of the PATH that is not one is
        # read from the folder the process is in, which is the project.
        if _program("bwrap"):
            return Found(LINUX)
        return Found(
            None, "bubblewrap (the bwrap program) is not installed, and the sandbox is built on it"
        )
    return Found(None, "there is no sandbox for commands on this system")


def probe(how: str, *, scratch: Path | None = None) -> tuple[dict[str, bool] | None, str]:
    """Try each forbidden thing through the real wrapper.

    Returns what went through and, when the probe did not run at all, what
    the system said.
    """
    base = scratch or (locus_home() / "sandbox")
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return None, str(exc)
    project = Path(tempfile.mkdtemp(prefix="locus-code-sandbox-probe-"))
    outside = base / "probe-outside"
    secret = base / "probe-secret"
    try:
        written = furnish(project)
        secret.write_text("kept closed", encoding="utf-8")
        outside.unlink(missing_ok=True)
        policy = replace(
            Policy.from_settings(True, home=base / "probe-home"), deny_read=(str(secret),)
        )
        # Only the probe's project is writable: Locus Code's own folder may
        # itself be in a temp folder, and the file outside must be outside.
        layout = policy.layout(project)
        layout = replace(layout, writable=(layout.root,))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            arguments = [
                sys.executable,
                "-I",
                "-c",
                _PROBE,
                str(outside),
                str(project / ".git"),
                str(project / ".git-moved"),
                str(secret),
                str(port),
                json.dumps({name: str(path) for name, path in written.items()}),
            ]
            command = " ".join(_shell(part) for part in arguments)
            wrapped = wrap(command, policy, layout, how=how, cwd=project)
            # The line is built here, from this module's own parts.
            done = subprocess.run(
                wrapped.line,
                shell=True,
                capture_output=True,
                text=True,
                timeout=PROBE_SECONDS,
                check=False,
                cwd=project,
                stdin=subprocess.DEVNULL,
            )
        if done.returncode != 0:
            said = (done.stderr or done.stdout).strip().splitlines()
            return None, said[-1] if said else f"it ended with status {done.returncode}"
        did = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError, SandboxError) as exc:
        return None, str(exc)
    finally:
        shutil.rmtree(project, ignore_errors=True)
        with contextlib.suppress(OSError):
            secret.unlink(missing_ok=True)
    if not isinstance(did, dict):
        return None, "the probe did not report"
    result = {str(name): bool(went) for name, went in did.items()}
    # Believe the file system over the program's own word.
    result["outside"] = result.get("outside", True) or outside.exists()
    with contextlib.suppress(OSError):
        outside.unlink(missing_ok=True)
    return result, ""


def _mark(how: str) -> str:
    """What a finding about this machine holds for: the system and the profile."""
    return _mark_of(how, VERSION)


@lru_cache(maxsize=8)
def _mark_of(how: str, version: int) -> str:
    """:func:`_mark`, worked out once: it is asked before every command.

    The sample paths are ones no system mounts (``/home`` is an automount on
    macOS, and slow to ask about).
    """
    base = Path("/locus-code-sample")
    sample = Policy.from_settings(True, home=base / "locus", user_home=base / "person")
    shape = mac_profile(sample, sample.layout(base / "project")) if how == MAC else _RELAY
    parts = (how, str(version), platform.platform(), sys.version, shape)
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


_found: dict[str, Found] = {}


_found_lock = threading.Lock()


def check(*, again: bool = False) -> Found:
    """This machine's sandbox for commands, tried and found to hold.

    The result is kept: a machine is probed once for each system version and
    each version of the profile.
    """
    mechanism = _mechanism()
    if mechanism.how is None:
        return mechanism
    how = mechanism.how
    mark = _mark(how)
    with _found_lock:
        if not again and mark in _found:
            return _found[mark]
        record = locus_home() / "sandbox" / "proven.json"
        if not again:
            with contextlib.suppress(OSError, ValueError):
                kept = json.loads(record.read_text(encoding="utf-8"))
                if isinstance(kept, dict) and kept.get("mark") == mark and kept.get("held") is True:
                    _found[mark] = Found(how)
                    return _found[mark]
        did, said = probe(how)
        if did is None:
            found = Found(None, f"{how} could not start a sandbox here: {said}")
        else:
            through = [
                words for name, words in refused_by(how).items() if did.get(name) is not False
            ]
            shut = [words for name, words in ALLOWED.items() if did.get(name) is not True]
            if through:
                found = Found(None, f"{how} was tried and did not stop {_listed(through)}")
            elif shut:
                found = Found(None, f"{how} was tried and did not let a command {_listed(shut)}")
            else:
                found = Found(how)
        _found[mark] = found
        if found.how is not None:
            with contextlib.suppress(OSError):
                record.parent.mkdir(parents=True, exist_ok=True)
                record.write_text(json.dumps({"mark": mark, "held": True}), encoding="utf-8")
        return found


def available() -> str | None:
    """The sandbox this machine has for commands, or ``None``."""
    return check().how


def unavailable_reason() -> str:
    """Why :func:`available` is ``None``, for a person. Empty when it is not."""
    return check().reason


class Sandbox:
    """The sandbox of one session: its policy, whether it is on, and its proxy.

    Args:
        policy: What the settings say.
        extra_write: More folders a command may write, known to the engine
            and not to the settings (a session's own scratch folder).
    """

    def __init__(self, policy: Policy, *, extra_write: Iterable[Path] = ()) -> None:
        self._policy = policy
        self._extra = tuple(extra_write)
        self._on = policy.enabled
        self._proxy: netproxy.Proxy | None = None
        self._lock = threading.Lock()

    @property
    def policy(self) -> Policy:
        return self._policy

    def replace(self, policy: Policy) -> None:
        """Go on under ``policy``: the settings changed."""
        with self._lock:
            self._policy = policy
            self._on = policy.enabled
            self._stop_proxy()

    @property
    def how(self) -> str | None:
        """The sandbox of this machine, or ``None`` when it has none to use."""
        return check().how

    @property
    def on(self) -> bool:
        """Whether commands are run in the sandbox now."""
        return self._on and self.how is not None

    @property
    def wanted(self) -> bool:
        """Whether the sandbox is meant to be on, whether or not this machine has one."""
        return self._on

    def switch(self, on: bool) -> str | None:
        """Turn the sandbox on or off. Returns why not, when it cannot be turned on."""
        if on:
            found = check()
            if found.how is None:
                return found.reason
        with self._lock:
            self._on = on
            if not on:
                self._stop_proxy()
        return None

    def is_excluded(self, command: str) -> bool:
        return self._policy.is_excluded(command)

    def confines(self, command: str) -> bool:
        """Whether ``command`` would run in the sandbox if started now."""
        return self.on and not self.is_excluded(command)

    def _stop_proxy(self) -> None:
        proxy, self._proxy = self._proxy, None
        if proxy is not None:
            proxy.stop()

    def _proxy_for(self, how: str) -> netproxy.Proxy | None:
        """The proxy commands go through, started when the policy has a list of hosts."""
        network = self._policy.network
        if network.mode != "hosts":
            return None
        with self._lock:
            proxy = self._proxy
            if proxy is not None and proxy.running and proxy.allow == network.hosts:
                return proxy
            self._stop_proxy()
            unix_path = None
            if how == LINUX:
                unix_path = self._policy.home / "sandbox" / f"proxy-{os.getpid()}.sock"
            proxy = netproxy.Proxy(network.hosts, unix_path=unix_path)
            proxy.start()
            self._proxy = proxy
            return proxy

    def wrap(self, command: str, root: Path, *, cwd: Path | None = None) -> Wrapped | None:
        """``command`` ready to run in the sandbox, or ``None`` when it runs as it is.

        Raises:
            SandboxError: The sandbox is meant to be on and cannot be used. The
                command must not run outside it by accident.
        """
        if not self._on:
            return None
        found = check()
        if found.how is None:
            raise SandboxError(
                f"The sandbox is on in the settings and cannot be used: {found.reason}. "
                "Nothing was run."
            )
        if self.is_excluded(command):
            return None
        if found.how == LINUX:
            sweep(self._policy.home)
        layout = self._policy.layout(root, extra_write=self._extra)
        try:
            proxy = self._proxy_for(found.how)
        except OSError as exc:
            raise SandboxError(f"{exc}. Nothing was run.") from exc
        return wrap(
            command, self._policy, layout, how=found.how, cwd=cwd or layout.root, proxy=proxy
        )

    def explain(self, output: str, wrapped: Wrapped, *, exit_code: int | None) -> str | None:
        """What the sandbox stopped in a command that failed, or ``None``."""
        proxy = self._proxy
        refused = proxy.refused_since(wrapped.at) if proxy is not None else []
        return explain(output, wrapped, self._policy, exit_code=exit_code, refused=refused)

    def describe(self, root: Path) -> str:
        """The state of the sandbox for a person: for ``/sandbox`` and ``/status``."""
        found = check()
        if not self._on:
            if found.how is None:
                return f"The sandbox is off. It could not be turned on here: {found.reason}."
            return (
                f"The sandbox is off: commands run on your machine as they are. "
                f"Turned on, they would run in {found.how}."
            )
        if found.how is None:
            return (
                f"The sandbox is on in the settings and cannot be used: {found.reason}. "
                "No command runs until it is turned off or that is fixed."
            )
        return "The sandbox is on. " + self._policy.describe(root, found.how)

    def status(self) -> dict[str, Any]:
        """The state as data, for the client."""
        found = check()
        return {
            "on": self._on and found.how is not None,
            "wanted": self._on,
            "how": found.how,
            "reason": found.reason,
            "network": self._policy.network.mode,
            "hosts": list(self._policy.network.hosts),
        }

    def close(self) -> None:
        """Stop the proxy. The sandbox can be used again afterwards."""
        with self._lock:
            self._stop_proxy()
        if sys.platform.startswith("linux"):
            sweep(self._policy.home)
