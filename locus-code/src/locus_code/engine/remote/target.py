# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Where a remote workspace is: the address a run names, read and checked.

Two kinds of place are reached:

``ssh://[user@]host[:port]/absolute/folder``
    A folder on a host that runs ``sshd``. ``?identity=<file>`` names a
    private key file, ``?hostkey=<type> <base64>`` pins the host's key.

``openshell://[gateway]/[workspace/]sandbox``
    An NVIDIA OpenShell sandbox. ``gateway`` is a gateway as the ``openshell``
    program knows it by name, and the active one when left out; the sign-in
    to it is that program's. Written ``host:port`` it is a gateway reached at
    that address with no sign-in. ``?create`` makes the sandbox when there is none
    of that name, from ``?image=<image>`` when one is named; ``?root=<folder>``
    is the folder inside it, ``/sandbox`` when left out.
"""

from __future__ import annotations

import os
import posixpath
from dataclasses import dataclass
from urllib.parse import SplitResult, parse_qsl, unquote, urlsplit

from locus_code.engine import models

#: The variable ``--workspace`` sets, read where the engine starts.
ENV = "LOCUS_CODE_WORKSPACE"

SSH = "ssh"
OPENSHELL = "openshell"

#: The folder an OpenShell sandbox keeps its work in.
SANDBOX_ROOT = "/sandbox"

#: What may follow ``?`` in the address, by kind.
_OPTIONS = {SSH: ("identity", "hostkey"), OPENSHELL: ("create", "image", "root")}

_FORMS = {
    SSH: "ssh://[user@]host[:port]/absolute/folder",
    OPENSHELL: "openshell://[gateway]/[workspace/]sandbox",
}


class WorkspaceError(models.ModelError):
    """A workspace that cannot be used. The message is for the person.

    It is raised where a session is put together, as a model that cannot be
    built is, and so it is said wherever a session that cannot start is.
    """


@dataclass(frozen=True)
class Target:
    """A folder somewhere else: on a host reached over SSH, or in an OpenShell sandbox."""

    kind: str
    #: The host; for OpenShell the gateway, by name or as ``host:port``, empty for the active one.
    host: str
    #: The folder the tools act in: absolute, in the place's own file system.
    path: str
    user: str = ""
    port: int = 22
    #: A private key file on this machine; the SSH agent and ``~/.ssh`` when empty.
    identity: str = ""
    #: The host's public key, ``<type> <base64>``, when it is pinned in the address.
    hostkey: str = ""
    #: The OpenShell sandbox and the OpenShell workspace it belongs to.
    sandbox: str = ""
    group: str = "default"
    #: Make the sandbox when there is none of that name, from this image when one is named.
    create: bool = False
    image: str = ""

    @property
    def place(self) -> str:
        """The machine or the sandbox, in a few words: ``build-box``, ``the sandbox dev``."""
        return self.host if self.kind == SSH else f"the sandbox {self.sandbox}"

    @property
    def shown(self) -> str:
        """The address as a person reads it: who, where, which folder. No key in it."""
        if self.kind == OPENSHELL:
            group = "" if self.group == "default" else f"{self.group}/"
            return f"openshell://{self.host}/{group}{self.sandbox}"
        who = f"{self.user}@" if self.user else ""
        port = f":{self.port}" if self.port != 22 else ""
        return f"ssh://{who}{self.host}{port}{self.path}"


def _options(parts: SplitResult) -> dict[str, str]:
    options = dict(parse_qsl(parts.query, keep_blank_values=True))
    allowed = _OPTIONS[parts.scheme]
    unknown = sorted(set(options) - set(allowed))
    if unknown:
        raise WorkspaceError(
            f"{', '.join(unknown)} is not an option of {_FORMS[parts.scheme]}. "
            f"The options are {', '.join(allowed)}."
        )
    return options


def _ssh(text: str, parts: SplitResult) -> Target:
    form = _FORMS[SSH]
    try:
        port = parts.port or 22
    except ValueError as exc:
        raise WorkspaceError(f"{text!r} is not a workspace ({exc}). Write it as {form}.") from None
    if not parts.hostname:
        raise WorkspaceError(f"{text!r} names no host. Write it as {form}.")
    path = posixpath.normpath(unquote(parts.path)) if parts.path else ""
    if not path.startswith("/") or path == "/":
        raise WorkspaceError(
            f"{text!r} names no folder on the host. Write it as {form}: the folder is "
            "absolute, and not the whole file system."
        )
    options = _options(parts)
    return Target(
        kind=SSH,
        host=parts.hostname,
        path=path,
        user=unquote(parts.username or ""),
        port=port,
        identity=options.get("identity", ""),
        hostkey=options.get("hostkey", ""),
    )


def _openshell(text: str, parts: SplitResult) -> Target:
    form = _FORMS[OPENSHELL]
    names = [unquote(name) for name in parts.path.split("/") if name]
    if not 1 <= len(names) <= 2 or parts.username is not None:
        raise WorkspaceError(
            f"{text!r} names no sandbox. Write it as {form}: the gateway by the name the "
            "openshell program knows it by (none for the active one), then the sandbox."
        )
    options = _options(parts)
    root = posixpath.normpath(options.get("root") or SANDBOX_ROOT)
    if not root.startswith("/") or root == "/":
        raise WorkspaceError(
            f"root={options.get('root')} is not a folder inside the sandbox: it is absolute, "
            "and not the whole file system."
        )
    if options.get("image") and "create" not in options:
        raise WorkspaceError("image= says what a new sandbox is made from: it goes with ?create.")
    return Target(
        kind=OPENSHELL,
        host=parts.netloc,
        path=root,
        sandbox=names[-1],
        group=names[0] if len(names) == 2 else "default",
        create="create" in options,
        image=options.get("image", ""),
    )


def parse(address: str) -> Target:
    """The workspace ``address`` names. :class:`WorkspaceError` says what is wrong with it."""
    text = address.strip()
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise WorkspaceError(f"{text!r} is not a workspace ({exc}).") from None
    if parts.scheme not in _FORMS:
        raise WorkspaceError(
            f"{text!r} is not a workspace this version reaches. Write it as "
            f"{_FORMS[SSH]} or {_FORMS[OPENSHELL]}."
        )
    if parts.password is not None:
        raise WorkspaceError(
            "A password is not taken in the address of a workspace, and none is asked for: "
            "sign in to a host with a key (the SSH agent, or ?identity=<file>), and to an "
            "OpenShell gateway with the openshell program."
        )
    return _ssh(text, parts) if parts.scheme == SSH else _openshell(text, parts)


def named() -> str:
    """The workspace this run was started for, as written; ``""`` for this machine."""
    return (os.environ.get(ENV) or "").strip()
