# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Why a command failed inside the sandbox, in words for the person and for the model."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path

from locus_code.engine import netproxy
from locus_code.engine.sandbox.base import ESCAPE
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
