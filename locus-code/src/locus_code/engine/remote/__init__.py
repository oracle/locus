# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A workspace on another machine.

A session's tools act on a workspace: files are read and changed there, and
commands run there. It is the project folder on this machine unless the run
names another one::

    locus --workspace ssh://deploy@build-box/srv/app
    locus --workspace openshell:///dev?create

From then on ``read``, ``write``, ``edit``, the searches and ``bash`` act
there: on that host, in that folder, through the SDK's
:class:`~locus.harness.ssh.SSHSandboxBackend`, or in that NVIDIA OpenShell
sandbox, through its :class:`~locus.harness.openshell.OpenShellBackend`
(:mod:`~locus_code.engine.remote.target` says how each is written). The
session itself stays here:
its settings, its sign-ins, its memory, its skills and its saved conversation
are this machine's.

What still holds, and what does not:

- The permission gate is in front of every tool, as it is locally: the same
  modes, the same rules, written against paths on the host.
- The sandbox of this machine does not confine a command that runs on another
  one, so it is off and cannot be switched on.
- What works on files of this machine is not offered: language servers,
  worktrees, going back with ``/rewind``, cutting pictures, and the tools
  that make pictures, speech and video.
"""

from locus_code.engine.remote.target import (
    ENV,
    OPENSHELL,
    SSH,
    Target,
    WorkspaceError,
    named,
    parse,
)
from locus_code.engine.remote.workspace import SessionWorkspace, connect

__all__ = [
    "ENV",
    "OPENSHELL",
    "SSH",
    "SessionWorkspace",
    "Target",
    "WorkspaceError",
    "connect",
    "named",
    "parse",
]
