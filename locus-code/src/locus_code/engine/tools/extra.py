# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Arguments added to a tool the SDK built: why a call is made, and a request to run outside the
sandbox.
"""

from __future__ import annotations

import contextlib
import copy
import inspect
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from locus_code.engine import sandbox

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


@dataclass(frozen=True)
class Extra:
    """An argument the engine adds to a tool it did not write."""

    name: str
    annotation: Any
    default: Any
    #: The JSON Schema of the argument, with the description the model reads.
    schema: dict[str, Any]


#: What a command or a program does, said so that the person watching does not
#: have to read the command. The call's row is titled with it.
EXPLAINED = Extra(
    name="description",
    annotation=str,
    default="",
    schema={
        "type": "string",
        "description": (
            "What this call does, in plain words a person who does not read code "
            "understands: five to ten words, active voice, no command names, no flags, no "
            "file paths. It is the title the user sees for the call, so always give it. "
            'Good: "Check that every picture file opens". Bad: "python3 -c import xml".'
        ),
    },
)


#: Run one command outside the sandbox the session has on. Offered only then.
UNSANDBOXED = Extra(
    name=sandbox.ARGUMENT,
    annotation=bool,
    default=False,
    schema={
        "type": "boolean",
        "description": (
            "Commands run inside a sandbox: they write only in the project folder and the "
            "temp folders, cannot read where credentials are kept, and reach only the "
            "network the settings open. Leave this out. Pass true only to run a command "
            "again after its result said the sandbox stopped it, and only when the command "
            "has to run outside: the user is asked every time."
        ),
    },
)


def extend(
    tool: Tool,
    extras: Sequence[Extra],
    around: Callable[[dict[str, Any]], contextlib.AbstractContextManager[Any]] | None = None,
    after: Callable[[dict[str, Any], Any], Any] | None = None,
) -> Tool:
    """``tool`` with ``extras`` added to what the model may pass.

    The tool's own function never sees them: they are taken out of the call
    first. ``around``, given the values taken out, returns a context the call
    runs in, for an argument that changes how the call is carried out. One
    that only says something about the call (its description) needs none: the
    session reads it from the call's arguments. ``after``, given the same
    values and the result, returns the result the model reads; it runs inside
    the context.
    """
    inner = tool.fn
    signature = inspect.signature(inner)
    added = [extra for extra in extras if extra.name not in signature.parameters]
    if not added:
        return tool

    def taken(kwargs: dict[str, Any]) -> dict[str, Any]:
        return {extra.name: kwargs.pop(extra.name, extra.default) for extra in added}

    def within(values: dict[str, Any]) -> contextlib.AbstractContextManager[Any]:
        return around(values) if around is not None else contextlib.nullcontext()

    made: Callable[..., Any]
    if inspect.iscoroutinefunction(inner):

        async def extended(**kwargs: Any) -> Any:
            values = taken(kwargs)
            with within(values):
                result = await inner(**kwargs)
                return after(values, result) if after is not None else result

        made = extended
    else:
        # Kept a plain function: a body that blocks is run off the event loop
        # by whoever calls it, and only a plain function is.
        def extended_plain(**kwargs: Any) -> Any:
            values = taken(kwargs)
            with within(values):
                result = inner(**kwargs)
                return after(values, result) if after is not None else result

        made = extended_plain

    # The new arguments go before the tool context and any catch-all, so the
    # signature stays one Python accepts.
    last = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    head = [
        p
        for p in signature.parameters.values()
        if p.name not in ("ctx", "context") and p.kind not in last
    ]
    tail = [p for p in signature.parameters.values() if p not in head]
    new = [
        inspect.Parameter(
            extra.name,
            inspect.Parameter.KEYWORD_ONLY
            if any(p.kind is inspect.Parameter.KEYWORD_ONLY for p in head)
            else inspect.Parameter.POSITIONAL_OR_KEYWORD,
            default=extra.default,
            annotation=extra.annotation,
        )
        for extra in added
    ]
    vars(made)["__signature__"] = signature.replace(parameters=[*head, *new, *tail])
    made.__name__ = getattr(inner, "__name__", tool.name)
    made.__doc__ = getattr(inner, "__doc__", None)

    parameters = copy.deepcopy(tool.parameters) if isinstance(tool.parameters, dict) else {}
    parameters.setdefault("type", "object")
    properties = parameters.setdefault("properties", {})
    for extra in added:
        properties[extra.name] = copy.deepcopy(extra.schema)
    return tool.model_copy(update={"fn": made, "parameters": parameters})
