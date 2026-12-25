# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The policy: what the settings ask of the sandbox, and the layout of folders that follows
from it for one project.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from locus_code.engine import mcpservers, netproxy, shellguard
from locus_code.engine.sandbox.base import (
    DENY_READ,
    DENY_READ_FILES,
    DENY_READ_NAMED,
    GIT_PROTECTED,
    GIT_WORKTREE_PROTECTED,
    LINUX,
    MAX_GIT_FOLDERS,
    PROJECT_PROTECTED,
    READ_FIRST,
    RUN_BY_THEMSELVES,
    RUN_BY_THEMSELVES_FOLDERS,
    WORKTREES,
)
from locus_code.engine.sandbox.paths import (
    _folder,
    _git_folders,
    _git_held,
    _git_once,
    _git_open,
    _git_rest,
    _hooks_path,
    _inner_git_folders,
    _is_file,
    _listed,
    _pointers,
    _real,
    _sentence,
    _short,
    _spelled,
    _temp_folders,
    _unique,
    _within,
    _worktree_held,
    _worktree_pinned,
)
from locus_code.engine.settings import home as locus_home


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


#: Why a write is refused, in words.
_FILES = "it is one of the files the sandbox never lets a command change"


_HOLDS = "it holds files the sandbox never lets a command change"


_GIT = (
    "it is in a git folder, where a command writes only what git itself keeps there "
    "(its objects, refs and index), or it is a .git the sandbox does not let a command make"
)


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
    #: The git folders the project is kept in, and those of its submodules.
    #: In each, a command writes git's own store and state and nothing else.
    git: tuple[Path, ...] = ()
    #: Folders the settings open although they lie in a git folder.
    reopened: tuple[Path, ...] = ()
    #: The temp folders among :attr:`writable`.
    temp: tuple[Path, ...] = ()
    #: Of :attr:`never`, what the sandbox itself names, each with what it is
    #: when it is there: ``"file"``, ``"folder"``, or ``"first"`` for a file
    #: a login reads in place of another. Linux, which can only hold what
    #: exists, reads from this what to put where nothing is yet.
    named: tuple[tuple[Path, str], ...] = ()

    def _git_rests(self, target: Path) -> list[str]:
        """For each git folder ``target`` is in, the path from that folder to it."""
        rests = [
            "" if target == folder else target.relative_to(folder).as_posix()
            for folder in self.git
            if _within(target, folder)
        ]
        if _within(target, self.root):
            rests += _git_rest(target.relative_to(self.root).parts)
        return rests

    def in_git(self, path: Path) -> bool:
        """Whether ``path`` is a git folder or lies in one."""
        return bool(self._git_rests(_real(path)))

    def blocks_write(self, path: Path) -> str | None:
        """Why a command cannot write ``path``, or ``None`` when it can."""
        target = _real(path)
        inside = target.relative_to(self.root).parts if _within(target, self.root) else ()
        rests = self._git_rests(target)
        if (
            any(_within(target, shut) for shut in self.protected)
            or any(_git_held(rest) for rest in rests)
            or _worktree_held(inside)
        ):
            return _FILES
        if any(target == pin for pin in self.pinned) or _worktree_pinned(inside):
            return _HOLDS
        if rests and not any(_within(target, open_) for open_ in self.reopened):
            # What is made once is not written again, under any spelling.
            if any(_git_once(rest) for rest in rests):
                if os.path.lexists(target):
                    return _GIT
            elif not any(_git_open(rest) for rest in rests):
                return _GIT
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
        temp = _temp_folders()
        writable = [root, *temp]
        writable += extra
        writable += [self._path(text, root) for text in self.allow_write]
        # A worktree's git folder is outside it, and so is the git folder of
        # a project opened in one of its subfolders. A commit writes there.
        writable += [folder for folder in git if not _within(folder, root)]

        unreadable = [self.user_home / name for name in DENY_READ]
        unreadable.append(self.home / "credentials.json")
        # The sign-ins to MCP servers: for the engine, not for a command.
        unreadable.append(self.home / mcpservers.TOKENS)
        unreadable += [self._path(text, root) for text in self.deny_read]
        unreadable = [_real(path) for path in unreadable]
        readable = [self._path(text, root) for text in self.allow_read]

        never = [self.home, *unreadable]
        never += [_real(self.user_home / name) for name in RUN_BY_THEMSELVES]
        never.append(_real(Path(sys.prefix)))
        # One of those names that is a link is held where it is as well:
        # taking the link away would leave the name free for another file.
        never += [_spelled(self.user_home / name) for name in (*DENY_READ, *RUN_BY_THEMSELVES)]
        named = [(self.home, "folder"), *_named(self.user_home)]
        # A project that lies inside one of those is still the project, and
        # so is a folder the engine or the settings chose there.
        chosen = [root, *extra, *(self._path(text, root) for text in self.allow_write)]
        kept = [path for path in chosen if any(_within(path, shut) for shut in never)]
        if any(_within(root, shut) for shut in unreadable):
            readable.append(root)

        protected, pinned, known = _held_in(root, git)
        # The sandbox's own notes: what it put in place, the mounts of a
        # command about to start. Closed also when Locus Code's folder is
        # the project.
        protected.append(self.home / "sandbox")
        # A folder the settings or the engine chose inside a git folder is
        # written as it was asked for, short of the files above.
        asked = [*extra, *(self._path(text, root) for text in self.allow_write)]
        reopened = [
            path
            for path in asked
            if any(_within(path, folder) for folder in known)
            or (_within(path, root) and _git_rest(path.relative_to(root).parts))
        ]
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
            # A name that is a link is held where it is, and so is what it
            # leads to.
            protected=_unique(held for path in protected for held in (_spelled(path), _real(path))),
            pinned=_unique([*pinned, *above]),
            unreadable=_unique(unreadable),
            readable=_unique(readable),
            git=_unique(known),
            reopened=_unique(reopened),
            temp=_unique(temp),
            named=tuple(dict(named).items()),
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
            "In a git folder they write what git itself keeps there (objects, refs, the "
            "index) and nothing else: not .git/hooks, .git/config or the files that name "
            "another folder for them. They cannot make a .git further down in the project."
        )
        lines.append(
            "They cannot change .locus/settings.json, here or in a worktree of the project, "
            "and cannot read where credentials are kept ("
            + _listed(f"~/{name}" for name in DENY_READ_NAMED)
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
                "On Linux the sandbox is made of mounts, which hold what is there when a "
                "command starts. A git folder stays open apart from the files named above, "
                "a commondir or gitdir file that appears in one is taken away when the "
                "command ends, and a command can still make a .git of its own further "
                "down in the project. Its hooks run only if git is used in that folder "
                "outside the sandbox. A temp folder that holds more than is searched for "
                "sockets and hidden one by one is given to a command empty."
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


def _named(user_home: Path) -> list[tuple[Path, str]]:
    """The never-written places under ``user_home``, each with what it is when it is there.

    ``"file"``, ``"folder"``, or ``"first"`` for a file a login reads in
    place of another. Apart from those another system keeps (a Mac's
    Library).
    """
    here = [(name, "file" if name in DENY_READ_FILES else "folder") for name in DENY_READ]
    for name in RUN_BY_THEMSELVES:
        folder = name in RUN_BY_THEMSELVES_FOLDERS
        here.append((name, "first" if name in READ_FIRST else "folder" if folder else "file"))
    return [
        (_real(user_home / name), kind)
        for name, kind in here
        if sys.platform == "darwin" or not name.startswith("Library/")
    ]


def _held_in(root: Path, git: Sequence[Path]) -> tuple[list[Path], list[Path], list[Path]]:
    """What is protected and what is held in place in the project ``root``.

    Returns the protected paths, the folders held in place, and every git
    folder that was found: those of ``git`` and the ones inside them.
    """
    protected = [root / name for name in PROJECT_PROTECTED]
    pinned = [root / ".locus"]
    known = list(git)
    for folder in git:
        # The folder git keeps for one worktree holds no store of its own.
        shared = folder.parent.name != "worktrees"
        protected += [folder / name for name in GIT_PROTECTED if shared or "/" not in name]
        hooks = _hooks_path(folder, root)
        if hooks is not None:
            protected.append(hooks)
        pinned += [folder, folder / "info"] if shared else [folder]
        # Inside it, the git folders of its submodules and its worktrees:
        # git follows the same files there.
        worktrees, modules, complete = _inner_git_folders(folder)
        for inner in modules:
            protected += [inner / name for name in GIT_PROTECTED]
            pinned += [inner, inner / "info"]
            known.append(inner)
        for inner in worktrees:
            protected += [inner / name for name in GIT_WORKTREE_PROTECTED]
            pinned.append(inner)
        if not complete:
            # More of them than are looked for: closed as a whole.
            protected += [folder / "modules", folder / "worktrees"]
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
    protected += _pointers(root)
    # The worktrees the engine made of this project. A session that moves
    # into one reads the settings there, so they are held like the
    # project's own.
    held = root / WORKTREES
    try:
        there = sorted(entry for entry in held.iterdir() if entry.is_dir())
    except OSError:
        there = []
    for worktree in there[:MAX_GIT_FOLDERS]:
        protected += [worktree / name for name in PROJECT_PROTECTED]
        pinned += [worktree / ".locus", worktree]
        if _is_file(worktree / ".git"):
            protected.append(worktree / ".git")
    if _folder(held):
        # Also with no worktree in it yet: Linux closes it to a new one.
        pinned.append(held)
    return protected, pinned, known
