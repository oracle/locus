# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Wrapping a tool so that every call of it passes the gate."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from locus.control import (
    resolve_action,
)
from locus.harness import KIND_EXEC, classify_command
from locus.tools.context import current_tool_context

from locus_code.engine import connections, filelock, mcpfiles, shellguard
from locus_code.engine.permissions.base import CURRENT_CALL, Pending
from locus_code.engine.permissions.targets import _explained, _written

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.permissions.core import PermissionGate


def wrap(self: PermissionGate, tool: Tool, spec: Any) -> Tool:
    """The ``wrap`` of :func:`locus.harness.build_harness`.

    ``spec`` is how the harness labels a call to this tool: an
    :class:`~locus.control.Action`, or a function of the call that
    returns one.
    """

    def describe(arguments: dict[str, Any]) -> Pending:
        reasons: tuple[str, ...] = ()
        if tool.name == "bash":
            command = str(arguments.get("command", ""))
            if len(command) > shellguard.MAX_LINE:
                # Labelling a line means parsing it, several times over, and
                # the cost grows faster than the line. This one is not read.
                tags = {"bash", "exec:unparsed"}
                if arguments.get("background"):
                    tags.add("exec:background")
                return Pending(
                    tool="bash",
                    arguments=arguments,
                    kind=KIND_EXEC,
                    tags=frozenset(tags),
                    asset=command,
                    reasons=("too long to check",),
                )
            reasons = tuple(classify_command(command).reasons)
        action = resolve_action(spec, tool.name, arguments)
        return self._weighed(
            Pending(
                tool=tool.name,
                arguments=arguments,
                kind=str(action.kind),
                tags=frozenset(action.tags),
                asset=str(action.asset),
                reasons=reasons,
            )
        )

    return self._gated(tool, describe)


def guard(
    self: PermissionGate,
    tool: Tool,
    *,
    kind: str | Callable[[dict[str, Any]], str],
    asset: Callable[[dict[str, Any]], str],
    tags: frozenset[str] | Callable[[dict[str, Any]], frozenset[str]] = frozenset(),
) -> Tool:
    """Gate a tool that is not the harness's: a fetch, an MCP tool.

    ``kind`` and ``tags`` may depend on the call: a tool that starts
    something the first time and only reads afterwards is two kinds of call.
    """

    def describe(arguments: dict[str, Any]) -> Pending:
        return Pending(
            tool=tool.name,
            arguments=arguments,
            kind=kind(arguments) if callable(kind) else kind,
            tags=tags(arguments) if callable(tags) else tags,
            asset=asset(arguments),
        )

    return self._gated(tool, describe)


def _gated(self: PermissionGate, tool: Tool, describe: Callable[[dict[str, Any]], Pending]) -> Tool:
    inner = tool.fn
    signature = inspect.signature(inner)
    context_names = [name for name in signature.parameters if name in ("ctx", "context")]

    async def gated(**kwargs: Any) -> Any:
        context = next((kwargs[n] for n in context_names if kwargs.get(n) is not None), None)
        if context is None:
            context = current_tool_context()
        call_id = getattr(context, "tool_call_id", None) or f"call-{id(kwargs):x}"
        filelock.keep_line_endings(tool.name, kwargs, self.cwd)
        arguments = {k: v for k, v in kwargs.items() if k not in context_names}
        arrived = time.perf_counter()

        async def perform() -> Any:
            self.record(call_id).waited_ms = (time.perf_counter() - arrived) * 1000
            token = CURRENT_CALL.set(call_id)
            try:
                # One change to a file at a time, whoever else is working on it.
                async with filelock.writing(_written(tool.name, arguments, self.cwd)):
                    if inspect.iscoroutinefunction(inner):
                        return await inner(**kwargs)
                    # A tool body that blocks (a command, a large read) must not
                    # block the loop that hears "stop".
                    result = await asyncio.to_thread(inner, **kwargs)
                    return await result if inspect.isawaitable(result) else result
            finally:
                CURRENT_CALL.reset(token)

        result = _explained(tool.name, await self._call(describe(arguments), call_id, perform))
        # A provider key is not for the model or the transcript, however
        # it got into what a tool returned. Nor is a sign-in to an MCP server.
        result = mcpfiles.scrub(connections.scrub(result))
        if isinstance(result, str):
            result += self._emptied_note(tool.name, call_id)
            if tool.name == "grep" and not self.record(call_id).refused:
                result = self._screened(result, str(arguments.get("pattern", "")))
        return result

    # ``Tool.execute`` reads the signature to coerce argument types and to
    # hand over the tool context, so the wrapper presents the original's.
    gated.__signature__ = signature  # type: ignore[attr-defined]
    gated.__name__ = getattr(inner, "__name__", tool.name)
    gated.__doc__ = getattr(inner, "__doc__", None)
    return tool.model_copy(update={"fn": gated})
