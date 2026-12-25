# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A command wrapped for the sandbox: what is run in its place, and in what environment."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine import netproxy
from locus_code.engine.sandbox.base import (
    ARGS_FD,
    LINUX,
    MAC,
    PROXY_VARIABLES,
    SANDBOX_EXEC,
    SandboxError,
)
from locus_code.engine.sandbox.handover import hand_over, ready
from locus_code.engine.sandbox.linux import (
    _RELAY,
    RELAY_PORT,
    _linux_line,
    _mounts,
    _note,
    absent,
    programs,
    unheld,
)
from locus_code.engine.sandbox.mac import mac_profile
from locus_code.engine.sandbox.paths import _shell
from locus_code.engine.sandbox.policy import Layout, Policy


@dataclass(frozen=True)
class Wrapped:
    """A command made ready to run in the sandbox."""

    #: The command as the agent wrote it.
    command: str
    #: The line to start in its place.
    line: str
    #: Variables the command is started with, on top of its own.
    env: dict[str, str]
    layout: Layout
    cwd: Path
    #: When it was made ready (``time.time()``).
    at: float
    #: Temp folders the command is given empty: each holds more than the
    #: sandbox hides one by one (Linux).
    emptied: tuple[Path, ...] = ()


def _proxy_environment(port: int) -> dict[str, str]:
    address = f"http://127.0.0.1:{port}"
    env: dict[str, str] = {}
    for name in PROXY_VARIABLES:
        env[name] = address
        env[name.lower()] = address
    env["NO_PROXY"] = ""
    env["no_proxy"] = ""
    return env


def wrap(
    command: str,
    policy: Policy,
    layout: Layout,
    *,
    how: str,
    cwd: Path,
    proxy: netproxy.Proxy | None = None,
) -> Wrapped:
    """``command`` as a line that runs it inside the sandbox ``how``."""
    env: dict[str, str] = {}
    inner = ["/bin/sh", "-c", command]
    if how == MAC:
        port = proxy.port if proxy is not None else None
        if port:
            env = _proxy_environment(port)
        profile = mac_profile(policy, layout, proxy_port=port)
        parts = [SANDBOX_EXEC, "-p", profile, *inner]
    elif how == LINUX:
        found = programs(layout)
        ready(policy.home)
        socket_path = proxy.unix_path if proxy is not None else None
        arguments, emptied = _mounts(
            policy, layout, bwrap=found["bwrap"], cwd=cwd, proxy_socket=socket_path
        )
        if socket_path is not None:
            env = _proxy_environment(RELAY_PORT)
            inner = [sys.executable, "-I", "-c", _RELAY, str(socket_path), str(RELAY_PORT), *inner]
        held = absent(layout)
        taken = unheld(layout)
        # The mounts go in a file: the line is no longer for having more of
        # them. On the line are the program, the file and the command.
        handed = hand_over(policy.home, arguments[1:-1])
        _note(policy.home, held, taken)
        start = (arguments[0], "--args", str(ARGS_FD), "--", *inner)
        run = " ".join(_shell(part) for part in start) + f" {ARGS_FD}<{_shell(str(handed))}"
        line = _linux_line(run, held, policy.home, programs=found, taken=taken, handed=handed)
        return Wrapped(
            command=command,
            line=line,
            env=env,
            layout=layout,
            cwd=cwd,
            at=time.time(),
            emptied=tuple(emptied),
        )
    else:
        raise SandboxError(f"no sandbox called {how!r}")
    line = "exec " + " ".join(_shell(part) for part in parts)
    return Wrapped(command=command, line=line, env=env, layout=layout, cwd=cwd, at=time.time())
