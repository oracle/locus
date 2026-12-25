# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Transport rules the server-backed vector stores share.

Three questions come up in every store that talks to a server, and each
store used to answer them on its own:

* Is the connection encrypted when the caller did not say?
  (:func:`tls_by_default`)
* Is a credential about to cross the network in clear?
  (:func:`warn_cleartext_credentials`)
* Can this address be shown in a ``repr`` or a log line?
  (:func:`redact_url`)

Keeping the answers here keeps them the same in every store.
"""

from __future__ import annotations

import ipaddress
import warnings
from collections.abc import Sequence
from urllib.parse import urlsplit, urlunsplit

from locus.core.warnings import LocusWarning


__all__ = [
    "host_of",
    "is_loopback",
    "redact_url",
    "tls_by_default",
    "warn_cleartext_credentials",
]

#: ``(store, target)`` pairs already warned about, so a process that builds
#: the same store many times is told once.
_warned: set[tuple[str, str]] = set()


def _split(target: str) -> tuple[str, str]:
    """Return ``(scheme, host)`` of ``host``, ``host:port`` or a URL.

    The scheme is empty when the target does not spell one out.
    """
    if "://" in target:
        parts = urlsplit(target)
        return parts.scheme.lower(), parts.hostname or ""
    return "", urlsplit(f"//{target}").hostname or ""


def host_of(target: str) -> str:
    """Host name or address in ``host``, ``host:port`` or a URL."""
    return _split(target)[1]


def is_loopback(target: str) -> bool:
    """True when ``target`` names this machine: ``localhost`` or a loopback address."""
    host = host_of(target).rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def tls_by_default(targets: Sequence[str]) -> bool:
    """Whether to encrypt the connection to ``targets`` when the caller did not say.

    A target that spells out its scheme is taken at its word: ``https://``
    means TLS, and ``http://`` on every target means plain. Otherwise the
    connection is encrypted unless every target is this machine, which is
    what a local development server looks like. A caller who wants plain
    HTTP to another machine has to ask for it.
    """
    schemes = [_split(target)[0] for target in targets]
    if "https" in schemes:
        return True
    if targets and all(scheme == "http" for scheme in schemes):
        return False
    return not all(is_loopback(target) for target in targets)


def warn_cleartext_credentials(store: str, targets: Sequence[str]) -> None:
    """Warn once when ``store`` would send a credential to ``targets`` without TLS.

    Call this only when a credential is configured and the connection is
    plain. A target on this machine is not warned about: nothing leaves it.
    The message names the store and the host, never the credential.
    """
    for target in targets:
        if is_loopback(target):
            continue
        host = host_of(target)
        if (store, host) in _warned:
            continue
        _warned.add((store, host))
        warnings.warn(
            f"{store} is configured with credentials for {host!r} without TLS, so they "
            "travel in clear. Turn TLS on for this store, or keep plain connections "
            "to this machine.",
            LocusWarning,
            stacklevel=3,
        )


def redact_url(url: str) -> str:
    """``url`` with its ``user:password@`` part and its query string masked, safe to show.

    Both are places a credential can sit. Text that is not a URL (a file
    path, a bare host) is returned unchanged.
    """
    if "://" not in url:
        return url
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        # Not parseable, so there is no telling where a credential sits.
        return f"{url.split('://', 1)[0]}://***"
    has_userinfo = parts.username is not None or parts.password is not None
    if not has_userinfo and not parts.query:
        return url
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = ("***@" if has_userinfo else "") + host + (f":{port}" if port is not None else "")
    query = "***" if parts.query else ""
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
