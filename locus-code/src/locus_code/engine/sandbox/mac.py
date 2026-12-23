# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""macOS: the profile ``sandbox-exec`` is given."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from locus_code.engine.sandbox.base import (
    GIT_PROTECTED,
    MAC_DEVICES,
    MAC_NAME_SERVICE,
    MAC_SERVICES,
    MAC_UNCONFINED,
)
from locus_code.engine.sandbox.paths import _there
from locus_code.engine.sandbox.policy import Layout, Policy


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
