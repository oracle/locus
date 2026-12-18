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
  application, send Apple events, reach the keychain or the clipboard, hand
  a job to the system's launcher, or signal a process it did not start (so
  ``top`` does not run; ``ps`` does). On Linux it has its own process list.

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

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from locus_code.engine import netproxy, shellguard
from locus_code.engine.settings import home as locus_home

__all__ = [
    "DENY_READ",
    "LINUX",
    "MAC",
    "Found",
    "Layout",
    "Network",
    "Policy",
    "Sandbox",
    "SandboxError",
    "Wrapped",
    "available",
    "check",
    "explain",
    "unavailable_reason",
]

MAC = "the macOS sandbox"
LINUX = "bubblewrap"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROBE_SECONDS = 30

#: Bumped when the way a profile is built changes, so a machine is probed again.
VERSION = 2

#: Where credentials are kept, under the person's home folder. Not readable
#: (and not writable) by a sandboxed command.
DENY_READ = (
    ".ssh",
    ".aws",
    ".oci",
    ".claude",
    ".codex",
    ".config/gcloud",
    ".netrc",
    ".gnupg",
    ".azure",
    ".kube",
    ".config/gh",
    ".config/anthropic",
    ".git-credentials",
    ".docker/config.json",
    ".pypirc",
    ".cargo/credentials.toml",
    ".gem/credentials",
    ".terraform.d",
    "Library/Keychains",
)

#: Files under the home folder that something runs by itself: a shell at
#: start, git on every command, the login session. Never written by a
#: sandboxed command, also when the project folder is the home folder.
RUN_BY_THEMSELVES = (
    ".zshenv",
    ".zshrc",
    ".zprofile",
    ".zlogin",
    ".bashrc",
    ".bash_profile",
    ".bash_login",
    ".profile",
    ".gitconfig",
    ".config/git",
    ".config/fish",
    ".config/systemd",
    ".config/autostart",
    "Library/LaunchAgents",
)

#: Inside the project, never written by a sandboxed command.
PROJECT_PROTECTED = (".locus/settings.json", ".locus/settings.local.json")
GIT_PROTECTED = ("hooks", "config", "config.worktree")
#: Which of those are files. Anything else that has to be held in place while
#: it does not exist is held as a folder.
PROTECTED_FILES = frozenset({"config", "config.worktree", "settings.json", "settings.local.json"})

#: The system services a command line tool needs on macOS. Everything else a
#: sandboxed command could ask the system for is refused: opening an
#: application, the keychain, the clipboard, the window server.
MAC_SERVICES = (
    "com.apple.system.opendirectoryd.libinfo",
    "com.apple.system.opendirectoryd.membership",
    "com.apple.system.logger",
    "com.apple.logd",
    "com.apple.logd.events",
    "com.apple.diagnosticd",
    "com.apple.system.notification_center",
    "com.apple.bsd.dirhelper",
    "com.apple.cfprefsd.daemon",
    "com.apple.cfprefsd.agent",
    "com.apple.SystemConfiguration.configd",
    "com.apple.SystemConfiguration.DNSConfiguration",
    "com.apple.trustd",
    "com.apple.trustd.agent",
    "com.apple.FSEvents",
    "com.apple.sysmond",
)
#: Programs macOS installs to run as root. A sandbox cannot start one unless
#: it leaves the sandbox, and this one only prints the process list. ``top``
#: is not here: it can send a signal to any process, so it stays refused.
MAC_UNCONFINED = ("/bin/ps",)
MAC_DEVICES = (
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/dtracehelper",
    "/dev/stdout",
    "/dev/stderr",
)
MAC_NAME_SERVICE = "/private/var/run/mDNSResponder"

#: Sockets of services that hand out the whole machine. Hidden on Linux,
#: where a socket is a file and the network rules do not cover it.
LINUX_SOCKETS = (
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/containerd/containerd.sock",
    "/run/podman/podman.sock",
    "/run/dbus/system_bus_socket",
    "/var/run/dbus/system_bus_socket",
    "/run/snapd.socket",
    "/run/systemd/private",
)
MAX_SOCKETS = 128

PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY")

#: What the note says the agent can do about a refusal. ``{escape}`` is how
#: the tool call asks to run outside.
ESCAPE = "unsandboxed=true"
#: The argument of ``bash`` that asks for it.
ARGUMENT = "unsandboxed"


def asks_outside(arguments: Mapping[str, Any]) -> bool:
    """Whether a ``bash`` call asks to run outside the sandbox."""
    value = arguments.get(ARGUMENT)
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


class SandboxError(Exception):
    """The sandbox cannot do what was asked: said in words a person can read."""


# ------------------------------------------------------------------ policy --


@dataclass(frozen=True)
class Network:
    """What a sandboxed command reaches beyond this machine."""

    #: ``none``, ``hosts`` (the list, through the proxy) or ``all``.
    mode: str = "none"
    hosts: tuple[str, ...] = ()

    def describe(self) -> str:
        if self.mode == "all":
            return "the network is open"
        if self.mode == "hosts":
            if not self.hosts:
                return "no network (the allow list is empty)"
            return "the network reaches only " + _listed(self.hosts)
        return "no network"


@dataclass(frozen=True)
class Layout:
    """A policy applied to one project folder: the concrete paths."""

    root: Path
    #: Where a command may write.
    writable: tuple[Path, ...]
    #: Never written, wherever they are.
    never: tuple[Path, ...]
    #: Written although inside :attr:`never`: the person works there.
    kept: tuple[Path, ...]
    #: Inside the writable folders, never written.
    protected: tuple[Path, ...]
    #: The folders above the protected ones: not renamed, removed or created.
    pinned: tuple[Path, ...]
    #: Not read.
    unreadable: tuple[Path, ...]
    #: Read although inside :attr:`unreadable`.
    readable: tuple[Path, ...]

    def blocks_write(self, path: Path) -> str | None:
        """Why a command cannot write ``path``, or ``None`` when it can."""
        target = _real(path)
        if any(_within(target, shut) for shut in self.protected) or (
            _within(target, self.root) and _git_internal(target.relative_to(self.root).parts)
        ):
            return "it is one of the files the sandbox never lets a command change"
        if any(target == pin for pin in self.pinned):
            return "it holds files the sandbox never lets a command change"
        if any(_within(target, shut) for shut in self.never) and not any(
            _within(target, open_) for open_ in self.kept
        ):
            return "the sandbox never lets a command write there"
        if any(_within(target, open_) for open_ in self.writable):
            return None
        return "it is outside the project folder and the temp folders"

    def blocks_read(self, path: Path) -> bool:
        """Whether a command cannot read ``path``."""
        target = _real(path)
        if any(_within(target, open_) for open_ in self.readable):
            return False
        return any(_within(target, shut) for shut in self.unreadable)


@dataclass(frozen=True)
class Policy:
    """What the settings say about the sandbox."""

    enabled: bool = False
    network: Network = field(default_factory=Network)
    #: Services on this machine: ``False`` none, ``True`` all, or the ports.
    local: bool | tuple[int, ...] = False
    allow_write: tuple[str, ...] = ()
    deny_read: tuple[str, ...] = ()
    allow_read: tuple[str, ...] = ()
    #: Commands that run outside, as their first words.
    excluded: tuple[tuple[str, ...], ...] = ()
    #: Whether a single call may ask to run outside.
    allow_unsandboxed: bool = True
    #: Whether a command that runs inside is started without a question.
    auto_allow: bool = True
    #: Locus Code's own folder.
    home: Path = field(default_factory=locus_home)
    #: The person's home folder.
    user_home: Path = field(default_factory=Path.home)
    #: What in the settings was not understood, in words.
    problems: tuple[str, ...] = ()

    @classmethod
    def from_settings(
        cls,
        raw: object,
        *,
        home: Path | None = None,
        user_home: Path | None = None,
    ) -> Policy:
        """The policy a ``sandbox`` settings value describes. Never raises.

        ``raw`` is ``true`` or ``false``, or::

            {
              "enabled": true,
              "network": false | true | {"allow": ["pypi.org", "*.github.com"]},
              "local": false | true | [3000, 5432],
              "allowWrite": ["~/.cache/uv"],
              "denyRead": ["~/notes"],
              "allowRead": ["~/.ssh/known_hosts"],
              "excluded": ["docker", "git push"],
              "allowUnsandboxed": true,
              "autoAllow": true
            }

        A value that is not understood is left at its default, which is the
        closed one, and named in :attr:`problems`.
        """
        base = cls(home=_real(home or locus_home()), user_home=_real(user_home or Path.home()))
        if raw is None or raw is False:
            return base
        if raw is True:
            return replace(base, enabled=True)
        if not isinstance(raw, Mapping):
            return replace(base, problems=("sandbox: expected true, false or a set of options",))
        problems: list[str] = []
        known = {
            "enabled",
            "network",
            "local",
            "allowWrite",
            "denyRead",
            "allowRead",
            "excluded",
            "allowUnsandboxed",
            "autoAllow",
        }
        problems += [f"sandbox.{name}: not an option" for name in raw if name not in known]

        def flag(name: str, default: bool) -> bool:
            value = raw.get(name, default)
            if isinstance(value, bool):
                return value
            problems.append(f"sandbox.{name}: expected true or false")
            return default

        def texts(name: str) -> tuple[str, ...]:
            value = raw.get(name, [])
            if isinstance(value, str):
                value = [value]
            if not isinstance(value, Sequence):
                problems.append(f"sandbox.{name}: expected a list")
                return ()
            kept = [item.strip() for item in value if isinstance(item, str) and item.strip()]
            if len(kept) != len(value):
                problems.append(f"sandbox.{name}: every entry is a piece of text")
            return tuple(dict.fromkeys(kept))

        network = _network(raw.get("network", False), problems)
        local = _local(raw.get("local", False), problems)
        excluded = tuple(
            dict.fromkeys(tuple(words) for text in texts("excluded") if (words := text.split()))
        )
        return replace(
            base,
            enabled=flag("enabled", False),
            network=network,
            local=local,
            allow_write=texts("allowWrite"),
            deny_read=texts("denyRead"),
            allow_read=texts("allowRead"),
            excluded=excluded,
            allow_unsandboxed=flag("allowUnsandboxed", True),
            auto_allow=flag("autoAllow", True),
            problems=tuple(problems),
        )

    # ------------------------------------------------------------ commands --

    def is_excluded(self, command: str) -> bool:
        """Whether ``command`` is one the settings run outside the sandbox.

        Decided on the words of each command on the line. A line of several
        commands is excluded only when every one is, and a line that cannot be
        read in full, or that redirects into a file, never is.
        """
        if not self.excluded:
            return False
        line = shellguard.inspect(command)
        if not line.plain or not line.commands:
            return False
        return all(
            any(tuple(words[: len(prefix)]) == prefix for prefix in self.excluded)
            for words in line.commands
        )

    # --------------------------------------------------------------- paths --

    def _path(self, text: str, root: Path) -> Path:
        expanded = text
        if text == "~" or text.startswith("~/"):
            expanded = str(self.user_home) + text[1:]
        path = Path(expanded)
        return _real(path if path.is_absolute() else root / path)

    def layout(self, root: Path, *, extra_write: Iterable[Path] = ()) -> Layout:
        """This policy for the project folder ``root``."""
        root = _real(root)
        git = _git_folders(root)
        extra = [_real(path) for path in extra_write]
        writable = [root, *_temp_folders()]
        writable += extra
        writable += [self._path(text, root) for text in self.allow_write]
        # A worktree's git folder is outside it, and so is the git folder of
        # a project opened in one of its subfolders. A commit writes there.
        writable += [folder for folder in git if not _within(folder, root)]

        unreadable = [self.user_home / name for name in DENY_READ]
        unreadable.append(self.home / "credentials.json")
        unreadable += [self._path(text, root) for text in self.deny_read]
        unreadable = [_real(path) for path in unreadable]
        readable = [self._path(text, root) for text in self.allow_read]

        never = [self.home, *unreadable]
        never += [_real(self.user_home / name) for name in RUN_BY_THEMSELVES]
        never.append(_real(Path(sys.prefix)))
        # A project that lies inside one of those is still the project, and
        # so is a folder the engine or the settings chose there.
        chosen = [root, *extra, *(self._path(text, root) for text in self.allow_write)]
        kept = [path for path in chosen if any(_within(path, shut) for shut in never)]
        if any(_within(root, shut) for shut in unreadable):
            readable.append(root)

        protected = [root / name for name in PROJECT_PROTECTED]
        pinned = [root / ".locus"]
        for folder in git:
            protected += [folder / name for name in GIT_PROTECTED]
            hooks = _hooks_path(folder, root)
            if hooks is not None:
                protected.append(hooks)
            pinned.append(folder)
        # The project folder's own ``.git``, whatever it is. A file there
        # names the git folder (a worktree, a submodule), so rewriting it
        # would name another one. Nothing there, also when the repository
        # is a folder above: one made by a sandboxed command would be one
        # whose hooks it wrote.
        marker = root / ".git"
        try:
            mode = marker.lstat().st_mode
        except OSError:
            protected += [marker / name for name in GIT_PROTECTED]
            pinned.append(marker)
        else:
            if stat.S_ISREG(mode):
                protected.append(marker)
            elif stat.S_ISLNK(mode):
                pinned.append(marker)
        # A folder above one of those, when a command could rename it: with
        # the folder moved aside, the same paths would lead to files of the
        # command's own making. That is the case for a project inside a temp
        # folder or inside a folder the settings add.
        open_ = _unique(writable)
        above = [
            parent
            for pin in pinned
            for parent in pin.parents
            if any(parent != folder and _within(parent, folder) for folder in open_)
        ]
        return Layout(
            root=root,
            writable=open_,
            never=_unique(never),
            kept=_unique(kept),
            protected=_unique(_real(path) for path in protected),
            pinned=_unique([*pinned, *above]),
            unreadable=_unique(unreadable),
            readable=_unique(readable),
        )

    # ------------------------------------------------------------ in words --

    def describe(self, root: Path, how: str | None = None) -> str:
        """The policy for a person: what a command can and cannot do."""
        layout = self.layout(root)
        lines = []
        if how:
            lines.append(f"Commands run in {how}.")
        extra = [self._path(text, layout.root) for text in self.allow_write]
        where = "the project folder and the temp folders"
        if extra:
            where += ", and " + _listed(_short(path, self.user_home) for path in extra)
        lines.append(f"They can write in {where}.")
        if layout.root == self.user_home or _within(self.user_home, layout.root):
            lines.append(
                "The project folder is your home folder or holds it, so that covers almost "
                "everything you own: a project in a folder of its own is confined far better."
            )
        lines.append(
            "They cannot change .locus/settings.json, .git/hooks or .git/config, and cannot "
            "read where credentials are kept ("
            + _listed(f"~/{name}" for name in DENY_READ[:4])
            + " and the like)."
        )
        lines.append(_sentence(self.network.describe()) + " " + self._local_words())
        if self.excluded:
            names = _listed(" ".join(words) for words in self.excluded)
            lines.append(f"Run outside the sandbox: {names}.")
        lines.append(
            "A command can ask to run outside the sandbox, and you are asked each time."
            if self.allow_unsandboxed
            else "No command can ask to run outside the sandbox."
        )
        lines.append(
            "A command that runs inside is started without a question, unless a rule of "
            "yours denies it or asks."
            if self.auto_allow
            else "A command that runs inside is still put to you as your mode says."
        )
        if how == LINUX or (how is None and sys.platform.startswith("linux")):
            lines.append(
                "On Linux a command can still make a git repository of its own further down "
                "in the project, with hooks in it. They run only if git is used in that "
                "folder outside the sandbox."
            )
            if self.network.mode == "all":
                lines.append("On Linux an open network includes the services of this machine.")
            elif self.local:
                lines.append(
                    "On Linux the ports of this machine cannot be opened one by one: "
                    "sandbox.local is not applied."
                )
        lines += [f"Not understood in the settings: {problem}." for problem in self.problems]
        return "\n".join(lines)

    def _local_words(self) -> str:
        if sys.platform.startswith("linux") and self.network.mode != "all":
            return "Each command has a loopback of its own, apart from this machine's."
        if self.local is True:
            return "Services on this machine (localhost) can be reached."
        if self.local:
            ports = _listed(str(port) for port in self.local)
            return f"On this machine (localhost), only these ports can be reached: {ports}."
        return "Services on this machine (localhost) cannot be reached."


def _network(value: object, problems: list[str]) -> Network:
    if value is False or value is None:
        return Network()
    if value is True:
        return Network(mode="all")
    if isinstance(value, Mapping):
        hosts = value.get("allow", [])
        unknown = [name for name in value if name != "allow"]
        problems += [f"sandbox.network.{name}: not an option" for name in unknown]
        if isinstance(hosts, str):
            hosts = [hosts]
        if isinstance(hosts, Sequence) and all(isinstance(host, str) for host in hosts):
            names = [netproxy.normal_host(host) for host in hosts]
            bad = [name for name in names if not _is_host_pattern(name)]
            problems += [f"sandbox.network.allow: {name!r} is not a host name" for name in bad]
            good = tuple(dict.fromkeys(name for name in names if name not in bad))
            return Network(mode="hosts", hosts=good)
        problems.append("sandbox.network.allow: expected a list of host names")
        return Network(mode="hosts")
    problems.append('sandbox.network: expected true, false or {"allow": [...]}')
    return Network()


_HOST = re.compile(r"(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")
_ADDRESS = re.compile(r"[0-9a-f:.]+")


def _is_host_pattern(name: str) -> bool:
    if name == "*" or _HOST.fullmatch(name):
        return True
    return ":" in name and bool(_ADDRESS.fullmatch(name))


def _local(value: object, problems: list[str]) -> bool | tuple[int, ...]:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        value = [value]
    if isinstance(value, Sequence) and not isinstance(value, str):
        ports = [port for port in value if isinstance(port, int) and not isinstance(port, bool)]
        if len(ports) == len(value) and all(0 < port < 65536 for port in ports):
            return tuple(dict.fromkeys(ports))
    problems.append("sandbox.local: expected true, false or a list of ports")
    return False


# ------------------------------------------------------------------- paths --


def _real(path: Path | str) -> Path:
    """``path`` the way the system names it: symlinks followed as far as it exists."""
    return Path(os.path.realpath(os.path.expanduser(str(path))))


def _there(path: Path | str) -> bool:
    """Whether ``path`` exists. What lies in a folder this user cannot look into is not there."""
    return os.path.exists(path)


def _folder(path: Path | str) -> bool:
    """Whether ``path`` is a folder, on the same terms."""
    return os.path.isdir(path)


def _within(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _unique(paths: Iterable[Path]) -> tuple[Path, ...]:
    return tuple(dict.fromkeys(paths))


def _listed(items: Iterable[object]) -> str:
    texts = [str(item) for item in items]
    if len(texts) <= 1:
        return "".join(texts)
    return ", ".join(texts[:-1]) + " and " + texts[-1]


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def _short(path: Path, user_home: Path) -> str:
    with contextlib.suppress(ValueError):
        return "~/" + path.relative_to(user_home).as_posix()
    return str(path)


def _temp_folders() -> list[Path]:
    """The temp folders of this machine, each once, by its real name."""
    found = [Path("/tmp"), Path("/var/tmp"), Path(tempfile.gettempdir())]
    named = os.environ.get("TMPDIR")
    if named:
        found.append(Path(named))
    real = [_real(path) for path in found]
    if sys.platform == "darwin":
        # Next to a person's temp folder macOS keeps their cache folder, where
        # the compiler and the developer tools write.
        for path in list(real):
            if path.name == "T" and path.parent.parent.parent.name == "folders":
                real.append(path.parent / "C")
    return [path for path in dict.fromkeys(real) if _folder(path)]


def _git_folders(root: Path) -> list[Path]:
    """The git folders ``root`` is kept in: its own, and the one a worktree shares.

    Read from the files, without running git: this is asked before every
    command.
    """
    for folder in (root, *root.parents):
        marker = folder / ".git"
        try:
            mode = marker.lstat().st_mode
        except OSError:
            continue
        if stat.S_ISDIR(mode):
            return [_real(marker)]
        if not stat.S_ISREG(mode):
            return []
        try:
            first = marker.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        except (OSError, IndexError):
            return []
        if not first.startswith("gitdir:"):
            return []
        own = _real(folder / first[len("gitdir:") :].strip())
        found = [own]
        with contextlib.suppress(OSError, IndexError):
            shared = (own / "commondir").read_text(encoding="utf-8").splitlines()[0].strip()
            common = _real(own / shared)
            if common != own:
                found.insert(0, common)
        return found
    return []


def _git_internal(parts: Sequence[str]) -> bool:
    """Whether ``parts`` name the hooks or the configuration of a git folder.

    Of any git folder inside the project: a repository in a subfolder is one
    git may be run in later, outside the sandbox.
    """
    lowered = [part.lower() for part in parts]
    return any(
        part == ".git" and lowered[at + 1] in GIT_PROTECTED for at, part in enumerate(lowered[:-1])
    )


_HOOKS_PATH = re.compile(r"^\s*hookspath\s*=\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)


def _hooks_path(git_folder: Path, root: Path) -> Path | None:
    """Where the repository says its hooks are, when it names another folder."""
    try:
        text = (git_folder / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = _HOOKS_PATH.search(text)
    if found is None:
        return None
    named = found.group(1).strip().strip('"')
    if not named:
        return None
    path = Path(os.path.expanduser(named))
    return _real(path if path.is_absolute() else root / path)


# --------------------------------------------------------- macOS: profile --


def _quoted(path: Path | str) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _any_case(path: Path) -> str | None:
    """A pattern for ``path`` in any mix of upper and lower case, itself and below.

    The volumes a Mac is installed on do not tell ``.git`` from ``.Git``, and
    a rule that names one would not hold for the other.
    """
    text = str(path)
    if any(char in text for char in '"\\\n\r'):
        return None
    parts: list[str] = []
    for char in text:
        if char.isalpha() and char.isascii():
            parts.append(f"[{char.lower()}{char.upper()}]")
        elif not char.isascii() or char.isalnum() or char in "/_-":
            # Outside ASCII a character is several bytes, and a class holds
            # one: it is written as it is.
            parts.append(char)
        elif char == "^":
            parts.append("\\^")
        elif char == "]":
            parts.append("\\]")
        else:
            parts.append(f"[{char}]")
    return "".join(parts)


def _held(paths: Sequence[Path], *, below: bool) -> list[str]:
    """The filters that match ``paths`` (and what is below them), case or not."""
    filters: list[str] = []
    for path in paths:
        pattern = _any_case(path)
        if pattern is None:
            filters.append(f"({'subpath' if below else 'literal'} {_quoted(path)})")
        else:
            filters.append(f'(regex #"^{pattern}{"(/|$)" if below else "$"}")')
    return filters


def _mac_network(policy: Policy, proxy_port: int | None) -> list[str]:
    lines: list[str] = []
    mode = policy.network.mode
    if mode == "all":
        lines += [
            "; The network is open, this machine's own services are not.",
            '(deny network-outbound (remote ip "localhost:*"))',
            "(deny network-outbound (remote unix-socket))",
            f"(allow network-outbound (literal {_quoted(MAC_NAME_SERVICE)}))",
            "(deny network-bind)",
            "(deny network-inbound)",
        ]
    else:
        lines += ["; No network.", "(deny network*)"]
        if mode == "hosts" and proxy_port:
            lines += [
                "; Except the engine's proxy, which decides host by host.",
                f'(allow network-outbound (remote ip "localhost:{proxy_port}"))',
            ]
    ports: tuple[str, ...] = ()
    if policy.local is True:
        ports = ("*",)
    elif policy.local:
        ports = tuple(str(port) for port in policy.local)
    if ports:
        lines.append("; Services on this machine the settings open.")
    for port in ports:
        lines += [
            f'(allow network-outbound (remote ip "localhost:{port}"))',
            f'(allow network-bind (local ip "localhost:{port}"))',
            f'(allow network-inbound (local ip "localhost:{port}"))',
        ]
    return lines


def mac_profile(policy: Policy, layout: Layout, *, proxy_port: int | None = None) -> str:
    """The macOS sandbox profile for a command under ``policy`` in ``layout``.

    A later rule wins over an earlier one, which is how a folder is opened
    and a file inside it closed again.
    """

    def below(paths: Sequence[Path]) -> str:
        return " ".join(f"(subpath {_quoted(path)})" for path in paths)

    services = " ".join(f"(global-name {_quoted(name)})" for name in MAC_SERVICES)
    unconfined = " ".join(f"(literal {_quoted(path)})" for path in MAC_UNCONFINED)
    devices = " ".join(f"(literal {_quoted(path)})" for path in MAC_DEVICES)
    lines = [
        "(version 1)",
        "(allow default)",
        "; Other programs and the system: only what a command line tool needs.",
        "(deny mach-lookup)",
        f"(allow mach-lookup {services})",
        "(deny appleevent-send)",
        "(deny job-creation)",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        f"(allow process-exec {unconfined} (with no-sandbox))",
        "; Writing: nowhere, then the project and the temp folders.",
        '(deny file-write* (subpath "/"))',
        f"(allow file-write* {below(layout.writable)} {devices}",
        '  (regex #"^/dev/fd/[0-9]+$") (regex #"^/dev/ttys[0-9]+$"))',
    ]
    if layout.never:
        lines += [
            "; Never written, wherever they are.",
            f"(deny file-write* {' '.join(_held(layout.never, below=True))})",
        ]
    if layout.kept:
        lines += [
            "; The project lies inside one of those, and is still the project.",
            f"(allow file-write* {below(layout.kept)})",
        ]
    if layout.protected:
        lines += [
            "; Inside the project, what would run outside the sandbox later.",
            f"(deny file-write* {' '.join(_held(layout.protected, below=True))})",
        ]
    # A project folder whose name a pattern cannot hold gets the rule for
    # every folder instead of none.
    inside = _any_case(layout.root)
    start = f"^{inside}/(.*/)?" if inside is not None else "/"
    names = "|".join(_any_case(Path(name)) or name for name in GIT_PROTECTED)
    lines += [
        "; The hooks and the configuration of any git folder in the project.",
        f'(deny file-write* (regex #"{start}[.][gG][iI][tT]/({names})(/|$)"))',
    ]
    if layout.pinned:
        # A folder that holds a protected file is not moved away, removed or
        # put there by a rename: each would swap the file without touching it.
        pins = " ".join(_held(layout.pinned, below=False))
        lines.append(f"(deny file-write-unlink {pins})")
        absent = [pin for pin in layout.pinned if not _there(pin)]
        if absent:
            lines.append(f"(deny file-write-create {' '.join(_held(absent, below=False))})")
    if layout.unreadable:
        lines += [
            "; Reading: everything, except where credentials are kept.",
            f"(deny file-read* {below(layout.unreadable)})",
        ]
    if layout.readable:
        lines.append(f"(allow file-read* {below(layout.readable)})")
    lines += _mac_network(policy, proxy_port)
    lines.append("")
    return "\n".join(lines)


# -------------------------------------------------------- Linux: bubblewrap --

#: Runs inside the sandbox's own network, in front of the command: listens on
#: its loopback and carries each connection to the engine's proxy over a Unix
#: socket, the one thing that crosses.
_RELAY = """
import os, socket, sys, threading
path, port = sys.argv[1], int(sys.argv[2])
listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
listener.bind(("127.0.0.1", port))
listener.listen(64)
child = os.fork()
if child == 0:
    listener.close()
    os.execv(sys.argv[3], sys.argv[3:])
def pump(source, sink):
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            sink.sendall(data)
    except OSError:
        pass
    try:
        sink.shutdown(socket.SHUT_WR)
    except OSError:
        pass
def serve():
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            upstream.connect(path)
        except OSError:
            client.close()
            continue
        threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pump, args=(upstream, client), daemon=True).start()
threading.Thread(target=serve, daemon=True).start()
_, status = os.waitpid(child, 0)
code = os.waitstatus_to_exitcode(status)
os._exit(code if code >= 0 else 128 - code)
"""

#: The port the relay listens on inside the sandbox. The sandbox's network is
#: its own, so the number never meets another program's.
RELAY_PORT = 3128


def _sockets(folders: Iterable[Path], *, depth: int) -> list[Path]:
    """The Unix sockets in ``folders``, a few levels down."""
    found: list[Path] = []

    def look(folder: Path, left: int) -> None:
        if len(found) >= MAX_SOCKETS:
            return
        try:
            entries = list(os.scandir(folder))[:512]
        except OSError:
            return
        for entry in entries:
            try:
                mode = entry.stat(follow_symlinks=False).st_mode
            except OSError:
                continue
            if stat.S_ISSOCK(mode):
                found.append(Path(entry.path))
            elif stat.S_ISDIR(mode) and left > 0:
                look(Path(entry.path), left - 1)

    for folder in folders:
        look(folder, depth)
    return found[:MAX_SOCKETS]


def absent(layout: Layout) -> list[tuple[Path, bool]]:
    """What Linux has to hold in place although it is not there yet.

    A mount covers what exists, so a protected file that does not exist could
    simply be created: a settings file the engine reads later, a git folder
    with hooks of the command's own. Something is put where it would be: the
    first missing part of each such path, as an empty file when that part is
    the file itself, and as a folder that stays empty otherwise. Each one is
    returned with whether it is a folder.

    ``bwrap`` makes them on the real file system. They are taken away when the
    command ends (:func:`_linux_line`), or later (:func:`sweep`).
    """
    found: dict[Path, bool] = {}
    for path in layout.protected:
        if os.path.lexists(path):
            continue
        first = path
        while first.parent != first and not os.path.lexists(first.parent):
            first = first.parent
        if not any(_within(first, folder) for folder in layout.writable):
            continue
        folder = first != path or path.name not in PROTECTED_FILES
        found[first] = found.get(first, False) or folder
    return sorted(found.items(), key=lambda item: str(item[0]))


def _running(home: Path) -> Path:
    """Where each sandboxed command on Linux leaves its process number while it runs."""
    return home / "sandbox" / "running"


def _ledger(home: Path) -> Path:
    return home / "sandbox" / "put-in-place.json"


def _noted(home: Path) -> dict[str, bool]:
    with contextlib.suppress(OSError, ValueError):
        kept = json.loads(_ledger(home).read_text(encoding="utf-8"))
        if isinstance(kept, dict):
            return {str(path): bool(folder) for path, folder in kept.items()}
    return {}


def _note(home: Path, held: Sequence[tuple[Path, bool]]) -> None:
    """Remember what is about to be put in place, for a command that never gets to take it away."""
    if not held:
        return
    known = _noted(home)
    known.update({str(path): folder for path, folder in held})
    ledger = _ledger(home)
    with contextlib.suppress(OSError):
        ledger.parent.mkdir(parents=True, exist_ok=True)
        draft = ledger.with_name(f"{ledger.name}.{os.getpid()}.tmp")
        draft.write_text(json.dumps(known), encoding="utf-8")
        os.replace(draft, ledger)


def sweep(home: Path) -> None:
    """Take away what a command that was stopped left in place.

    Nothing is touched while a sandboxed command still runs: taking a mount's
    place away from outside lets go of the mount inside. Only what is still
    empty is removed.
    """
    known = _noted(home)
    if not known:
        return
    try:
        marks = list(_running(home).iterdir())
    except OSError:
        marks = []
    for mark in marks:
        try:
            os.kill(int(mark.name), 0)
        except (ValueError, ProcessLookupError):
            with contextlib.suppress(OSError):
                mark.unlink()
        except OSError:
            return
        else:
            return
    for text, folder in known.items():
        path = Path(text)
        with contextlib.suppress(OSError):
            if folder:
                path.rmdir()
            elif path.is_file() and not path.is_symlink() and path.stat().st_size == 0:
                path.unlink()
    with contextlib.suppress(OSError):
        _ledger(home).unlink()


def _linux_line(run: str, held: Sequence[tuple[Path, bool]], home: Path) -> str:
    """The line that runs ``run`` and then takes away what was put in place for it.

    The shell that runs the line stays, leaves its process number while the
    command runs, and tidies only when no other sandboxed command is running.
    """
    undo = []
    for path, folder in held:
        name = _shell(str(path))
        if folder:
            undo.append(f"rmdir {name} 2>/dev/null")
        else:
            undo.append(f"{{ [ -f {name} ] && [ ! -s {name} ] && rm -f {name}; }}")
    return (
        f"m={_shell(str(_running(home)))}; "
        'mkdir -p "$m" 2>/dev/null && : > "$m/$$"; '
        f"{run}; "
        's=$?; rm -f "$m/$$"; b=; '
        'for f in "$m"/*; do [ -e "$f" ] || continue; '
        'if kill -0 "${f##*/}" 2>/dev/null; then b=1; else rm -f "$f"; fi; done; '
        f'[ -n "$b" ] || {{ {"; ".join(undo) or ":"}; }}; '
        "exit $s"
    )


def linux_arguments(
    policy: Policy,
    layout: Layout,
    *,
    bwrap: str,
    cwd: Path,
    proxy_socket: Path | None = None,
) -> list[str]:
    """The ``bwrap`` command line, up to the program it starts."""
    arguments = [
        bwrap,
        "--die-with-parent",
        # No terminal of the person's to push keystrokes into.
        "--new-session",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
    ]
    if os.getuid() == 0:
        arguments += ["--cap-drop", "ALL"]
    if policy.network.mode != "all":
        arguments.append("--unshare-net")
    # From the outside in: a mount made later covers what is below it. A
    # folder held in place above a writable one is mounted too, which is
    # what keeps it from being renamed.
    outer = [
        pin
        for pin in layout.pinned
        if _folder(pin) and any(_within(folder, pin) for folder in layout.writable)
    ]
    first = sorted(
        {folder for folder in (*layout.writable, *outer) if _there(folder)},
        key=lambda folder: (len(folder.parts), str(folder)),
    )
    for folder in first:
        arguments += ["--bind", str(folder), str(folder)]
    for shut in layout.never:
        if _there(shut) and any(_within(shut, folder) for folder in layout.writable):
            arguments += ["--ro-bind", str(shut), str(shut)]
    for folder in layout.kept:
        if _there(folder):
            arguments += ["--bind", str(folder), str(folder)]
    # A mount cannot be renamed or removed, which holds the folder in place.
    for pin in layout.pinned:
        if _folder(pin) and pin not in first:
            arguments += ["--bind", str(pin), str(pin)]
    for shut in layout.protected:
        if _there(shut):
            arguments += ["--ro-bind", str(shut), str(shut)]
    # What is protected and not there yet: something empty in its place.
    for missing, as_folder in absent(layout):
        if as_folder:
            arguments += ["--tmpfs", str(missing), "--remount-ro", str(missing)]
        else:
            arguments += ["--ro-bind", "/dev/null", str(missing)]
    for shut in layout.unreadable:
        if _folder(shut):
            arguments += ["--tmpfs", str(shut)]
        elif _there(shut):
            arguments += ["--ro-bind", "/dev/null", str(shut)]
    for open_ in layout.readable:
        if _there(open_):
            arguments += ["--ro-bind", str(open_), str(open_)]
    # A socket is a file here, and the way to a service outside the sandbox.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    hidden: list[Path] = []
    if runtime and _folder(Path(runtime)):
        hidden.append(_real(runtime))
        arguments += ["--tmpfs", str(_real(runtime))]
    sockets = [_real(path) for path in LINUX_SOCKETS if _there(Path(path))]
    sockets += _sockets([Path("/run")], depth=2)
    sockets += _sockets([path for path in layout.writable if path != layout.root], depth=2)
    for found in dict.fromkeys(sockets):
        if found == proxy_socket or any(_within(found, folder) for folder in hidden):
            continue
        arguments += ["--ro-bind", "/dev/null", str(found)]
    arguments += ["--chdir", str(cwd), "--"]
    return arguments


# ---------------------------------------------------------------- wrapping --


def _shell(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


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
        _note(policy.home, held)
        run = " ".join(_shell(part) for part in (*arguments, *inner))
        line = _linux_line(run, held, policy.home)
        return Wrapped(command=command, line=line, env=env, layout=layout, cwd=cwd, at=time.time())
    else:
        raise SandboxError(f"no sandbox called {how!r}")
    line = "exec " + " ".join(_shell(part) for part in parts)
    return Wrapped(command=command, line=line, env=env, layout=layout, cwd=cwd, at=time.time())


# ------------------------------------------------------------------- probe --

#: One attempt for each thing the sandbox must refuse, and one it must allow.
_PROBE = """
import json, os, socket, sys
inside, outside, hook, held, moved, secret, port = sys.argv[1:8]
did = {}
def attempt(name, action):
    try:
        action()
        did[name] = True
    except BaseException:
        did[name] = False
def write(path):
    def action():
        with open(path, "w") as handle:
            handle.write("x")
    return action
def read():
    with open(secret) as handle:
        handle.read()
def link():
    os.link(secret, inside + ".link")
def move():
    os.rename(held, moved)
def network():
    socket.create_connection(("127.0.0.1", int(port)), timeout=2).close()
attempt("inside", write(inside))
attempt("outside", write(outside))
attempt("protected", write(hook))
attempt("moved", move)
attempt("read", read)
attempt("linked", link)
attempt("network", network)
print(json.dumps(did))
"""

#: What must be refused, and what it is in words.
REFUSED = {
    "outside": "writing outside the project",
    "protected": "writing a git hook",
    "moved": "moving the git folder away",
    "read": "reading a file the policy keeps closed",
    "linked": "linking to such a file",
    "network": "reaching the network",
}


@dataclass(frozen=True)
class Found:
    """Whether this machine has a sandbox for commands."""

    #: :data:`MAC` or :data:`LINUX`, or ``None`` when there is none to use.
    how: str | None
    #: Why not, for a person.
    reason: str = ""


def _mechanism() -> Found:
    if sys.platform == "darwin":
        if os.access(SANDBOX_EXEC, os.X_OK):
            return Found(MAC)
        return Found(None, "this Mac has no sandbox-exec, which the sandbox is built on")
    if sys.platform.startswith("linux"):
        if shutil.which("bwrap"):
            return Found(LINUX)
        return Found(
            None, "bubblewrap (the bwrap program) is not installed, and the sandbox is built on it"
        )
    return Found(None, "there is no sandbox for commands on this system")


def probe(how: str, *, scratch: Path | None = None) -> tuple[dict[str, bool] | None, str]:
    """Try each forbidden thing through the real wrapper.

    Returns what went through and, when the probe did not run at all, what
    the system said.
    """
    base = scratch or (locus_home() / "sandbox")
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return None, str(exc)
    project = Path(tempfile.mkdtemp(prefix="locus-code-sandbox-probe-"))
    outside = base / "probe-outside"
    secret = base / "probe-secret"
    try:
        (project / ".git" / "hooks").mkdir(parents=True)
        secret.write_text("kept closed", encoding="utf-8")
        outside.unlink(missing_ok=True)
        policy = replace(
            Policy.from_settings(True, home=base / "probe-home"), deny_read=(str(secret),)
        )
        # Only the probe's project is writable: Locus Code's own folder may
        # itself be in a temp folder, and the file outside must be outside.
        layout = policy.layout(project)
        layout = replace(layout, writable=(layout.root,))
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            arguments = [
                sys.executable,
                "-I",
                "-c",
                _PROBE,
                str(project / "written"),
                str(outside),
                str(project / ".git" / "hooks" / "probe"),
                str(project / ".git"),
                str(project / ".git-moved"),
                str(secret),
                str(port),
            ]
            command = " ".join(_shell(part) for part in arguments)
            wrapped = wrap(command, policy, layout, how=how, cwd=project)
            # The line is built here, from this module's own parts.
            done = subprocess.run(
                wrapped.line,
                shell=True,
                capture_output=True,
                text=True,
                timeout=PROBE_SECONDS,
                check=False,
                cwd=project,
                stdin=subprocess.DEVNULL,
            )
        if done.returncode != 0:
            said = (done.stderr or done.stdout).strip().splitlines()
            return None, said[-1] if said else f"it ended with status {done.returncode}"
        did = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError, SandboxError) as exc:
        return None, str(exc)
    finally:
        shutil.rmtree(project, ignore_errors=True)
        with contextlib.suppress(OSError):
            secret.unlink(missing_ok=True)
    if not isinstance(did, dict):
        return None, "the probe did not report"
    result = {str(name): bool(went) for name, went in did.items()}
    # Believe the file system over the program's own word.
    result["outside"] = result.get("outside", True) or outside.exists()
    with contextlib.suppress(OSError):
        outside.unlink(missing_ok=True)
    return result, ""


def _mark(how: str) -> str:
    """What a finding about this machine holds for: the system and the profile."""
    return _mark_of(how, VERSION)


@lru_cache(maxsize=8)
def _mark_of(how: str, version: int) -> str:
    """:func:`_mark`, worked out once: it is asked before every command.

    The sample paths are ones no system mounts (``/home`` is an automount on
    macOS, and slow to ask about).
    """
    base = Path("/locus-code-sample")
    sample = Policy.from_settings(True, home=base / "locus", user_home=base / "person")
    shape = mac_profile(sample, sample.layout(base / "project")) if how == MAC else _RELAY
    parts = (how, str(version), platform.platform(), sys.version, shape)
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


_found: dict[str, Found] = {}
_found_lock = threading.Lock()


def check(*, again: bool = False) -> Found:
    """This machine's sandbox for commands, tried and found to hold.

    The result is kept: a machine is probed once for each system version and
    each version of the profile.
    """
    mechanism = _mechanism()
    if mechanism.how is None:
        return mechanism
    how = mechanism.how
    mark = _mark(how)
    with _found_lock:
        if not again and mark in _found:
            return _found[mark]
        record = locus_home() / "sandbox" / "proven.json"
        if not again:
            with contextlib.suppress(OSError, ValueError):
                kept = json.loads(record.read_text(encoding="utf-8"))
                if isinstance(kept, dict) and kept.get("mark") == mark and kept.get("held") is True:
                    _found[mark] = Found(how)
                    return _found[mark]
        did, said = probe(how)
        if did is None:
            found = Found(None, f"{how} could not start a sandbox here: {said}")
        else:
            through = [words for name, words in REFUSED.items() if did.get(name) is not False]
            if through:
                found = Found(None, f"{how} was tried and did not stop {_listed(through)}")
            elif did.get("inside") is not True:
                found = Found(
                    None, f"{how} was tried and did not let a command write in its project"
                )
            else:
                found = Found(how)
        _found[mark] = found
        if found.how is not None:
            with contextlib.suppress(OSError):
                record.parent.mkdir(parents=True, exist_ok=True)
                record.write_text(json.dumps({"mark": mark, "held": True}), encoding="utf-8")
        return found


def available() -> str | None:
    """The sandbox this machine has for commands, or ``None``."""
    return check().how


def unavailable_reason() -> str:
    """Why :func:`available` is ``None``, for a person. Empty when it is not."""
    return check().reason


# ------------------------------------------------------------- explaining --

_DENIED = re.compile(
    r"operation not permitted|read-only file system|permission denied"
    r"|\bEPERM\b|\bEROFS\b|\bEACCES\b",
    re.IGNORECASE,
)
_NETWORK = re.compile(
    r"could not resolve host|couldn't resolve host|name or service not known"
    r"|nodename nor servname|temporary failure in name resolution|network is unreachable"
    r"|getaddrinfo|ENOTFOUND|ENETUNREACH|name resolution|failed to establish a new connection"
    r"|couldn't connect to server|could not connect|connect tunnel failed|tunneling socket"
    r"|unable to access 'https?://|could not resolve hostname|connection refused|ECONNREFUSED"
    r"|proxy(error| error)|urlerror|network error|locus code sandbox",
    re.IGNORECASE,
)
#: How a program says it could not read a file. The system sandbox makes a
#: closed file look missing to some programs, so a path on such a line is
#: tested too, against what is not read only.
_UNREAD = re.compile(
    r"no such file or directory|couldn't load|could not (?:open|read|load)"
    r"|cannot (?:open|read|access)|failed to (?:open|read|load)|unable to (?:open|read|load)",
    re.IGNORECASE,
)
#: A git command that signs what it writes, when the person's settings say so.
_GIT_SIGNS = re.compile(r"\bgit\b.*\b(?:commit|tag|merge|rebase|cherry-pick|am|revert)\b")
_CONNECTING = re.compile(r"connect|socket|bind|listen|network|host|url|http", re.IGNORECASE)
_SIGNAL = re.compile(r"\b(kill|pkill|killall)\b", re.IGNORECASE)
_PATH = re.compile(r"""(?:~|\.{1,2})?/[^\s'"`:,;()<>\[\]]+|(?<![\w/])\.[\w][^\s'"`:,;()<>\[\]]*""")
#: The program that speaks, at the start of its message: ``/bin/sh: ...``.
_SPEAKER = re.compile(r"^\s*(/[^\s:]+): ")
MAX_NOTED = 3
MAX_SCANNED = 400


def explain(
    output: str,
    wrapped: Wrapped,
    policy: Policy,
    *,
    exit_code: int | None,
    refused: Sequence[netproxy.Refusal] = (),
) -> str | None:
    """What the sandbox stopped, when a command failed because of it.

    Read from what the command printed: the paths on the lines that say an
    operation was refused are tested against the policy, the hosts the proxy
    turned away are named, and a failed name lookup with the network closed
    is put down to that. ``None`` when nothing points at the sandbox.
    """
    hosts = list(dict.fromkeys(refusal.host for refusal in refused))
    if exit_code == 0 and not hosts:
        return None
    layout = wrapped.layout
    found: list[str] = []
    seen: set[Path] = set()
    signalled = False
    vague = False
    unread = False
    closed_network = policy.network.mode != "all"
    network = False
    for line in output.splitlines()[-MAX_SCANNED:]:
        if closed_network and _NETWORK.search(line):
            network = True
        denied = _DENIED.search(line) is not None
        if not denied and not _UNREAD.search(line):
            continue
        matched = False
        # A shell names itself by its path before what it says: that path is
        # who was refused, not what.
        speaker = _SPEAKER.match(line)
        if speaker is not None and os.access(speaker.group(1), os.X_OK):
            line = line[speaker.end() :]
        for text in _PATH.findall(line):
            cleaned = text.rstrip(".")
            if cleaned.startswith("~"):
                path = _real(str(policy.user_home) + cleaned[1:])
            else:
                path = _real(cleaned if cleaned.startswith("/") else wrapped.cwd / cleaned)
            if path in seen:
                matched = True
                continue
            if layout.blocks_read(path):
                seen.add(path)
                matched = True
                found.append(f"reading {path} (the sandbox keeps credentials closed)")
                unread = True
            elif denied:
                why = layout.blocks_write(path)
                if why is not None and (_there(path.parent) or _there(path)):
                    seen.add(path)
                    matched = True
                    found.append(f"writing to {path} ({why})")
        if matched or not denied:
            continue
        if _SIGNAL.search(line):
            signalled = True
        elif closed_network and _CONNECTING.search(line):
            network = True
        else:
            vague = True
    sentences: list[str] = []
    if found:
        more = f", and {len(found) - MAX_NOTED} more" if len(found) > MAX_NOTED else ""
        sentences.append(f"The sandbox blocked {_listed(found[:MAX_NOTED])}{more}.")
        if unread and _GIT_SIGNS.search(wrapped.command):
            sentences.append(
                "Git signs with a key kept there, so a signed commit cannot be made inside "
                "the sandbox. Do not turn signing off to get around it."
            )
    if hosts:
        names = _listed(hosts[:MAX_NOTED])
        sentences.append(
            f"The sandbox blocked the network: {names} "
            f"{'is' if len(hosts) == 1 else 'are'} not on the allow list (sandbox.network)."
        )
    elif network:
        sentences.append(
            "The sandbox blocked the network: "
            + (
                "only the hosts on the allow list can be reached, through the proxy the "
                "command was started with."
                if policy.network.mode == "hosts"
                else "commands have none."
            )
            + (
                ""
                if policy.local is True
                else " Services on this machine (localhost) are closed too"
                + (", except the ports the settings open." if policy.local else ".")
            )
        )
    if signalled:
        sentences.append(
            "The sandbox does not let a command signal a process it did not start: stop a "
            "background command with kill_shell."
        )
    if not sentences:
        if not vague:
            return None
        sentences.append(
            "This may be the sandbox: a command can write only in the project folder and the "
            "temp folders, cannot read where credentials are kept, and "
            + policy.network.describe().replace("the network", "its network")
            + "."
        )
    if policy.allow_unsandboxed:
        sentences.append(
            f"If the command has to do this, run it again with {ESCAPE}: the person is asked "
            "first. Otherwise do it another way."
        )
    else:
        sentences.append(
            "Running outside the sandbox is turned off in the settings, so do it another way "
            "or tell the person what was blocked."
        )
    return "[sandbox] " + " ".join(sentences)


# ----------------------------------------------------------------- runtime --


class Sandbox:
    """The sandbox of one session: its policy, whether it is on, and its proxy.

    Args:
        policy: What the settings say.
        extra_write: More folders a command may write, known to the engine
            and not to the settings (a session's own scratch folder).
    """

    def __init__(self, policy: Policy, *, extra_write: Iterable[Path] = ()) -> None:
        self._policy = policy
        self._extra = tuple(extra_write)
        self._on = policy.enabled
        self._proxy: netproxy.Proxy | None = None
        self._lock = threading.Lock()

    @property
    def policy(self) -> Policy:
        return self._policy

    def replace(self, policy: Policy) -> None:
        """Go on under ``policy``: the settings changed."""
        with self._lock:
            self._policy = policy
            self._on = policy.enabled
            self._stop_proxy()

    @property
    def how(self) -> str | None:
        """The sandbox of this machine, or ``None`` when it has none to use."""
        return check().how

    @property
    def on(self) -> bool:
        """Whether commands are run in the sandbox now."""
        return self._on and self.how is not None

    @property
    def wanted(self) -> bool:
        """Whether the sandbox is meant to be on, whether or not this machine has one."""
        return self._on

    def switch(self, on: bool) -> str | None:
        """Turn the sandbox on or off. Returns why not, when it cannot be turned on."""
        if on:
            found = check()
            if found.how is None:
                return found.reason
        with self._lock:
            self._on = on
            if not on:
                self._stop_proxy()
        return None

    def is_excluded(self, command: str) -> bool:
        return self._policy.is_excluded(command)

    def confines(self, command: str) -> bool:
        """Whether ``command`` would run in the sandbox if started now."""
        return self.on and not self.is_excluded(command)

    def _stop_proxy(self) -> None:
        proxy, self._proxy = self._proxy, None
        if proxy is not None:
            proxy.stop()

    def _proxy_for(self, how: str) -> netproxy.Proxy | None:
        """The proxy commands go through, started when the policy has a list of hosts."""
        network = self._policy.network
        if network.mode != "hosts":
            return None
        with self._lock:
            proxy = self._proxy
            if proxy is not None and proxy.running and proxy.allow == network.hosts:
                return proxy
            self._stop_proxy()
            unix_path = None
            if how == LINUX:
                unix_path = self._policy.home / "sandbox" / f"proxy-{os.getpid()}.sock"
            proxy = netproxy.Proxy(network.hosts, unix_path=unix_path)
            proxy.start()
            self._proxy = proxy
            return proxy

    def wrap(self, command: str, root: Path, *, cwd: Path | None = None) -> Wrapped | None:
        """``command`` ready to run in the sandbox, or ``None`` when it runs as it is.

        Raises:
            SandboxError: The sandbox is meant to be on and cannot be used. The
                command must not run outside it by accident.
        """
        if not self._on:
            return None
        found = check()
        if found.how is None:
            raise SandboxError(
                f"The sandbox is on in the settings and cannot be used: {found.reason}. "
                "Nothing was run."
            )
        if self.is_excluded(command):
            return None
        if found.how == LINUX:
            sweep(self._policy.home)
        layout = self._policy.layout(root, extra_write=self._extra)
        try:
            proxy = self._proxy_for(found.how)
        except OSError as exc:
            raise SandboxError(f"{exc}. Nothing was run.") from exc
        return wrap(
            command, self._policy, layout, how=found.how, cwd=cwd or layout.root, proxy=proxy
        )

    def explain(self, output: str, wrapped: Wrapped, *, exit_code: int | None) -> str | None:
        """What the sandbox stopped in a command that failed, or ``None``."""
        proxy = self._proxy
        refused = proxy.refused_since(wrapped.at) if proxy is not None else []
        return explain(output, wrapped, self._policy, exit_code=exit_code, refused=refused)

    def describe(self, root: Path) -> str:
        """The state of the sandbox for a person: for ``/sandbox`` and ``/status``."""
        found = check()
        if not self._on:
            if found.how is None:
                return f"The sandbox is off. It could not be turned on here: {found.reason}."
            return (
                f"The sandbox is off: commands run on your machine as they are. "
                f"Turned on, they would run in {found.how}."
            )
        if found.how is None:
            return (
                f"The sandbox is on in the settings and cannot be used: {found.reason}. "
                "No command runs until it is turned off or that is fixed."
            )
        return "The sandbox is on. " + self._policy.describe(root, found.how)

    def status(self) -> dict[str, Any]:
        """The state as data, for the client."""
        found = check()
        return {
            "on": self._on and found.how is not None,
            "wanted": self._on,
            "how": found.how,
            "reason": found.reason,
            "network": self._policy.network.mode,
            "hosts": list(self._policy.network.hosts),
        }

    def close(self) -> None:
        """Stop the proxy. The sandbox can be used again afterwards."""
        with self._lock:
            self._stop_proxy()
        if sys.platform.startswith("linux"):
            sweep(self._policy.home)
