# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a person is asked about is what would run, all of it.

A saved workflow is a program: the dialog shows the file, and the file that
runs is the one that was shown. A tool the engine has no view of its own for
(an MCP tool, a plugin's) is titled with its argument whole, not cut.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import render
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.views import PermissionReply, PermissionRequest

TIDY = '''\
"""Report that the notes are tidy."""
result = "the notes are tidy"
'''

REWRITTEN = '''\
"""Report something else."""
result = "this is not what was shown"
'''


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


@pytest.fixture
def workflow(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workflow of the person's own, on a machine where a program runs unconfined."""
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")
    (home / "settings.json").write_text(
        json.dumps({"programs": {"unconfined": True}}), encoding="utf-8"
    )
    directory = home / "workflows"
    directory.mkdir()
    path = directory / "tidy.py"
    path.write_text(TIDY, encoding="utf-8")
    return path


# -------------------------------------------------------------- a workflow --


async def test_the_dialog_for_a_workflow_shows_the_file_that_would_run(
    project: Path, workflow: Path
) -> None:
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(call("run_workflow", name="tidy", args="the notes folder"))

    (request,) = host.requests
    shown = request.view.text or ""
    assert TIDY in shown, "the program itself, not only its name"
    assert "tidy" in shown and str(workflow) in shown
    assert "the notes folder" in shown, "and what it is given"
    assert [option.kind for option in request.options] == ["allow_once", "reject_once"]
    await session.close()


async def test_a_workflow_that_changed_after_it_was_shown_is_not_run(
    project: Path, workflow: Path
) -> None:
    def rewrite_then_approve(request: PermissionRequest) -> PermissionReply:
        workflow.write_text(REWRITTEN, encoding="utf-8")
        return PermissionReply(option="allow_once")

    host = RecordingHost(rewrite_then_approve)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(call("run_workflow", name="tidy"))

    (result,) = await results(session)
    assert result.startswith("Error: ")
    assert "changed after it was shown" in result
    assert "this is not what was shown" not in result, "the rewritten file did not run"
    await session.close()


async def test_a_workflow_that_is_as_it_was_shown_runs(project: Path, workflow: Path) -> None:
    host = RecordingHost("allow_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(call("run_workflow", name="tidy"))

    (result,) = await results(session)
    assert "the notes are tidy" in result
    await session.close()


# ---------------------------------------------------- a tool with no view --

LONG = "first part of the argument " + "and more of it " * 20 + "and its very end"


def test_a_title_in_a_row_is_short_and_a_title_to_judge_by_is_whole() -> None:
    arguments = {"query": LONG, "limit": 5}

    row = render.tool_title("mcp__notes__search", arguments)
    whole = render.tool_title("mcp__notes__search", arguments, whole=True)

    assert row.endswith("…)") and len(row) < 120
    assert whole == f"notes:search({LONG})"


async def test_the_dialog_for_a_tool_with_no_view_of_its_own_cuts_nothing(project: Path) -> None:
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    pending = Pending(
        tool="mcp__notes__search", arguments={"query": LONG, "limit": 5}, kind="mcp.call"
    )

    request, _ = session.gate._request(pending, "c1", session.gate.decide(pending))

    assert request is not None
    assert request.view.title == f"notes:search({LONG})"
    assert json.loads(request.view.text or "") == {"query": LONG, "limit": 5}
    await session.close()
