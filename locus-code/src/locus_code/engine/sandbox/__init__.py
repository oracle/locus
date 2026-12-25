# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A sandbox for the commands the agent runs.

The permission gate decides whether a command may run. This module decides
what a command can touch once it does: with the sandbox on, every command the
agent starts runs inside the sandbox the machine provides (``sandbox-exec`` on
macOS, ``bwrap`` on Linux), and the system itself refuses what the policy does
not allow, whatever the command line looked like.

What a sandboxed command can do:

- **Write** in the project folder and the temp folders, and in the folders the
  settings add (``allowWrite``). A few places stay closed even there: the
  project's ``.locus/settings.json`` and the same file in each of its
  worktrees (the engine reads them), Locus Code's own folder, and the files a
  shell or a login runs by itself. A git folder is closed except for what git
  itself keeps there: objects, refs, logs, the index, the state files and
  their lock files. So the hooks, the configuration, ``commondir`` and
  ``gitdir`` (which name another folder to take those from) and
  ``info/attributes`` are not written, in the project's git folder or in the
  one of a submodule or a worktree, and no ``.git`` is made further down in
  the project. The folders that hold those are not renamed or removed, and
  neither are the folders above the project when a command could otherwise
  move them aside. A ``.git`` file that names a folder opens that folder
  only when the folder names this checkout back.
- **Read** everything except the places credentials are kept (``~/.ssh``,
  ``~/.aws``, the stored sign-ins of Locus Code, the keychains and the rest of
  :data:`DENY_READ`), plus ``denyRead``.
- **Network**: none, or the hosts on a list through the engine's proxy
  (:mod:`~locus_code.engine.netproxy`), or all of it. Services on this machine
  (``localhost``) are a separate switch, ``local``, because a browser's
  debugging port or a database on loopback is a way out of any sandbox.
- **Other programs**: on macOS it cannot ask the system to open an
  application, send Apple events, reach the keychain or the clipboard, change
  a preference, hand a job to the system's launcher, write to a terminal
  other than its own, or signal a process it did not start. No program is
  let out of the sandbox, so the ones macOS installs to run as root (``ps``,
  ``top``) do not run. On Linux it has its own process list, and the
  folders where the system's services keep their sockets are empty.

What it does not hold: a folder a command makes in a temp folder and then
moves into the project is not looked into, so a repository made that way
keeps the hooks it was made with, and git run there later, outside the
sandbox, would use them. With the network open, a service of this machine is
still reached through the machine's address on its network. On Linux the
sandbox is mounts, which cover what exists when a command starts: a git
folder stays open apart from the protected names that are there or can be
held by an empty file, a ``commondir`` or ``gitdir`` that appears is taken
away when the command ends rather than refused, and a ``.git`` made further
down, or a folder made under ``modules`` in a git folder, is not stopped.
Sockets in the temp folders are hidden as they are found when a
command starts, so one that a program outside makes there later is reached.
A temp folder with more to hide than is hidden one by one is given to the
command empty, and the mounts reach ``bwrap`` in a file, so the line that
starts a command is no longer for a crowded temp folder.
When the project is the home folder, a ``.bash_profile`` that appears is
taken away the same way, and a file a shell runs that is a link is closed
only through what it leads to.

``excluded`` names commands that run outside (``docker``, which needs its
socket), and a single call can ask to run outside, which the gate always asks
the person about.

A sandbox is trusted only after it was tried: :func:`check` runs a probe
through the real wrapper that attempts each forbidden thing, and the sandbox
is offered only when every attempt was refused.
"""

from locus_code.engine.sandbox.base import (
    ARGUMENT,
    DENY_READ,
    ESCAPE,
    LINUX,
    MAC,
    SANDBOX_EXEC,
    VERSION,
    SandboxError,
    asks_outside,
)
from locus_code.engine.sandbox.explaining import explain
from locus_code.engine.sandbox.linux import _note, absent, linux_arguments, sweep
from locus_code.engine.sandbox.mac import mac_profile
from locus_code.engine.sandbox.paths import _shell
from locus_code.engine.sandbox.policy import Layout, Network, Policy
from locus_code.engine.sandbox.runtime import (
    Found,
    Sandbox,
    _found,
    available,
    check,
    probe,
    unavailable_reason,
)
from locus_code.engine.sandbox.wrapping import Wrapped, wrap

__all__ = [
    "ARGUMENT",
    "DENY_READ",
    "ESCAPE",
    "LINUX",
    "MAC",
    "SANDBOX_EXEC",
    "VERSION",
    "Found",
    "Layout",
    "Network",
    "Policy",
    "Sandbox",
    "SandboxError",
    "Wrapped",
    "_found",
    "_note",
    "_shell",
    "absent",
    "asks_outside",
    "available",
    "check",
    "explain",
    "linux_arguments",
    "mac_profile",
    "probe",
    "sweep",
    "unavailable_reason",
    "wrap",
]
