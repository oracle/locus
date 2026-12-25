# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Locus Code: a terminal coding agent built on the Locus SDK.

Two processes. The engine (:mod:`locus_code.engine`) is the agent: the model
loop, the coding harness, permissions, sessions. The client is the terminal
interface, written in TypeScript and shipped inside this package. They speak
the Agent Client Protocol over the engine's standard input and output, so an
editor that speaks it can drive the same engine.
"""

import os
import sys

__version__ = "1.3.1"

__all__ = ["__version__"]


def _started_as_this_package() -> bool:
    """Whether this interpreter was started as ``python -m locus_code...``.

    While Python looks for the module that ``-m`` names, the first word of
    ``sys.argv`` is ``-m``, and the name is among the words Python was started
    with. A program that only imports this package is not such a start.
    """
    if sys.argv[:1] != ["-m"]:
        return False
    for word in sys.orig_argv[1:]:
        name = word.removeprefix("-m")
        if name == __name__ or name.startswith(f"{__name__}."):
            return True
    return False


def _leave_out_the_working_directory() -> None:
    """Take the working directory off the module path when this package is the program.

    ``python -m`` puts the folder it is started in first on the module path.
    For Locus Code that folder is a project, which nobody may have trusted
    yet: a file in it named like a module must not be imported in place of
    the real one.

    Every launcher starts Python with ``-P``, which keeps the folder off the
    path from the first instruction. This is for a start by hand without it,
    and it holds from here on: this file is the first of Locus Code that
    Python runs, whichever module of the package was named.
    """
    if sys.flags.safe_path or not sys.path or not _started_as_this_package():
        return
    try:
        here = os.getcwd()
    except OSError:
        here = ""
    first = sys.path[0]
    if first == "" or (here and os.path.normcase(first) == os.path.normcase(here)):
        del sys.path[0]


_leave_out_the_working_directory()
