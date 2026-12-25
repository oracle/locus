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
  project's ``.locus/settings.json`` and ``.git/hooks`` and ``.git/config``
  (each can make the engine or git run something outside the sandbox later),
  the hooks and configuration of any other git folder in the project, Locus
  Code's own folder, and the files a shell or a login runs by itself. The
  folders that hold those are not renamed or removed, and neither are the
  folders above the project when a command could otherwise move them aside.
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
  ``top``) do not run. On Linux it has its own process list.

What it does not hold: a repository a command sets up under another name and
points a ``.git`` file at is not known to be one, so git run there later,
outside the sandbox, would use its hooks. With the network open, a service
of this machine is still reached through the machine's address on its
network. On Linux a protected file that does not exist yet cannot be held.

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
