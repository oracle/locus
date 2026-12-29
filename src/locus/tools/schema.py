# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""JSON Schema generation from Python types - 100% Pydantic."""

from __future__ import annotations

import inspect
import types
from collections import abc
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from pydantic import BaseModel


if TYPE_CHECKING:
    from collections.abc import Callable


#: Annotations a model answers with a JSON array, written bare (``list``) or
#: with an item type (``list[int]``, ``Sequence[str]``).
_ARRAY_TYPES: tuple[Any, ...] = (
    list,
    set,
    frozenset,
    abc.Sequence,
    abc.MutableSequence,
    abc.Set,
    abc.MutableSet,
)

#: Annotations a model answers with a JSON object, written bare (``dict``) or
#: with key and value types (``dict[str, int]``, ``Mapping[str, Any]``).
_OBJECT_TYPES: tuple[Any, ...] = (dict, abc.Mapping, abc.MutableMapping)

#: The two spellings of a union: ``Union[X, Y]`` and ``X | Y``.
_UNION_TYPES: tuple[Any, ...] = (Union, types.UnionType)


def _is_one_of(kind: Any, known: tuple[Any, ...]) -> bool:
    return any(kind is candidate for candidate in known)


def _array_of(item: Any) -> dict[str, Any]:
    """An array whose items are ``item``; ``Any`` puts no limit on them."""
    if item is Any:
        return {"type": "array"}
    return {"type": "array", "items": python_type_to_json_type(item)}


def _typed_dict_schema(py_type: Any) -> dict[str, Any]:
    """An object with the keys a ``TypedDict`` declares."""
    try:
        hints = get_type_hints(py_type)
    except (NameError, TypeError):
        # A key typed with a name that cannot be looked up: still an object.
        return {"type": "object"}
    required = getattr(py_type, "__required_keys__", frozenset(hints))
    return {
        "type": "object",
        "properties": {name: python_type_to_json_type(hint) for name, hint in hints.items()},
        "required": [name for name in hints if name in required],
    }


def python_type_to_json_type(py_type: Any) -> dict[str, Any]:  # noqa: PLR0911, PLR0912
    """Convert a Python type to JSON Schema type.

    A container is described by what it is, written bare or with its types:
    ``dict`` and ``dict[str, Any]`` are an object, ``list`` is an array,
    ``list[dict]`` an array of objects, ``dict[str, int]`` an object whose
    values are integers. ``X | None`` is described as ``X``, in either
    spelling of the union. A type with no JSON form of its own is described
    as a string.
    """
    origin = get_origin(py_type)
    args = get_args(py_type)
    # A bare container (``dict``, ``Mapping``) has no origin: it is its own.
    kind = py_type if origin is None else origin

    # Handle None / NoneType
    if py_type is type(None):
        return {"type": "null"}

    # Handle Annotated[X, ...] -> X
    if origin is Annotated:
        return python_type_to_json_type(args[0])

    # Handle Optional[X] -> Union[X, None], and the same written X | None
    if _is_one_of(origin, _UNION_TYPES):
        non_none_args = [a for a in args if a is not type(None)]
        if len(non_none_args) == 1:
            return python_type_to_json_type(non_none_args[0])
        # Union of multiple types
        return {"anyOf": [python_type_to_json_type(a) for a in args]}

    # Handle list, list[X] and the other sequences and sets
    if _is_one_of(kind, _ARRAY_TYPES):
        return _array_of(args[0] if args else Any)

    # Handle dict, dict[K, V] and the other mappings
    if _is_one_of(kind, _OBJECT_TYPES):
        value = args[1] if len(args) == 2 else Any
        if value is Any:
            return {"type": "object"}
        return {"type": "object", "additionalProperties": python_type_to_json_type(value)}

    # Handle tuple
    if kind is tuple:
        if not args:
            return {"type": "array"}
        if len(args) == 2 and args[1] is Ellipsis:
            # tuple[X, ...]: any number of X
            return _array_of(args[0])
        return {
            "type": "array",
            "prefixItems": [python_type_to_json_type(a) for a in args],
            "items": False,
        }

    # Handle TypedDict
    if is_typeddict(py_type):
        return _typed_dict_schema(py_type)

    # Handle Pydantic models
    if isinstance(py_type, type) and issubclass(py_type, BaseModel):
        return pydantic_to_json_schema(py_type)

    # Basic types
    type_map = {
        str: {"type": "string"},
        int: {"type": "integer"},
        float: {"type": "number"},
        bool: {"type": "boolean"},
        bytes: {"type": "string", "contentEncoding": "base64"},
    }

    if py_type in type_map:
        return type_map[py_type]

    # Default to string
    return {"type": "string"}


def pydantic_to_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Convert a Pydantic model to JSON Schema."""
    return model.model_json_schema()


def generate_schema(fn: Callable[..., Any], description: str | None = None) -> dict[str, Any]:
    """
    Generate OpenAI-compatible tool schema from a function.

    Args:
        fn: The function to generate schema for
        description: Override description (uses docstring if not provided)

    Returns:
        Tool schema in OpenAI function format
    """
    sig = inspect.signature(fn)
    hints = get_type_hints(fn)

    # Get description from docstring if not provided
    if description is None:
        description = inspect.getdoc(fn) or f"Call the {fn.__name__} function"

    # Parse docstring for parameter descriptions
    param_descriptions = _parse_docstring_params(fn)

    # Build parameters schema
    properties: dict[str, Any] = {}
    required: list[str] = []

    for name, param in sig.parameters.items():
        # Skip self, cls, and context parameters
        if name in ("self", "cls", "ctx", "context"):
            continue

        # Get type hint
        hint = hints.get(name, str)

        # Skip ToolContext type
        if _is_tool_context(hint):
            continue

        # Convert to JSON schema
        prop = python_type_to_json_type(hint)

        # Add description from docstring
        if name in param_descriptions:
            prop["description"] = param_descriptions[name]

        # Handle default values
        if param.default is not inspect.Parameter.empty:
            prop["default"] = param.default
        else:
            required.append(name)

        properties[name] = prop

    return {
        "type": "function",
        "function": {
            "name": fn.__name__,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


def _is_tool_context(hint: type) -> bool:
    """Check if a type hint is ToolContext."""
    from locus.tools.context import ToolContext  # noqa: PLC0415

    origin = get_origin(hint)
    if _is_one_of(origin, _UNION_TYPES):
        args = get_args(hint)
        return any(_is_tool_context(a) for a in args)

    if isinstance(hint, type):
        return issubclass(hint, ToolContext)

    return False


def _parse_docstring_params(fn: Callable[..., Any]) -> dict[str, str]:
    """Parse parameter descriptions from docstring."""
    doc = inspect.getdoc(fn)
    if not doc:
        return {}

    params: dict[str, str] = {}
    in_args = False

    for line in doc.split("\n"):
        stripped = line.strip()

        # Detect Args section
        if stripped.lower() in ("args:", "arguments:", "parameters:"):
            in_args = True
            continue

        # Detect end of Args section
        if (
            in_args
            and stripped.endswith(":")
            and not stripped.startswith(" ")
            and stripped.lower() not in ("args:", "arguments:", "parameters:")
        ):
            in_args = False
            continue

        # Parse parameter lines
        if in_args and ":" in stripped:
            parts = stripped.split(":", 1)
            if len(parts) == 2:
                param_name = parts[0].strip()
                # Remove type annotation in parentheses
                if "(" in param_name:
                    param_name = param_name.split("(")[0].strip()
                description = parts[1].strip()
                if param_name and description:
                    params[param_name] = description

    return params
