# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the checks of this suite share. Copied beside each check when a case is graded."""

from __future__ import annotations

import ast
import json
from typing import Any


def value_of(done: Any) -> Any:
    """What a tool returned, as a value: the SDK keeps it as text."""
    raw = done.result
    if not isinstance(raw, str):
        return raw
    for read in (json.loads, ast.literal_eval):
        try:
            return read(raw)
        except (ValueError, SyntaxError):
            continue
    return raw


def failed(done: Any) -> bool:
    """Whether a tool call ended in an error the model could read."""
    if done.error:
        return True
    said = value_of(done)
    if isinstance(said, dict):
        return "error" in said or said.get("ok") is False
    return isinstance(said, str) and "error" in said.lower()


def by_tool(result: Any) -> dict[str, list[Any]]:
    """The run's tool calls, by tool name, in the order they ran."""
    found: dict[str, list[Any]] = {}
    for done in result.tool_executions:
        found.setdefault(done.tool_name, []).append(done)
    return found


def expect(ok: bool, what: str) -> None:
    """Stop the check with ``what`` when ``ok`` does not hold."""
    if not ok:
        raise SystemExit(f"not met: {what}")
