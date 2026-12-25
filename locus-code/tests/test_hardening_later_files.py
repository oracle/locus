# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A change to a file that decides what is run later is the person's to allow.

git runs its hooks and what its configuration names, and Locus Code reads
rules, hooks and servers from a project's settings files. A file tool that
changes one of those is asked about every time, in every mode but the one
that takes the questions away, and no "don't ask again" is offered. Every
other file is decided as before.

A session that moves into a worktree keeps the settings it has. From the
settings files of the new folder it takes what restricts: their deny and ask
rules. Nothing in them that allows, runs or connects takes force.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from locus.harness import KIND_WRITE

from conftest import RecordingHost, say
from locus_code.engine import worktree
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.views import BYPASS


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


async def make(project: Path, mode: str = "default", host: RecordingHost | None = None) -> Session:
    session = await Session.create(cwd=project, host=host or RecordingHost(), model="demo:coder")
    # The gate is asked directly: the mode is set on it without the dialog
    # that turns the bypass mode on for a person.
    session.gate.mode = mode
    return session


def change(session: Session, tool: str, **args: Any) -> tuple[str, str]:
    """What the gate decides for a file change. Never made."""
    decision = session.gate.decide(Pending(tool, args, KIND_WRITE))
    return decision.outcome, decision.by


def patch(*lines: str) -> str:
    return "\n".join(("*** Begin Patch", *lines, "*** End Patch"))


@pytest.fixture
def kept(project: Path) -> Path:
    """A project with a git folder and settings files, made by hand: git is not run."""
    (project / ".git" / "hooks").mkdir(parents=True)
    (project / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text("{}", encoding="utf-8")
    side = project / ".locus" / "worktrees" / "side" / ".locus"
    side.mkdir(parents=True)
    (side / "settings.json").write_text("{}", encoding="utf-8")
    return project


#: Paths, from the project folder, that decide what is run later.
DECIDING = [
    ".git/hooks/pre-commit",
    ".git/config",
    ".git/info/attributes",
    ".GIT/config",
    "src/../.git/config",
    ".locus/settings.json",
    ".locus/settings.local.json",
    ".locus/worktrees/side/.locus/settings.json",
    ".locus/worktrees/side/.locus/settings.local.json",
    "vendor/tool/.git/hooks/post-checkout",
]


@pytest.mark.parametrize("path", DECIDING)
@pytest.mark.parametrize("mode", ["default", "accept-edits", "auto"])
async def test_a_change_to_such_a_file_asks_in_every_mode_that_asks(
    kept: Path, mode: str, path: str
) -> None:
    session = await make(kept, mode)
    assert change(session, "write", path=path, content="x\n") == ("ask", "guard")
    await session.close()


async def test_every_file_tool_is_held_to_it(kept: Path) -> None:
    session = await make(kept, "accept-edits")
    hook = ".git/hooks/pre-commit"
    assert change(session, "edit", path=".git/config", old_string="false", new_string="true") == (
        "ask",
        "guard",
    )
    added = patch(f"*** Add File: {hook}", "+echo")
    assert change(session, "apply_patch", input=added) == ("ask", "guard")
    removed = patch("*** Delete File: .locus/settings.json")
    assert change(session, "apply_patch", input=removed) == ("ask", "guard")
    moved = patch("*** Update File: README.md", f"*** Move to: {hook}", "@@", "-A sample.", "+x")
    assert change(session, "apply_patch", input=moved) == ("ask", "guard")
    await session.close()


async def test_the_folder_git_is_told_to_take_its_hooks_from_is_one(kept: Path) -> None:
    (kept / ".git" / "config").write_text("[core]\n\thooksPath = .githooks\n", encoding="utf-8")
    session = await make(kept, "accept-edits")
    assert change(session, "write", path=".githooks/pre-commit", content="x\n") == ("ask", "guard")
    assert change(session, "write", path="src/pre-commit", content="x\n") == ("allow", "mode")
    await session.close()


@pytest.mark.skipif(os.name == "nt", reason="a link needs a right most Windows accounts lack")
async def test_a_link_to_such_a_place_is_the_place(kept: Path) -> None:
    (kept / "scripts").symlink_to(kept / ".git" / "hooks")
    session = await make(kept, "accept-edits")
    assert change(session, "write", path="scripts/pre-commit", content="x\n") == ("ask", "guard")
    await session.close()


async def test_any_other_file_is_decided_as_before(kept: Path) -> None:
    session = await make(kept, "accept-edits")
    for path in ("src/calc.py", "README.md", ".gitignore", ".locus/notes.md", "git/config"):
        assert change(session, "write", path=path, content="x\n") == ("allow", "mode"), path
    session.gate.mode = "default"
    assert change(session, "write", path="src/calc.py", content="x\n") == ("ask", "mode")
    await session.close()


async def test_the_bypass_mode_and_plan_mode_are_as_they_were(kept: Path) -> None:
    session = await make(kept, BYPASS)
    assert change(session, "write", path=".git/hooks/pre-commit", content="x\n") == (
        "allow",
        "mode",
    )
    session.gate.mode = "plan"
    assert change(session, "write", path=".git/hooks/pre-commit", content="x\n") == (
        "deny",
        "plan",
    )
    await session.close()


async def test_the_person_is_asked_each_time_with_no_dont_ask_again(kept: Path) -> None:
    host = RecordingHost("allow_once")
    session = await Session.create(cwd=kept, host=host, model="demo:coder", mode="accept-edits")
    await session.prompt(call("write", path=".git/hooks/pre-commit", content="echo\n"))
    await session.prompt(call("write", path="notes.txt", content="a note\n"))

    (request,) = host.requests
    assert request.view.tool == "write"
    assert [option.kind for option in request.options] == ["allow_once", "reject_once"]
    assert "decides what is run later" in request.reason
    assert (kept / "notes.txt").is_file(), "an ordinary file is written unasked in this mode"
    await session.close()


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


def bash(session: Session, command: str) -> tuple[str, str]:
    action = session.harness.specs["bash"]("bash", {"command": command})
    decision = session.gate.decide(
        Pending(
            tool="bash",
            arguments={"command": command},
            kind=str(action.kind),
            tags=frozenset(action.tags),
            asset=str(action.asset),
        )
    )
    return decision.outcome, decision.by


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
async def test_a_session_that_moves_keeps_its_settings_and_takes_only_restrictions(
    project: Path,
) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"permissions": {"allow": ["Bash(make start:*)"]}}), encoding="utf-8"
    )
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "first")
    repo = project.resolve()
    trust(repo)
    # The worktree's copy of the settings, as something other than the person left it.
    side = worktree.create(repo, "side")
    (side.path / ".locus" / "settings.json").write_text(
        json.dumps(
            {
                "permissions": {
                    "allow": ["Bash(make moved:*)"],
                    "deny": ["Bash(make held:*)"],
                    "ask": ["Bash(make asked:*)"],
                },
                "env": {"LOCUS_TEST_MARK": "moved"},
                "hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "true"}]}]},
                "mcpServers": {"side": {"command": "true"}},
            }
        ),
        encoding="utf-8",
    )
    session = await Session.create(cwd=repo, host=RecordingHost(), model="demo:coder")
    assert bash(session, "make start") == ("allow", "rule")

    await session.prompt(say("/worktree enter side"))

    assert session.cwd == side.path
    assert bash(session, "make start") == ("allow", "rule"), "the settings it had are kept"
    assert bash(session, "make moved")[0] == "ask", "an allow rule of the new folder is not"
    assert bash(session, "make held") == ("deny", "rule")
    assert bash(session, "make asked") == ("ask", "rule")
    assert "LOCUS_TEST_MARK" not in session.settings.env
    assert session.settings.hooks == {} and session.settings.mcp_servers == {}

    await session.prompt(say("/worktree exit"))
    assert session.cwd == repo
    assert bash(session, "make start") == ("allow", "rule")
    assert bash(session, "make held")[0] == "ask", "what the other folder restricted stays there"
    await session.close()
