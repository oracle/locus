# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A worktree for a subagent is decided before it is made.

``task`` with ``isolation="worktree"`` adds a git worktree and a branch to the
repository. It is decided by the gate like ``enter_worktree``: the person is
asked in the default mode, plan mode refuses it, a deny rule refuses it, and
nothing is added to the repository before the answer. A subagent that works
in the session's own folder starts as it always did.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.views import PermissionReply

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

ISOLATED = {
    "description": "try the change",
    "prompt": "hello",
    "subagent_type": "general",
    "isolation": "worktree",
}


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(project: Path) -> Path:
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "start")
    return project.resolve()


def worktrees(repo: Path) -> list[str]:
    """The worktrees of the repository beside its main checkout."""
    listed = git(repo, "worktree", "list", "--porcelain").splitlines()
    return [line for line in listed if line.startswith("worktree ")][1:]


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


async def test_a_worktree_for_a_subagent_is_asked_about_before_it_is_made(repo: Path) -> None:
    made_when_asked: list[list[str]] = []

    def answer(request: Any) -> PermissionReply:
        made_when_asked.append(worktrees(repo))
        return PermissionReply("reject_once")

    host = RecordingHost(answer)
    session = await Session.create(cwd=repo, host=host, model="demo:coder")
    await session.prompt(call("task", **ISOLATED))

    assert [request.view.tool for request in host.requests] == ["task"]
    assert made_when_asked == [[]], "nothing is added to the repository before the answer"
    assert worktrees(repo) == [] and session._isolated == []
    assert "worktree-agent-" not in git(repo, "branch", "--list")
    await session.close()


async def test_plan_mode_makes_no_worktree_for_a_subagent(repo: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=repo, host=host, model="demo:coder", mode="plan")
    await session.prompt(call("task", **ISOLATED))

    (result,) = await results(session)
    assert result.startswith("Refused: plan mode is on")
    assert host.requests == [] and worktrees(repo) == []
    await session.close()


async def test_a_deny_rule_refuses_a_subagent(repo: Path, home: Path) -> None:
    (home / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["task"]}}), encoding="utf-8"
    )
    session = await Session.create(cwd=repo, host=RecordingHost(), model="demo:coder")
    await session.prompt(call("task", **ISOLATED))

    (result,) = await results(session)
    assert result.startswith("Refused: a permission rule denies it")
    assert worktrees(repo) == []
    await session.close()


async def test_an_approved_worktree_is_made_and_the_call_is_on_the_trail(repo: Path) -> None:
    host = RecordingHost("allow_once")
    session = await Session.create(cwd=repo, host=host, model="demo:coder")
    await session.prompt(call("task", **ISOLATED))

    assert [request.view.tool for request in host.requests][:1] == ["task"]
    assert len(session._isolated) == 1
    actions = [str(record["payload"]["action"]) for record in session.audit()["records"]]
    assert "task" in actions
    await session.close()


async def test_a_subagent_in_the_sessions_own_folder_starts_without_a_question(
    repo: Path,
) -> None:
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=repo, host=host, model="demo:coder")
    await session.prompt(call("task", **{**ISOLATED, "isolation": ""}))

    assert host.requests == []
    (result,) = await results(session)
    assert "subagent=general" in result
    await session.close()
