# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A remote workspace as a session uses one: the SDK's backend, interruptible.

The SDK's :class:`~locus.harness.session.SessionBackend` reads, writes and
runs on a host. A session asks a little more of its workspace, as it does of
the local one (:class:`~locus_code.engine.workspace.Workspace`): Esc stops the
commands the agent is waiting on and leaves a server it started in the
background alone, and the person runs a command of their own with ``!``.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from locus.deepagent.backends.protocol import BackendError
from locus.harness.backend import ExecResult, ExecUnsupportedError, JobError, JobStatus
from locus.harness.session import SessionBackend

from locus_code.engine import installed, shells
from locus_code.engine.remote.target import SSH, Target, WorkspaceError
from locus_code.engine.winpaths import on_windows

#: How long a path that was found to have no link in it is taken to have none, in seconds:
#: the several looks one tool call takes at its file cost one question to the host.
LINK_CHECK_SECONDS = 2.0

#: Asks the host whether a path is a symbolic link or lies behind one. ``p`` is the
#: path and ``r`` the workspace folder, both as written; the answer is one word.
_LINK_CHECK = """p={path}; r={root}
if [ -L "$p" ]; then echo link; exit 0; fi
d=$p
[ -d "$d" ] || d=${{d%/*}}
while [ -n "$d" ] && [ ! -d "$d" ]; do d=${{d%/*}}; done
[ -n "$d" ] || d=/
case "$d" in "$r") rest= ;; "$r"/*) rest=${{d#"$r"}} ;; *) echo out; exit 0 ;; esac
real=$(cd -- "$d" 2>/dev/null && pwd -P) || {{ echo closed; exit 0; }}
top=$(cd -- "$r" 2>/dev/null && pwd -P) || {{ echo closed; exit 0; }}
if [ "$real" = "$top$rest" ]; then echo plain; else echo link; fi
"""

#: Kills the shells of a job outright: the one the SDK wraps the command in, whose pid
#: is in the job's folder, and the one that reads the command line, its child.
_HALT = """d={directory}; pg=$(cat "$d/pid" 2>/dev/null); [ -n "$pg" ] || exit 0
if command -v pgrep >/dev/null 2>&1; then
  kill -s KILL $(pgrep -P "$pg" 2>/dev/null) "$pg" 2>/dev/null
else
  kill -s KILL -- "-$pg" 2>/dev/null
fi
exit 0
"""

#: What a place answers that can be worked on: it runs a command, and its ``stat`` is
#: the one the SDK lists files with (GNU coreutils or busybox; not the BSD one of macOS).
LISTS = "lists"
_READY = f"echo ready; if stat -c %F . >/dev/null 2>&1; then echo {LISTS}; fi"

#: How long connecting to the host may take, and a new sandbox to be ready, in seconds.
CONNECT_SECONDS = 20.0
READY_SECONDS = 300.0


class Remote:
    """What a session adds to a workspace of the SDK that is somewhere else.

    Mixed in before the SDK's backend, whose ``start_background`` and
    ``release_background`` it wraps.
    """

    #: Commands on the host are read as ``sh``, whatever this machine runs.
    shell = shells.Choice(shells.BASH)
    #: The sandbox of this machine confines nothing there. The session sets
    #: this as it does on a local workspace, and nothing here reads it.
    box: Any = None
    #: The place was made for this session a moment ago (an OpenShell sandbox).
    created = False
    #: The session ended and the connection was let go.
    _gone = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        #: The paths found to have no link in them, with when each was looked at.
        self._plain: dict[str, float] = {}
        #: The commands the agent waits on, by handle, in the order they started.
        self._waited: dict[str, str] = {}
        self._waited_lock = threading.Lock()
        #: Set by :meth:`interrupt` until :meth:`resume`: nothing the agent
        #: waits on may start in between.
        self._halted = threading.Event()

    @property
    def root(self) -> Path:
        """The workspace folder, as a path on the host."""
        return Path(self.capabilities.root)  # type: ignore[attr-defined]

    def resolve(self, path: str) -> str:
        """``path`` inside the workspace folder, with no symbolic link on the way to it.

        The SDK reads a path as it is written: ``..`` and ``~`` do not lead out
        of the folder. A link does, and the permission gate cannot see one: it
        weighs the name a call gives, on this machine, and the file behind a
        link is another one. So the file tools take no link here. A path that
        is one, or leads through one, is refused as a path outside the
        workspace; a command can still follow it, and is asked about as a
        command is.
        """
        joined: str = super().resolve(path)  # type: ignore[misc]
        now = time.monotonic()
        looked = self._plain.get(joined)
        if looked is not None and now - looked < LINK_CHECK_SECONDS:
            return joined
        me: Any = self
        _, said = me._run(_LINK_CHECK.format(path=shlex.quote(joined), root=shlex.quote(me._root)))
        answer = said.decode(errors="replace").strip().rpartition("\n")[2]
        if answer in ("link", "out"):
            raise BackendError("invalid_path", path)
        if len(self._plain) > 512:
            self._plain.clear()
        self._plain[joined] = now
        return joined

    def start_background(
        self,
        command: str,
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        foreground: bool = False,
    ) -> JobStatus:
        if foreground and self._halted.is_set():
            # The one error the bash tool reports as its result instead of raising.
            raise ExecUnsupportedError("Interrupted: the turn was stopped before this command ran.")
        job: JobStatus = super().start_background(  # type: ignore[misc]
            command, cwd=cwd, env=env, foreground=foreground
        )
        if foreground:
            with self._waited_lock:
                self._waited[job.handle] = command
            if self._halted.is_set():  # stopped while it was starting
                self.interrupt()
        return job

    def release_background(self, handle: str) -> None:
        with self._waited_lock:
            self._waited.pop(handle, None)
        super().release_background(handle)  # type: ignore[misc]

    def waited(self) -> list[tuple[str, str]]:
        """The commands the agent started and waited on, oldest first: handle and command."""
        with self._waited_lock:
            return list(self._waited.items())

    def run(self, command: str, *, timeout: float, outside: bool = False) -> ExecResult:
        """Run ``command`` on the host and wait for it, in a way :meth:`interrupt` can stop.

        ``outside`` is the local workspace's word for "not in the sandbox". No
        sandbox of this machine reaches the host, so it changes nothing here.
        """
        me: Any = self
        job = self.start_background(command, foreground=True)
        try:
            status = me.wait_background(job.handle, timeout)
            timed_out = bool(status.running)
            if timed_out:
                status = me.kill_background(job.handle)
            read = me.read_background(job.handle, 0)
        finally:
            with contextlib.suppress(JobError):
                self.release_background(job.handle)
        return ExecResult(
            exit_code=None if timed_out else status.exit_code,
            output=read.data,
            truncated=read.lost > 0,
            timed_out=timed_out,
            duration_s=status.elapsed_s,
        )

    def interrupt(self) -> int:
        """Stop every command the agent is waiting on, where it runs. Returns how many."""
        self._halted.set()
        with self._waited_lock:
            handles = list(self._waited)
        stopped = 0
        me: Any = self
        for handle in handles:
            # A stop must not fail: a command that is gone, or a host that no
            # longer answers, is a command that is not running for us.
            with contextlib.suppress(Exception):
                self._halt_shell(handle)
                me.kill_background(handle)
                stopped += 1
        return stopped

    def _halt_shell(self, handle: str) -> None:
        """Kill the shell of a running command outright, before what it started is asked to end.

        The SDK stops a command by signalling its whole process group and
        waiting. A shell that is asked to end may first see its step end and
        start the next one: of ``make test; git push``, the push. A shell that
        was killed starts nothing. Where the host cannot name the shell
        (no ``pgrep``), the whole group is killed at once instead.
        """
        me: Any = self
        directory = shlex.quote(me._job(handle).directory)
        me._run(_HALT.format(directory=directory))

    def resume(self) -> None:
        """Let commands start again: a new turn, or the person's own command."""
        self._halted.clear()

    def _stop(self) -> None:
        """The session ends: stop what runs for it on the host, and let the connection go.

        Asked for more than once (a signal, then the session's own closing),
        it is done once: nothing can be stopped over a connection that is gone.
        """
        if self._gone:
            return
        self._gone = True
        try:
            super()._stop()  # type: ignore[misc]
        finally:
            self._destroy()  # type: ignore[attr-defined]


class SessionWorkspace(Remote, SessionBackend):
    """Any workspace of the SDK that runs commands through a session, as a session uses it."""


def _ssh_class() -> Any:
    """The SSH backend with what a session adds. Made on first use: it needs ``paramiko``."""
    from locus.harness.ssh import SSHSandboxBackend

    class SSHWorkspace(Remote, SSHSandboxBackend):
        """A folder on a host reached over SSH."""

    return SSHWorkspace


def _openshell_class() -> Any:
    """The OpenShell backend with what a session adds."""
    # The gateway is reached over gRPC, whose library writes its own notes to the
    # terminal (one for every command the session starts once a channel is open).
    # Its errors are still let through; a person who sets the variable keeps their choice.
    os.environ.setdefault("GRPC_VERBOSITY", "ERROR")
    from locus.harness.openshell import OpenShellBackend

    class OpenShellWorkspace(Remote, OpenShellBackend):
        """A folder in an NVIDIA OpenShell sandbox."""

        def _destroy(self) -> None:
            super()._destroy()
            close = getattr(self.client, "close", None)
            if close is not None:
                with contextlib.suppress(Exception):
                    close()

    return OpenShellWorkspace


def _why(exc: BaseException, target: Target) -> str:
    """Why the host was not reached, with what the person can do about it."""
    text = f"{type(exc).__name__}: {exc}".strip(": ")
    low = text.lower()
    if "not found in known_hosts" in low or "host key" in low or "badhostkey" in low:
        return (
            f"The key of {target.host} is not one this machine knows, so nothing was sent to "
            f"it. Connect once with `ssh {target.host}` and accept its key, or pin the key in "
            f"the address with ?hostkey=<type> <base64>. ({text})"
        )
    if "authentication" in low or "no authentication methods" in low:
        return (
            f"{target.host} did not accept a key of this machine. Load one into the SSH agent "
            f"(ssh-add), or name its file in the address with ?identity=<file>. ({text})"
        )
    return f"{target.shown} could not be reached: {text}"


def _ssh(target: Target, env: Mapping[str, str]) -> Any:
    try:
        made = _ssh_class()
    except ImportError:
        raise WorkspaceError(
            "A workspace reached over SSH needs the SSH client, which is not installed. "
            + installed.adding("ssh")
        ) from None
    identity = os.path.expanduser(target.identity) if target.identity else None
    if identity and not os.path.isfile(identity):
        raise WorkspaceError(f"The key file {target.identity} named in the address is not there.")
    try:
        return made.connect(
            target.host,
            port=target.port,
            username=target.user or None,
            key_filename=identity,
            host_key=target.hostkey or None,
            known_hosts="strict",
            root=target.path,
            env=dict(env),
            connect_timeout=CONNECT_SECONDS,
        )
    except Exception as exc:
        raise WorkspaceError(_why(exc, target)) from exc


_DETAILS = re.compile(r'details = "([^"]*)"')


def _said(exc: BaseException) -> str:
    """What a gateway's error says, without the transport's own wrapping around it."""
    text = str(exc)
    found = _DETAILS.search(text)
    return found.group(1) if found else text.strip()


def _state(client: Any, target: Target) -> str:
    """Why the gateway says a sandbox is not ready, when it says; ``""`` otherwise."""
    try:
        status = client.get(target.sandbox, workspace=target.group).status
        return "; ".join(
            str(condition.message)
            for condition in status.conditions
            if str(condition.type) == "Ready" and condition.message
        )
    except Exception:
        return ""


def _missing(exc: BaseException) -> bool:
    """Whether the gateway answered that there is no such sandbox."""
    return "not_found" in str(exc).lower() or "not found" in str(exc).lower()


def _gateway(target: Target) -> dict[str, Any]:
    """How the gateway of ``target`` is reached, as the SDK's ``connect`` takes it.

    A name is a gateway the openshell program knows, signed in to as that
    program is, and no name is its active one. ``host:port`` is a gateway
    reached at that address with no sign-in: one on this machine or behind a
    tunnel. No credential is taken here either way.
    """
    if not target.host:
        return {}
    return {"endpoint": target.host} if ":" in target.host else {"cluster": target.host}


def _made(client: Any, target: Target) -> None:
    """Make the sandbox ``target`` names and wait until it runs commands."""
    try:
        spec = _image_spec(target.image) if target.image else None
        client.create(workspace=target.group, name=target.sandbox, spec=spec)
        client.wait_ready(target.sandbox, workspace=target.group, timeout_seconds=READY_SECONDS)
    except Exception as failed:
        why = _state(client, target) or _said(failed)
        # What was made a moment ago and never ran is not left behind: the
        # next try would find a sandbox of that name that runs nothing.
        with contextlib.suppress(Exception):
            client.delete(target.sandbox, workspace=target.group, allow_missing=True)
        raise WorkspaceError(
            f"The gateway could not make the sandbox {target.sandbox}, and nothing of it "
            f"is kept. It says: {why}"
        ) from failed


def _openshell(target: Target, env: Mapping[str, str]) -> Any:
    """The sandbox ``target`` names: found, or made where the address says ``?create``.

    A sandbox made here is kept when the session ends, so that the session
    can be taken up again: its conversation is about the files in it.
    """
    which = f"The gateway {target.host}" if target.host else "The active gateway"
    try:
        made = _openshell_class()
        backend = made.connect(
            target.sandbox,
            workspace=target.group,
            root=target.path,
            env=dict(env),
            **_gateway(target),
        )
    except ImportError:
        raise WorkspaceError(
            "An OpenShell sandbox needs the openshell client, which is not installed. "
            + installed.adding("openshell")
        ) from None
    except Exception as exc:
        raise WorkspaceError(
            f"{which} could not be reached: {_said(exc)}. "
            "`openshell gateway list` shows the gateways this machine knows."
        ) from exc
    client = backend.client
    try:
        client.get(target.sandbox, workspace=target.group)
    except Exception as exc:
        if not _missing(exc):
            raise WorkspaceError(
                f"{which} did not answer for {target.shown}: {_said(exc)}. "
                "`openshell gateway list` shows the gateways this machine knows."
            ) from exc
        if not target.create:
            raise WorkspaceError(
                f"There is no sandbox {target.sandbox} in the OpenShell workspace "
                f"{target.group}. Add ?create to the address to make it, or make it with "
                f"`openshell sandbox create --name {target.sandbox}`."
            ) from None
        _made(client, target)
        backend.created = True
    return backend


def _image_spec(image: str) -> Any:
    """What a new sandbox is made from when the address names an image."""
    from locus.harness.openshell import _spec

    return _spec(None, image, None)


def connect(target: Target, env: Mapping[str, str] | None = None) -> Any:
    """Connect to ``target`` and return its workspace. :class:`WorkspaceError` when it fails.

    A host's key has to be known to this machine or pinned in the address: a
    host nobody vouches for is not sent a key exchange's worth of trust.
    Nothing is written to ``known_hosts``.
    """
    if on_windows():
        raise WorkspaceError(
            "A remote workspace is not offered on Windows in this version: paths in it "
            "are read with this machine's rules for paths."
        )
    reach = _ssh if target.kind == SSH else _openshell
    backend = reach(target, env or {})
    try:
        # One command, before the session is built on it: a place that is
        # there and runs nothing (a sandbox that is stopped, a login without
        # a shell) is said now, in words.
        code, said = backend._run(_READY)
    except Exception as exc:
        code, said = None, _said(exc).encode()
    answer = said.decode(errors="replace").strip()
    if code == 0 and answer.endswith(LISTS):
        return backend
    with contextlib.suppress(Exception):
        backend._destroy()
    if code == 0:
        raise WorkspaceError(
            f"{target.shown} runs commands, but not with the tools of a Linux system: its "
            "`stat` does not take `-c`, which the file listing needs. A macOS or BSD host "
            "is not a workspace in this version."
        )
    hint = (
        f" `openshell sandbox get {target.sandbox}` shows its state." if target.kind != SSH else ""
    )
    raise WorkspaceError(
        f"{target.shown} does not run commands: {answer[-300:] or 'it did not answer'}.{hint}"
    )
