# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""macOS: the profile ``sandbox-exec`` is given."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import (
    GIT_NEVER_EMPTY,
    GIT_PROTECTED,
    MAC_DEVICES,
    MAC_NAME_SERVICE,
    MAC_SERVICES,
    PROJECT_PROTECTED,
    WORKTREES,
)
from locus_code.engine.sandbox.paths import GIT_ONCE, GIT_OPEN, _there, _within
from locus_code.engine.sandbox.policy import Layout, Policy


def _quoted(path: Path | str) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _any_case(path: Path | str) -> str:
    """A pattern for ``path`` in any mix of upper and lower case.

    The volumes a Mac is installed on do not tell ``.git`` from ``.Git``, and
    a pattern that names one would not hold for the other.
    """
    parts: list[str] = []
    for char in str(path):
        if char.isalpha() and char.isascii():
            parts.append(f"[{char.lower()}{char.upper()}]")
        elif not char.isascii() or char.isalnum() or char in "/_-":
            # Outside ASCII a character is several bytes, and a class holds
            # one: it is written as it is.
            parts.append(char)
        elif char in '"\\' or not char.isprintable():
            # What the profile's own text cannot hold: any one character
            # that is not a separator stands for it.
            parts.append("[^/]")
        elif char == "^":
            parts.append("\\^")
        elif char == "]":
            parts.append("\\]")
        else:
            parts.append(f"[{char}]")
    return "".join(parts)


def _held(paths: Sequence[Path], *, below: bool) -> list[str]:
    """The filters that match ``paths`` (and what is below them), in any case."""
    return [f'(regex #"^{_any_case(path)}{"(/|$)" if below else "$"}")' for path in paths]


def _alternatives(names: Sequence[str]) -> str:
    return "|".join(_any_case(name) for name in names)


def _git_rules(layout: Layout) -> list[str]:
    """A git folder: closed, then open to git's own store and state.

    One pattern finds every ``.git`` in the project by its name, a folder,
    a file or a link, there or not yet. The git folders the project is kept
    in elsewhere (the one a worktree shares) and those of its submodules are
    named one by one.
    """
    root = _any_case(layout.root)
    starts = [f"^{root}/(.*/)?[.][gG][iI][tT]", *(f"^{_any_case(folder)}" for folder in layout.git)]
    shut = " ".join(f'(regex #"{start}(/|$)")' for start in starts)
    open_ = [f'(regex #"{start}/({GIT_OPEN}|{GIT_ONCE})$")' for start in starts]
    open_ += [f"(subpath {_quoted(path)})" for path in layout.reopened]
    # The names of GIT_ONCE again, in any case: the same file under another
    # spelling is not written either.
    made = f"{_any_case('worktrees')}(/[^/]+(/({_alternatives(sorted(GIT_NEVER_EMPTY))}))?)?"
    once = " ".join(f'(regex #"{start}/{made}$")' for start in starts)
    return [
        "; A git folder: nothing in it is written, and no .git is made,",
        "; moved or removed in the project,",
        f"(deny file-write* {shut})",
        "; except what git itself keeps there: its store, its index, its lock",
        "; files, and the folder it makes for a new worktree.",
        f"(allow file-write* {' '.join(open_)})",
        "; That folder is made once: what names the folder a worktree shares",
        "; is not rewritten or removed afterwards.",
        f"(deny file-write-data file-write-unlink {once})",
    ]


def _beyond_git(paths: Sequence[Path], layout: Layout) -> list[Path]:
    """Those of ``paths`` the rules for a git folder do not already close.

    A git folder is closed apart from git's own store, so what is protected
    inside one needs no rule of its own, unless the settings opened a folder
    there again.
    """
    if layout.reopened:
        return list(paths)
    return [path for path in paths if not any(_within(path, folder) for folder in layout.git)]


def _project_rules(layout: Layout) -> list[str]:
    """What is held in the project by its place alone, whether or not it is there yet."""
    root = _any_case(layout.root)
    any_git = f"^{root}/(.*/)?[.][gG][iI][tT]"
    inside = _alternatives([name for name in GIT_PROTECTED if name not in GIT_NEVER_EMPTY])
    whole = _alternatives(sorted(GIT_NEVER_EMPTY))
    linked = "[wW][oO][rR][kK][tT][rR][eE][eE][sS]/[^/]+/"
    worktrees = f"^{root}/{_any_case(WORKTREES)}"
    settings = _alternatives([Path(name).name for name in PROJECT_PROTECTED])
    folder = _any_case(Path(PROJECT_PROTECTED[0]).parent)
    return [
        "; What git follows or runs, in any git folder in the project.",
        f'(deny file-write* (regex #"{any_git}/(({linked})?({inside})|{whole})(/|$)"))',
        "; The settings of the project's worktrees: read when a session moves there.",
        f'(deny file-write* (regex #"{worktrees}/[^/]+/{folder}/({settings})(/|$)"))',
        "; No worktree, and no settings folder in one, is made, moved or removed.",
        f'(deny file-write-create file-write-unlink (regex #"{worktrees}(/[^/]+(/{folder})?)?$"))',
    ]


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
    devices = " ".join(f"(literal {_quoted(path)})" for path in MAC_DEVICES)
    lines = [
        "(version 1)",
        "(allow default)",
        "; Other programs and the system: only what a command line tool needs.",
        "(deny mach-lookup)",
        f"(allow mach-lookup {services})",
        "; A preference is read and not changed: the system's own service would",
        "; write it, outside the folders a command may write.",
        "(deny user-preference-write)",
        "(deny appleevent-send)",
        "(deny job-creation)",
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "; Writing: nowhere, then the project and the temp folders.",
        '(deny file-write* (subpath "/"))',
        f"(allow file-write* {below(layout.writable)} {devices}",
        '  (regex #"^/dev/fd/[0-9]+$"))',
    ]
    lines += _git_rules(layout)
    if layout.never:
        never = " ".join(_held(layout.never, below=True))
        if layout.kept:
            # The project lies inside one of those, and is still the project.
            kept = f"(require-not (require-any {below(layout.kept)}))"
            never = f"(require-all (require-any {never}) {kept})"
        lines += ["; Never written, wherever they are.", f"(deny file-write* {never})"]
    protected = _beyond_git(layout.protected, layout)
    if protected:
        lines += [
            "; Inside the project, what would run outside the sandbox later.",
            f"(deny file-write* {' '.join(_held(protected, below=True))})",
        ]
    lines += _project_rules(layout)
    pinned = _beyond_git(layout.pinned, layout)
    if pinned:
        # A folder that holds a protected file is not moved away, removed or
        # put there by a rename: each would swap the file without touching it.
        pins = " ".join(_held(pinned, below=False))
        lines.append(f"(deny file-write-unlink {pins})")
        absent = [pin for pin in pinned if not _there(pin)]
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
