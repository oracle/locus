# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Why a command failed inside the sandbox, in words for the person and for the model."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from locus_code.engine import netproxy
from locus_code.engine.sandbox.base import ESCAPE
from locus_code.engine.sandbox.linux import _emptied
from locus_code.engine.sandbox.paths import _listed, _real, _there
from locus_code.engine.sandbox.policy import Policy
from locus_code.engine.sandbox.wrapping import Wrapped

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


def _runs_as_another(path: Path) -> bool:
    """Whether the system starts the program at ``path`` as another user, root mostly.

    The macOS sandbox does not start such a program, and says of it what it
    says of a refused write.
    """
    try:
        mode = path.stat().st_mode
    except OSError:
        return False
    return stat.S_ISREG(mode) and bool(mode & (stat.S_ISUID | stat.S_ISGID))


MAX_NOTED = 3


MAX_SCANNED = 400


@dataclass
class _Signs:
    """What the lines a failed command printed say the sandbox stopped."""

    #: What was blocked, each in words, and the paths that were about.
    found: list[str] = field(default_factory=list)
    seen: set[Path] = field(default_factory=set)
    #: Programs that were not started: the system runs them as another user.
    not_started: list[Path] = field(default_factory=list)
    #: Temp folders the command was given empty, where it missed something.
    emptied: list[Path] = field(default_factory=list)
    signalled: bool = False
    vague: bool = False
    unread: bool = False
    network: bool = False

    def paths(self, line: str, wrapped: Wrapped, policy: Policy, *, denied: bool) -> bool:
        """Note the paths on ``line`` that the sandbox closes; whether there was one."""
        layout = wrapped.layout
        matched = False
        for text in _PATH.findall(line):
            cleaned = text.rstrip(".")
            if cleaned.startswith("~"):
                path = _real(str(policy.user_home) + cleaned[1:])
            else:
                path = _real(cleaned if cleaned.startswith("/") else wrapped.cwd / cleaned)
            if path in self.seen:
                matched = True
                continue
            if layout.blocks_read(path):
                self.seen.add(path)
                matched = True
                self.found.append(f"reading {path} (the sandbox keeps credentials closed)")
                self.unread = True
            elif _emptied(path, layout, wrapped.emptied):
                self.seen.add(path)
                matched = True
                self.emptied += [top for top in wrapped.emptied if top in path.parents]
            elif denied and _runs_as_another(path):
                self.seen.add(path)
                matched = True
                self.not_started.append(path)
            elif denied:
                why = layout.blocks_write(path)
                if why is not None and (_there(path.parent) or _there(path)):
                    self.seen.add(path)
                    matched = True
                    self.found.append(f"writing to {path} ({why})")
        return matched


def _signs(output: str, wrapped: Wrapped, policy: Policy) -> _Signs:
    """Read the last lines of ``output`` for what the sandbox stopped."""
    signs = _Signs()
    closed_network = policy.network.mode != "all"
    for line in output.splitlines()[-MAX_SCANNED:]:
        if closed_network and _NETWORK.search(line):
            signs.network = True
        denied = _DENIED.search(line) is not None
        if not denied and not _UNREAD.search(line):
            continue
        # A shell names itself by its path before what it says: that path is
        # who was refused, not what.
        speaker = _SPEAKER.match(line)
        if speaker is not None and os.access(speaker.group(1), os.X_OK):
            line = line[speaker.end() :]
        matched = signs.paths(line, wrapped, policy, denied=denied)
        if matched or not denied:
            continue
        if _SIGNAL.search(line):
            signs.signalled = True
        elif closed_network and _CONNECTING.search(line):
            signs.network = True
        else:
            signs.vague = True
    return signs


def _blocked(signs: _Signs, hosts: list[str], wrapped: Wrapped, policy: Policy) -> list[str]:
    """What the sandbox blocked, a sentence for each kind of thing."""
    sentences: list[str] = []
    if signs.found:
        more = f", and {len(signs.found) - MAX_NOTED} more" if len(signs.found) > MAX_NOTED else ""
        sentences.append(f"The sandbox blocked {_listed(signs.found[:MAX_NOTED])}{more}.")
        if signs.unread and _GIT_SIGNS.search(wrapped.command):
            sentences.append(
                "Git signs with a key kept there, so a signed commit cannot be made inside "
                "the sandbox. Do not turn signing off to get around it."
            )
    if signs.emptied:
        folders = _listed(list(dict.fromkeys(signs.emptied))[:MAX_NOTED])
        sentences.append(
            f"The sandbox gave this command an empty {folders} of its own: the folder holds "
            "more than the sandbox searches for sockets and hides one by one. Nothing else in "
            "it is shown, and what a command writes there is gone when the command ends. Keep "
            "a file that has to last in the project folder."
        )
    if signs.not_started:
        sentences.append(
            f"The sandbox did not start {_listed(signs.not_started[:MAX_NOTED])}: the system "
            "runs such a program as another user, and no program is let out of the sandbox."
        )
    if hosts:
        names = _listed(hosts[:MAX_NOTED])
        sentences.append(
            f"The sandbox blocked the network: {names} "
            f"{'is' if len(hosts) == 1 else 'are'} not on the allow list (sandbox.network)."
        )
    elif signs.network:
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
    if signs.signalled:
        sentences.append(
            "The sandbox does not let a command signal a process it did not start: stop a "
            "background command with kill_shell."
        )
    return sentences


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
    signs = _signs(output, wrapped, policy)
    sentences = _blocked(signs, hosts, wrapped, policy)
    if not sentences:
        if not signs.vague:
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
