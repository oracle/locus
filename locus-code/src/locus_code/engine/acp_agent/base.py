# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The protocol version this agent speaks, and its limits."""

from __future__ import annotations

import logging
from importlib import metadata

#: Sessions in one answer to ``session/list``; the rest follow by cursor.
LIST_PAGE = 200


#: How long the client gets to hand over what the person typed while the agent worked.
TYPED_SECONDS = 10.0


#: The longest line read from standard input, as the protocol library sets it.
STDIO_LIMIT_BYTES = 50 * 1024 * 1024


log = logging.getLogger("locus_code.acp")


PROTOCOL_VERSION = 1


def _sdk_version() -> str:
    try:
        return metadata.version("locus-sdk")
    except metadata.PackageNotFoundError:
        return "unknown"
