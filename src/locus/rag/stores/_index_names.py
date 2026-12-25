# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The name of one search index.

OpenSearch and Elasticsearch do not read the ``index`` of a request as a
plain name. It is a target expression: a wildcard, a comma-separated list,
a reserved name or a ``cluster:index`` pair makes one request cover other
indices than the one intended, and that includes the request that clears a
store.

A vector store works on exactly one index, so its name has to be one the
server itself would accept for an index. The check follows the servers'
naming rules, which exclude every character the target syntax gives a
meaning to.
"""

from __future__ import annotations


__all__ = ["checked_index_name"]

# Characters an index name may not contain. Whitespace is refused as well.
_FORBIDDEN_CHARACTERS = frozenset('\\/*?"<>|,#:')
# An index name may not start with one of these.
_FORBIDDEN_FIRST_CHARACTERS = frozenset("-_+")
_MAX_BYTES = 255


def checked_index_name(name: str, *, setting: str = "index_name") -> str:
    """Return ``name`` if it names exactly one index.

    Raises:
        TypeError: ``name`` is not a string.
        ValueError: ``name`` is empty, ``.`` or ``..``, starts with ``-``,
            ``_`` or ``+``, contains whitespace or one of
            ``\\ / * ? " < > | , # :``, or is longer than 255 bytes.
    """
    if not isinstance(name, str):
        raise TypeError(f"{setting} must be a string, got {type(name).__name__}")
    is_one_index = (
        name not in {"", ".", ".."}
        and name[0] not in _FORBIDDEN_FIRST_CHARACTERS
        and not any(char in _FORBIDDEN_CHARACTERS or char.isspace() for char in name)
        and len(name.encode("utf-8")) <= _MAX_BYTES
    )
    if not is_one_index:
        raise ValueError(
            f"{setting} must be the name of one index, got {name!r}. A name may not be "
            "empty, '.' or '..', start with '-', '_' or '+', contain whitespace or any of "
            '\\ / * ? " < > | , # :, or be longer than 255 bytes.'
        )
    return name
