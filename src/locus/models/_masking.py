# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a configuration object shows of itself in ``repr()`` and ``str()``.

A configuration object reaches logs, tracebacks and debugger output without
anyone deciding that it should, so what it prints must be safe to read. The
rule, shared by the model providers and the RAG stores:

- a setting whose name says it holds a credential (``api_key``,
  ``auth_token``, ``http_auth``, ...) prints as ``'***'``;
- a header mapping prints its names, with every value as ``'***'``;
- an address prints without its ``user:password@`` part and without its
  query string, the two places a credential can sit in one.

Only the printed form changes. The object keeps the real values, because the
client it configures needs them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, SecretStr


__all__ = [
    "MASK",
    "MaskedReprModel",
    "is_credential_name",
    "masked",
    "redact_address",
]

#: What is printed in place of a credential.
MASK = "***"

# The last word of a setting's name decides how it is printed.
_CREDENTIAL_WORDS = frozenset(
    {
        "auth",
        "authorization",
        "credential",
        "credentials",
        "key",
        "passphrase",
        "password",
        "secret",
        "token",
    }
)
_ADDRESS_WORDS = frozenset({"dsn", "endpoint", "host", "hosts", "uri", "url"})
_HEADERS_WORD = "headers"


def _last_word(name: str) -> str:
    """Last ``_``- or ``-``-separated word of a setting or header name, lowercased."""
    return name.lower().replace("-", "_").rsplit("_", 1)[-1]


def is_credential_name(name: str) -> bool:
    """True when a setting called ``name`` holds a credential.

    Decided by the last word of the name, so ``api_key`` and ``auth_token``
    count while ``max_tokens`` and ``key_file`` do not.
    """
    return _last_word(name) in _CREDENTIAL_WORDS


def redact_address(address: str) -> str:
    """``address`` with its ``user:password@`` part and its query string masked.

    Handles a URL and a connection string without a scheme
    (``user:password@host``). Text that carries neither part, such as a bare
    host or a file path, is returned unchanged.
    """
    if "://" not in address:
        _userinfo, at, rest = address.rpartition("@")
        return f"{MASK}@{rest}" if at else address
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError:
        # Not parseable, so there is no telling where a credential sits.
        return f"{address.split('://', 1)[0]}://{MASK}"
    has_userinfo = parts.username is not None or parts.password is not None
    if not has_userinfo and not parts.query:
        return address
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = (f"{MASK}@" if has_userinfo else "") + host + (f":{port}" if port is not None else "")
    query = MASK if parts.query else ""
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def masked(name: str | None, value: Any) -> Any:
    """``value`` as the setting called ``name`` may be printed.

    An unset credential (``None`` or empty) is returned as it is, so the
    printed form still tells a set credential from a missing one. A
    :class:`~pydantic.SecretStr` already prints masked. A mapping is walked,
    so a credential nested in a dictionary of driver arguments is masked by
    its own name.
    """
    if name is None or value is None or isinstance(value, SecretStr):
        return value
    word = _last_word(name)
    if word in _CREDENTIAL_WORDS:
        return MASK if value else value
    if word == _HEADERS_WORD and isinstance(value, Mapping):
        return dict.fromkeys(value, MASK)
    if word in _ADDRESS_WORDS:
        if isinstance(value, str):
            return redact_address(value)
        if isinstance(value, list | tuple):
            return [redact_address(item) if isinstance(item, str) else item for item in value]
    if isinstance(value, Mapping):
        return {
            key: masked(key, item) if isinstance(key, str) else item for key, item in value.items()
        }
    return value


class MaskedReprModel(BaseModel):
    """A Pydantic model whose ``repr()`` and ``str()`` show no credential.

    Every printed form Pydantic builds (``repr``, ``str``, rich and devtools
    output) goes through ``__repr_args__``, so masking there covers them all.
    """

    def __repr_args__(self) -> Iterable[tuple[str | None, Any]]:
        """The model's settings as they are printed, each passed through :func:`masked`."""
        for name, value in super().__repr_args__():
            yield name, masked(name, value)
