# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a backend's ``repr`` may show of a connection setting.

A ``repr`` ends up in logs, tracebacks and debug output, so it never
shows a credential. A password given as its own setting is a
``SecretStr``; these helpers cover the other place one can sit, inside a
connection URL or DSN. They change only what is printed: the setting
itself keeps the value the driver needs.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any


if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator


__all__ = [
    "MASK",
    "oracle_dsn_without_credentials",
    "repr_args_without_credentials",
    "url_without_credentials",
]

#: What stands in for a credential.
MASK = "***"

#: The user-information part of a URL (``scheme://user:password@host``), or
#: of a bare ``user:password@host:port``. It ends at the last ``@`` before
#: the path, so a password that itself holds an ``@`` is covered whole.
_USER_INFO = re.compile(r"^(?P<scheme>[A-Za-z][A-Za-z0-9+.\-]*://)?[^/?#\s]*@")
#: A password given as a parameter: ``?password=...`` in a URL, or a
#: ``password=...`` word of a keyword DSN.
_PASSWORD_PARAMETER = re.compile(r"(?i)\b(password|passwd|pwd)(\s*=\s*)('[^']*'|[^&;\s]*)")


def url_without_credentials(value: str) -> str:
    """``value`` with the user information and any password parameter masked."""
    masked = _USER_INFO.sub(lambda found: f"{found.group('scheme') or ''}{MASK}@", value, count=1)
    return _PASSWORD_PARAMETER.sub(lambda found: f"{found.group(1)}{found.group(2)}{MASK}", masked)


def oracle_dsn_without_credentials(dsn: str) -> str:
    """An Oracle DSN without the credentials written in front of it.

    The driver reads credentials from the part of a DSN before its last
    ``@`` (``user/password@connect_string``); that part is masked and
    the connect string kept. A connect descriptor, which starts with
    ``(``, has no such part and is returned as it is.
    """
    if dsn.lstrip().startswith("("):
        return dsn
    _, at_sign, connect_string = dsn.rpartition("@")
    if not at_sign:
        return dsn
    return f"{MASK}@{connect_string}"


def _masked(value: Any) -> Any:
    if isinstance(value, str):
        return url_without_credentials(value)
    if isinstance(value, list):
        return [_masked(item) for item in value]
    return value


def repr_args_without_credentials(
    args: Iterable[tuple[str | None, Any]], fields: Collection[str]
) -> Iterator[tuple[str | None, Any]]:
    """A pydantic model's ``__repr_args__`` with the URLs in ``fields`` masked.

    For a config's ``__repr_args__``: ``repr`` and ``str`` of the model,
    and of whatever prints the model, then show each named field (a URL,
    a DSN or a list of them) without its credentials.
    """
    for name, value in args:
        yield name, _masked(value) if name in fields else value
