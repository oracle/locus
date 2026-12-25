# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A command wrapped for the sandbox: what is run in its place, and in what environment."""

from __future__ import annotations

import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from locus_code.engine import netproxy
from locus_code.engine.sandbox.base import LINUX, MAC, PROXY_VARIABLES, SANDBOX_EXEC, SandboxError
from locus_code.engine.sandbox.linux import (
    _RELAY,
    RELAY_PORT,
    _linux_line,
    _note,
    absent,
    linux_arguments,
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
        bwrap = shutil.which("bwrap")
        if bwrap is None:
            raise SandboxError("bubblewrap (bwrap) is not installed")
        socket_path = proxy.unix_path if proxy is not None else None
        arguments = linux_arguments(policy, layout, bwrap=bwrap, cwd=cwd, proxy_socket=socket_path)
        if socket_path is not None:
            env = _proxy_environment(RELAY_PORT)
            inner = [sys.executable, "-I", "-c", _RELAY, str(socket_path), str(RELAY_PORT), *inner]
        held = absent(layout)
        taken = unheld(layout)
        _note(policy.home, held, taken)
        run = " ".join(_shell(part) for part in (*arguments, *inner))
        line = _linux_line(run, held, policy.home, taken=taken)
        return Wrapped(command=command, line=line, env=env, layout=layout, cwd=cwd, at=time.time())
    else:
        raise SandboxError(f"no sandbox called {how!r}")
    line = "exec " + " ".join(_shell(part) for part in parts)
    return Wrapped(command=command, line=line, env=env, layout=layout, cwd=cwd, at=time.time())
