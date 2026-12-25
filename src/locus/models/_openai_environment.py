# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which endpoint receives what the OpenAI environment says about the account.

Every time it is built, the ``openai`` client reads ``OPENAI_ORG_ID`` and
``OPENAI_PROJECT_ID``, and recent releases also read the headers listed in
``OPENAI_CUSTOM_HEADERS``. It sends them with every request, whatever
endpoint it is pointed at.

Locus builds that client for many endpoints that are not OpenAI's: every
OpenAI-compatible provider, the OCI transport, a gateway named with
``base_url=``. The values describe an OpenAI account, so the rule is:

- they go to the endpoint the OpenAI environment itself describes, which is
  ``OPENAI_BASE_URL`` when set and OpenAI's API otherwise;
- any other endpoint receives none of them, unless the caller passes the
  value explicitly (``organization=`` or ``default_headers=``).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit


if TYPE_CHECKING:
    from types import ModuleType


__all__ = ["account_headers", "is_account_endpoint", "withheld_headers"]

#: OpenAI's own API host. Regional hosts are subdomains of it.
OPENAI_API_HOST = "api.openai.com"

# Header names the client fills from ``OPENAI_ORG_ID`` and ``OPENAI_PROJECT_ID``.
_ORGANIZATION_HEADER = "OpenAI-Organization"
_PROJECT_HEADER = "OpenAI-Project"


def is_account_endpoint(base_url: str | None) -> bool:
    """True when ``base_url`` is the endpoint the OpenAI environment describes.

    That is: no ``base_url`` at all (the client then uses ``OPENAI_BASE_URL``
    or OpenAI's API), the very URL ``OPENAI_BASE_URL`` names, or a host of
    OpenAI's API.
    """
    if base_url is None:
        return True
    named = os.environ.get("OPENAI_BASE_URL")
    if named and named.rstrip("/") == base_url.rstrip("/"):
        return True
    try:
        host = urlsplit(base_url).hostname
    except ValueError:
        return False
    return host is not None and (host == OPENAI_API_HOST or host.endswith(f".{OPENAI_API_HOST}"))


def _environment_header_names() -> list[str]:
    """Names of the headers ``OPENAI_CUSTOM_HEADERS`` lists, one ``Name: value`` per line."""
    lines = os.environ.get("OPENAI_CUSTOM_HEADERS", "").split("\n")
    names = [line.partition(":")[0].strip() for line in lines if ":" in line]
    return [name for name in names if name]


def withheld_headers(sdk: ModuleType, *, organization: str | None = None) -> dict[str, Any]:
    """Headers that tell the client not to send what it read from the environment.

    Each value is the ``openai`` package's ``Omit`` marker, which drops a
    default header. An ``organization`` the caller passed explicitly is the
    caller's choice, so its header is not withheld.
    """
    names = [_PROJECT_HEADER, *_environment_header_names()]
    if organization is None:
        names.append(_ORGANIZATION_HEADER)
    return {name: sdk.Omit() for name in names}


def account_headers(
    sdk: ModuleType,
    base_url: str | None,
    *,
    organization: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> Mapping[str, Any] | None:
    """The ``default_headers`` for an ``openai`` client pointed at ``base_url``.

    For the endpoint the OpenAI environment describes, ``headers`` unchanged.
    For any other endpoint, ``headers`` plus a marker that withholds each
    value the client would have read from the environment. A header the
    caller set under the same name wins over the marker.
    """
    if is_account_endpoint(base_url):
        return headers
    return {**withheld_headers(sdk, organization=organization), **(headers or {})}
