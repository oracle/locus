# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Start a child so that it can be ended together with what it starts.

A time limit on a child process is only a limit when it also ends the
processes that child started. Ending the direct child alone leaves the rest
running, and a caller that reads the child's output then waits for them too,
because they hold the same pipes.

The two halves go together: start the child with :func:`own_group`, and end
it with :func:`end_process_tree`.

- On POSIX the child leads a new session, so its process group id is its own
  pid, and one signal to the group reaches every process that stayed in it.
- On Windows the child leads a new process group, and ``taskkill /T`` ends
  the process with the processes it started.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from typing import Any


_WINDOWS = sys.platform == "win32"


def own_group() -> dict[str, Any]:
    """Keyword arguments for ``Popen`` (or asyncio's twin) that give the child its own group.

    Pass them when starting any child that :func:`end_process_tree` may have
    to end.
    """
    if _WINDOWS:
        # Looked up by name: the constant exists on Windows only.
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def end_process_tree(pid: int) -> None:
    """End the child ``pid``, started with :func:`own_group`, and what it started.

    Call it only while the child has not been waited for: until then its pid,
    and so its group, cannot have passed to another process. A tree that is
    already gone is not an error.
    """
    if _WINDOWS:
        # ``/T`` ends the processes the child started, ``/F`` does not ask them.
        with contextlib.suppress(OSError):
            subprocess.run(  # noqa: S603 — a fixed system command; the pid is an integer of ours
                ["taskkill", "/F", "/T", "/PID", str(int(pid))],  # noqa: S607 — found on the system path
                capture_output=True,
                check=False,
            )
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


__all__ = ["end_process_tree", "own_group"]
