# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Text typed into a command that runs outside the sandbox is the person's to allow.

A command that asks to run outside the sandbox is put to the person, each
time. When it is started in the background, what is typed into it later runs
outside the sandbox as well. The gate remembers which background commands
were let out, and a line written to one of them is asked about in every mode,
as the command itself was.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import sandbox
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.session.common import _shell_call
from locus_code.engine.views import BYPASS

real = pytest.mark.skipif(
    sandbox.check().how is None, reason="this machine has no sandbox for commands"
)


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


def typed(session: Session, handle: str, text: str = "echo hello\n") -> tuple[str, str]:
    arguments = {"handle": handle, "text": text}
    action = session.harness.specs["write_stdin"]("write_stdin", arguments)
    decision = session.gate.decide(
        Pending(
            tool="write_stdin",
            arguments=arguments,
            kind=str(action.kind),
            tags=frozenset(action.tags),
            asset=str(action.asset),
        )
    )
    return decision.outcome, decision.by


@pytest.mark.parametrize("mode", ["default", "accept-edits", "auto", BYPASS])
async def test_a_line_typed_into_a_command_that_was_let_out_asks_in_every_mode(
    project: Path, mode: str
) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    session.gate.mode = mode
    session.gate.started_outside({"sh1"})

    assert typed(session, "sh1") == ("ask", "guard")
    decision = session.gate.decide(
        Pending("write_stdin", {"handle": "sh1", "text": "echo hello\n"}, "exec")
    )
    assert decision.reason == "it is typed into a command that runs outside the sandbox"
    if mode in ("auto", BYPASS):
        assert typed(session, "sh2") == ("allow", "mode"), "another command is as before"
    await session.close()


async def test_plan_mode_refuses_it_like_any_typed_line(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    session.gate.mode = "plan"
    session.gate.started_outside({"sh1"})
    assert typed(session, "sh1") == ("deny", "plan")
    await session.close()


class _Jobs:
    """A backend that lists the background commands a test says it has."""

    def __init__(self) -> None:
        self.handles: list[str] = []

    def list_background(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(handle=handle) for handle in self.handles]


class _Gate:
    """The part of a gate the shell wrapper talks to."""

    def __init__(self, backend: _Jobs) -> None:
        self.harness = SimpleNamespace(backend=backend)
        self.outside: set[str] = set()

    def started_outside(self, handles: Any) -> None:
        self.outside |= set(handles)


def box(on: bool = True, allow: bool = True) -> Any:
    return SimpleNamespace(on=on, policy=SimpleNamespace(allow_unsandboxed=allow))


def test_a_background_command_that_was_let_out_is_remembered_by_its_handle() -> None:
    backend = _Jobs()
    gate = _Gate(backend)
    backend.handles.append("sh1")
    around = _shell_call(box(), gate)  # type: ignore[arg-type]

    with around({"command": "true", "background": True, "unsandboxed": True}):
        backend.handles.append("sh2")
    assert gate.outside == {"sh2"}, "the one this call started, not one that was there"

    with around({"command": "true", "background": True}):
        backend.handles.append("sh3")
    assert gate.outside == {"sh2"}, "a command that stayed inside is not"

    # A command that failed to start still leaves the record as it was.
    with contextlib.suppress(RuntimeError), around({"command": "true", "unsandboxed": True}):
        raise RuntimeError("did not start")
    assert gate.outside == {"sh2"}


def test_where_no_command_is_let_out_none_is_remembered() -> None:
    backend = _Jobs()
    gate = _Gate(backend)
    for closed in (box(on=False), box(allow=False)):
        with _shell_call(closed, gate)({"command": "true", "unsandboxed": True}):  # type: ignore[arg-type]
            backend.handles.append("sh1")
    assert gate.outside == set()


@real
async def test_a_session_remembers_the_background_command_it_let_out(
    project: Path, home: Path
) -> None:
    (home / "settings.json").write_text(json.dumps({"sandbox": True}), encoding="utf-8")
    host = RecordingHost("allow_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    await session.prompt(call("bash", command="cat", background=True))
    await session.prompt(call("bash", command="cat", background=True, unsandboxed=True))

    inside, outside = [job.handle for job in session.backend.list_background()]
    assert [request.view.tool for request in host.requests] == ["bash"]
    assert typed(session, outside) == ("ask", "guard")
    assert typed(session, inside) == ("allow", "mode")
    await session.close()
