# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Linux: the mounts handed to ``bwrap`` in a file, and the empty file some of them use.

A line is one argument to the shell that runs it, and Linux takes no single
argument over 128 KiB. The mounts are as many as a project has folders to
hold in place, so they do not go on the line: they are written to a file
under Locus Code's own folder, which ``bwrap`` reads through a descriptor
(``--args``), and the line names the file.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
import time
from collections.abc import Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import ARGS_KEPT, SandboxError


def _files(home: Path) -> Path:
    """Where the files of mounts are kept: in a folder no sandboxed command writes."""
    return home / "sandbox" / "args"


def nothing(home: Path) -> Path:
    """The empty file that stands in for a protected file that is not there yet.

    It is mounted read-only in that file's place: a program reads nothing
    there, and writes nothing. It is in the folder of the sandbox's notes,
    which no sandboxed command writes.
    """
    return home / "sandbox" / "empty"


def ready(home: Path) -> None:
    """Make what the sandbox keeps in its notes, before the mounts are worked out.

    The folder is among what is mounted shut, and a mount holds only what
    is there. The empty file is made again when it is anything else.

    Raises:
        SandboxError: It could not be made.
    """
    empty = nothing(home)
    try:
        _files(home).mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            found = os.lstat(empty)
            if stat.S_ISREG(found.st_mode) and found.st_size == 0:
                return
            os.unlink(empty)
        os.close(os.open(empty, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444))
    except OSError as exc:
        raise SandboxError(f"the sandbox could not write in {home / 'sandbox'}: {exc}") from exc


def hand_over(home: Path, arguments: Sequence[str]) -> Path:
    """Write ``arguments`` for ``bwrap`` to read, and return the file.

    The file is named after this process, so that :func:`forget` can tell
    one whose writer is gone. The line that reads it takes it away.

    Raises:
        SandboxError: The file could not be written. No command runs
            without its mounts.
    """
    folder = _files(home)
    try:
        path = folder / f"{os.getpid()}-{secrets.token_hex(8)}"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(b"".join(os.fsencode(argument) + b"\0" for argument in arguments))
    except OSError as exc:
        raise SandboxError(f"the sandbox could not write its mounts in {folder}: {exc}") from exc
    return path


def _runs(writer: str) -> bool:
    """Whether the process a file is named after is still there."""
    try:
        os.kill(int(writer), 0)
    except (ValueError, ProcessLookupError):
        return False
    except OSError:
        return True
    return True


def forget(home: Path) -> None:
    """Take away the files of mounts that no line will read any more.

    One whose writer is gone, and one older than :data:`ARGS_KEPT`: a file
    is read once, when its command starts.
    """
    try:
        with os.scandir(_files(home)) as entries:
            left = [(entry.name, entry.path) for entry in entries]
    except OSError:
        return
    now = time.time()
    for name, path in left:
        with contextlib.suppress(OSError):
            if not _runs(name.partition("-")[0]) or now - os.stat(path).st_mtime > ARGS_KEPT:
                os.unlink(path)
