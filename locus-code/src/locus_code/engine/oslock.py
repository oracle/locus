# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A lock on an open file that two processes cannot both hold.

Three things are told apart by it: that a session is open in another process,
that another process is changing the same file, and that a worktree is still
in use. In each the lock is taken on a file both processes open, it is never
waited for here, and the system drops it when the holder ends, however it
ends: a crash leaves nothing to clean up.

macOS and Linux lock the whole open file (``flock``). Windows locks a range of
bytes, and nobody else can read or write a byte that is locked there. So the
byte that is locked on Windows is one far beyond anything the file holds: what
is written in the file (the id of the process that has a session open) stays
readable to the process that finds it taken.
"""

from __future__ import annotations

import contextlib
import os
import sys
from typing import IO, Any

#: Where the locked byte is on Windows: past the end of any file these locks are taken on.
_FAR = 1 << 30


class Held(Exception):
    """Somebody else holds the lock: another process, or another open file of this one."""


# Which of the two this system has is settled once, when the module is read.
if sys.platform == "win32":
    import msvcrt

    def _lock(descriptor: int, how: int) -> None:
        # The call locks from where the file is being read: go there, and back.
        before = os.lseek(descriptor, 0, os.SEEK_CUR)
        os.lseek(descriptor, _FAR, os.SEEK_SET)
        try:
            msvcrt.locking(descriptor, how, 1)
        finally:
            os.lseek(descriptor, before, os.SEEK_SET)

    def _take(descriptor: int) -> None:
        try:
            _lock(descriptor, msvcrt.LK_NBLCK)
        except PermissionError as exc:
            raise Held from exc

    def _release(descriptor: int) -> None:
        _lock(descriptor, msvcrt.LK_UNLCK)

else:
    import fcntl

    def _take(descriptor: int) -> None:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Held from exc

    def _release(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def take(handle: IO[Any]) -> None:
    """Take the lock on ``handle`` now, without waiting for it.

    Raises:
        Held: Somebody else holds it.
        OSError: The system has no lock to give on this file.
    """
    _take(handle.fileno())


def release(handle: IO[Any]) -> None:
    """Give back the lock :func:`take` took on ``handle``. Closing the file does the same."""
    with contextlib.suppress(OSError, ValueError):
        _release(handle.fileno())
