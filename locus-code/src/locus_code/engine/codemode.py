# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``run_code``: the model writes a program that calls the session's tools.

Some work is a loop: read forty files and keep the three lines that matter
from each, search for a list of names, try a command over a set of inputs.
Done one call at a time, every intermediate result passes through the
conversation. A program does the loop and returns only what it kept.

The tool is the SDK's (:func:`locus.tools.code_mode.create_code_tool`): the
program runs in a separate interpreter that holds no tool, and
``tools.call(name, ...)`` asks the engine for one. What this module adds is
what a session owes the person for each of those calls:

- every call a program makes is a call of its own, with an id of its own. It
  goes through the permission gate like a call the model made directly (the
  same rules, the same mode, the same question to the person), and it is shown
  under the program, with its result;
- the program itself is confined (:mod:`locus_code.engine.confine`): it cannot
  read or write a file, use the network or start a process except through
  those calls. Where the machine has no sandbox the tool is not offered,
  unless the settings ask for it; then every run is put to the person first,
  because such a program can do whatever a command can.
"""

from __future__ import annotations

import itertools
import json
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

from locus.agent.hook_orchestrator import HookOrchestrator
from locus.tools.code_mode import create_code_tool
from locus.tools.context import bind_tool_context, current_tool_context

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

NAME = "run_code"

#: How long a program may run, waits for the person included.
DEFAULT_TIMEOUT = 600.0
MAX_TIMEOUT = 3600.0

DESCRIPTION = (
    "Run a Python program you write that calls your other tools, when the work is a loop "
    "or a filter: the same call over many files or names, a large result of which only a "
    "part matters, several results to combine. Inside the program, "
    "`tools.call('tool_name', arg=value)` runs a tool and returns its result as a string; "
    "the calls you can make are: {reach}. Each call is checked and shown to the user like "
    "one you make directly, and one that is refused raises `ToolRefused`: catch it when "
    "the program can go on without that call. Set a variable named `result` to what you "
    "want back; what the program prints comes back too. Keep what you return short: the "
    "point is that the intermediate results stay out of the conversation.\n\n"
    "The program {limits} Use the tools for those. The standard library is there for "
    "computing (json, re, math, collections, itertools, statistics, datetime, difflib). "
    "Do not use it for a single call, or for calls whose results you need to read "
    "yourself: make those directly."
)
CONFINED = (
    "runs in a sandbox: by itself it cannot read or write a file, reach the network or "
    "start a command."
)
UNCONFINED = (
    "does not run in a sandbox on this machine, so the user is asked before each run. Do "
    "not read or write files, reach the network or start commands from the program itself."
)


class RefusedAdmissionError(Exception):
    """A call the gate refused. The SDK hands it to the program as ``ToolRefused``
    (it tells a refusal from a failure by the word Admission in the name)."""


class Shows(Protocol):
    """How the session shows the calls a program makes."""

    async def inner_started(
        self, call_id: str, name: str, arguments: dict[str, Any], parent: str
    ) -> None: ...

    async def inner_ended(
        self, call_id: str, name: str, result: Any, error: str | None, duration_ms: float
    ) -> bool:
        """Show how the call went. Returns whether the gate refused it."""
        ...


class _Call:
    """One tool, as a program reaches it."""

    def __init__(self, tool: Tool, shows: Shows, counter: Callable[[], int]) -> None:
        self._tool = tool
        self._shows = shows
        self._next = counter
        self.name = tool.name
        self.parameters = tool.parameters

    async def execute(self, **arguments: Any) -> Any:
        outer = current_tool_context()
        parent = str(getattr(outer, "tool_call_id", "") or NAME)
        call_id = f"{parent}.{self._next()}"
        context = (
            outer.model_copy(update={"tool_call_id": call_id, "tool_name": self.name})
            if outer is not None
            else None
        )
        await self._shows.inner_started(call_id, self.name, arguments, parent)
        started = time.monotonic()
        try:
            with bind_tool_context(context):
                result = await self._tool.execute(ctx=context, **arguments)
        except BaseException as exc:
            took = (time.monotonic() - started) * 1000
            await self._shows.inner_ended(call_id, self.name, None, _words(exc), took)
            raise
        took = (time.monotonic() - started) * 1000
        if await self._shows.inner_ended(call_id, self.name, result, None, took):
            raise RefusedAdmissionError(str(result))
        return result


def _words(exc: BaseException) -> str:
    return str(exc).strip() or type(exc).__name__


class _Reach:
    """The tools a program can call: the registry the SDK's tool looks names up in."""

    def __init__(self, tools: Callable[[], list[Tool]], shows: Shows) -> None:
        self._tools = tools
        self._shows = shows
        self._count = itertools.count(1)

    def _find(self, name: str) -> Tool | None:
        return next((tool for tool in self._tools() if tool.name == name), None)

    def get(self, name: str) -> _Call | None:
        tool = self._find(name)
        return None if tool is None else _Call(tool, self._shows, lambda: next(self._count))

    def get_or_raise(self, name: str) -> _Call:
        found = self.get(name)
        if found is None:
            raise KeyError(f"unknown tool: {name!r}")
        return found


def make_tool(
    *,
    tools: Callable[[], list[Tool]],
    hooks: list[Any],
    shows: Shows,
    python: str | None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Tool:
    """The ``run_code`` tool of a session.

    ``tools`` are the ones a program may call, read at each call. ``hooks``
    is the list of the session's lifecycle hooks, read at each call too: they
    see a program's calls as they see any other. ``python`` is the confined
    launcher, or ``None`` to run the program in a plain interpreter (the
    caller then asks the person first).
    """
    made = create_code_tool(
        _Reach(tools, shows),  # type: ignore[arg-type]
        HookOrchestrator(hooks),
        timeout=max(1.0, min(float(timeout), MAX_TIMEOUT)),
        python=python,
    )
    reach = ", ".join(sorted(tool.name for tool in tools())) or "none"
    made.description = DESCRIPTION.format(
        reach=reach, limits=CONFINED if python is not None else UNCONFINED
    )
    return made


def timeout_of(settings: dict[str, Any]) -> float:
    """How long a program may run, from the ``programs`` settings."""
    value = settings.get("timeout")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return DEFAULT_TIMEOUT
    return min(float(value), MAX_TIMEOUT)


# ------------------------------------------------------------------ showing --


def parts(result: str) -> dict[str, Any]:
    """What ``run_code`` returned, read back: its output, its value, its calls."""
    try:
        read = json.loads(result)
    except ValueError:
        return {}
    return read if isinstance(read, dict) else {}


def summary(result: str) -> str:
    """One line on how a program went."""
    read = parts(result)
    if not read:
        return ""
    calls = read.get("tool_calls") or []
    refused = sum(1 for call in calls if isinstance(call, dict) and call.get("refused"))
    said = f"{len(calls)} tool call{'' if len(calls) == 1 else 's'}"
    if refused:
        said += f", {refused} refused or failed"
    error = read.get("error")
    return f"{said} · failed: {str(error).splitlines()[0][:80]}" if error else said


def shown(result: str) -> str | None:
    """What a program printed and returned, as text for the person."""
    read = parts(result)
    if not read:
        return result.strip() or None
    lines: list[str] = []
    if read.get("stdout"):
        lines.append(str(read["stdout"]).rstrip("\n"))
    if read.get("result"):
        lines.append(f"result = {read['result']}")
    if read.get("error"):
        lines.append(f"error: {read['error']}")
    return "\n".join(lines) or None
