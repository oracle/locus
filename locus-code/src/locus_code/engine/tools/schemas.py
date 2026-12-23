# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Tool schemas made portable: every ``$ref`` written out in place, for a provider that follows
none.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


_DEFINITIONS = ("$defs", "definitions")


_NAMED_SCHEMAS = ("properties", "patternProperties")


_LITERALS = ("default", "const", "enum", "examples")


def inline_refs(schema: Any) -> Any:
    """A JSON Schema with each local ``$ref`` replaced by the schema it names.

    A tool whose argument is a nested model describes it with ``$defs`` and
    ``$ref``. Some model APIs refuse both in a function declaration, and the
    whole request fails with them. A reference that names nothing, or that
    names itself, becomes a plain object.
    """
    return _inline(schema, {}, ())


def _inline(schema: Any, known: dict[str, Any], open_refs: tuple[str, ...]) -> Any:
    if isinstance(schema, list):
        return [_inline(item, known, open_refs) for item in schema]
    if not isinstance(schema, dict):
        return schema
    scope = dict(known)
    for key in _DEFINITIONS:
        found = schema.get(key)
        if isinstance(found, dict):
            scope.update({f"#/{key}/{name}": body for name, body in found.items()})
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "$ref" or key in _DEFINITIONS:
            continue
        if key in _LITERALS:
            out[key] = value
        elif key in _NAMED_SCHEMAS and isinstance(value, dict):
            out[key] = {name: _inline(body, scope, open_refs) for name, body in value.items()}
        else:
            out[key] = _inline(value, scope, open_refs)
    ref = schema.get("$ref")
    if isinstance(ref, str):
        target = scope.get(ref)
        if target is None or ref in open_refs:
            named: Any = {"type": "object"}
        else:
            named = _inline(target, scope, (*open_refs, ref))
        out = {**named, **out} if isinstance(named, dict) else out
    return out


def make_portable(tools: list[Tool]) -> None:
    """Rewrite, in place, the argument schema of each tool that uses ``$ref``."""
    for item in tools:
        parameters = getattr(item, "parameters", None)
        if isinstance(parameters, dict) and _has_ref(parameters):
            item.parameters = inline_refs(parameters)


def _has_ref(schema: Any) -> bool:
    if isinstance(schema, dict):
        return "$ref" in schema or any(_has_ref(value) for value in schema.values())
    if isinstance(schema, list):
        return any(_has_ref(item) for item in schema)
    return False
