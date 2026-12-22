# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows: a program the engine starts does not get the engine's own input.

The engine is spoken to on its standard input, and one of its threads is
always waiting there for the next line. A program started without an input
of its own is handed that same pipe. On Windows one thing at a time happens
on such a pipe: the new program stops in its first instructions, where it
asks what kind of file its input is, and stays there until the client sends
something. ``git``, started while a session opens, never answers, and the
session never opens.

:func:`withhold` makes the empty input the one a new program is handed. The
engine itself goes on reading where it read before: Python keeps its own
hold of the pipe.

The same holds for a run with ``-p`` whose input is a pipe nobody writes to:
the thread that waited for it is left waiting.
"""

from __future__ import annotations

import ctypes
import os
import sys

#: ``STD_INPUT_HANDLE``, as the system call takes it.
_STANDARD_INPUT = -10

#: The empty input, once it has been opened. Kept open for as long as the process runs.
_empty: int | None = None


def withhold() -> bool:
    """Hand the programs started from now on an empty input, not this process's own.

    Returns whether that is so: true on Windows once it is done, false on any
    other system (where it is not needed) and where the system refused.
    """
    global _empty
    if sys.platform != "win32":
        return False
    if _empty is not None:
        return True
    try:
        import msvcrt

        descriptor = os.open(os.devnull, os.O_RDONLY)
        handle = msvcrt.get_osfhandle(descriptor)
        # A program started with nothing redirected takes the handle as it is.
        os.set_handle_inheritable(handle, True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.SetStdHandle.restype = ctypes.c_int
        kernel.SetStdHandle.argtypes = (ctypes.c_uint32, ctypes.c_void_p)
        if not kernel.SetStdHandle(ctypes.c_uint32(_STANDARD_INPUT & 0xFFFFFFFF), handle):
            os.close(descriptor)
            return False
    except (OSError, AttributeError, ImportError, ValueError):
        return False
    _empty = descriptor
    return True
