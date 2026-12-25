# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A hook's "ask" reaches the person whatever the engine does to the arguments.

A ``PreToolUse`` hook sees a call's arguments as the model sent them. The
engine then settles some of them: names a model sends out of habit become the
tool's own, and an edit is given the line endings of its file. The hook's
answer belongs to the call, not to one spelling of its arguments.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from conftest import RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.settings import trust

#: A hook that answers "ask" for every call it is run for.
HOOK = r"""
import json, sys
event = json.load(sys.stdin)
answer = {
    "hookEventName": event["hook_event_name"],
    "permissionDecision": "ask",
    "permissionDecisionReason": "check with a person",
}
print(json.dumps({"hookSpecificOutput": answer}))
"""


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


def asks_before(project: Path, tool: str) -> None:
    """Put a hook in the project's settings that asks before every call of ``tool``."""
    folder = project / ".locus" / "hooks"
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / "ask.py"
    program.write_text(HOOK, encoding="utf-8")
    entry = {
        "matcher": tool,
        "hooks": [{"type": "command", "command": f"{sys.executable} {program}"}],
    }
    settings = {"hooks": {"PreToolUse": [entry]}}
    (project / ".locus" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    trust(project)


async def test_the_ask_holds_when_arguments_are_given_by_another_name(project: Path) -> None:
    asks_before(project, "read")
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(call("read", path="README.md", line_start=1, line_end=2))

    (request,) = host.requests
    assert request.reason == "check with a person"
    assert [option.kind for option in request.options] == ["allow_once", "reject_once"]
    await session.close()


async def test_the_ask_holds_when_the_same_call_uses_the_tools_own_names(project: Path) -> None:
    asks_before(project, "read")
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(call("read", path="README.md", offset=0, limit=2))

    assert len(host.requests) == 1
    await session.close()


async def test_the_ask_holds_when_an_edit_is_given_the_files_line_endings(project: Path) -> None:
    target = project / "windows.txt"
    target.write_bytes(b"one\r\ntwo\r\n")
    asks_before(project, "edit")
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    await session.prompt(call("read", path="windows.txt"))
    assert host.requests == [], "the hook is for edits only"

    await session.prompt(call("edit", path="windows.txt", old="one", new="uno\nmore"))

    (request,) = host.requests
    assert request.reason == "check with a person"
    assert target.read_bytes() == b"one\r\ntwo\r\n", "the person said no"
    await session.close()
