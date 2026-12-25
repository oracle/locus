# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session in a git worktree of its own: ``--worktree``."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import worktree
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.views import PermissionReply
from locus_code.engine.winpaths import bash_path


def printed(path: Path) -> str:
    """How ``pwd`` prints ``path``: Git Bash writes a folder of Windows as ``/c/proj``."""
    return bash_path(str(path)) if sys.platform == "win32" else str(path)


SRC = Path(__file__).resolve().parents[1] / "src"


class MovingHost(RecordingHost):
    """A host that remembers where the session said it moved to."""

    def __init__(self, answer: Any = "allow_once") -> None:
        super().__init__(answer)
        self.moves: list[str] = []

    async def moved(self, cwd: str) -> None:
        self.moves.append(cwd)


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
    git(project, "commit", "-q", "-m", "first")
    return project.resolve()


def run(home: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
    )
    env.pop("LOCUS_CODE_MODEL", None)
    return subprocess.run(
        [sys.executable, "-m", "locus_code", *args],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


# ------------------------------------------------------------- creating --


def test_a_worktree_is_a_checkout_and_a_branch_of_its_own(repo: Path) -> None:
    made = worktree.create(repo, "fix-parser")

    assert made.created and made.name == "fix-parser"
    assert made.path == repo / ".locus" / "worktrees" / "fix-parser"
    assert made.branch == "worktree-fix-parser" and made.repo == repo
    assert (made.path / "src" / "calc.py").is_file()
    assert git(made.path, "rev-parse", "--abbrev-ref", "HEAD") == "worktree-fix-parser"
    assert git(made.path, "rev-parse", "HEAD") == git(repo, "rev-parse", "HEAD")
    assert made.note == ""


def test_the_worktrees_folder_stays_out_of_the_main_checkouts_status(repo: Path) -> None:
    worktree.create(repo, "one")
    worktree.create(repo, "two")

    assert git(repo, "status", "--porcelain") == ""
    exclude = (repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert exclude.count("/.locus/worktrees/") == 1, "the line is written once"
    assert not (repo / ".gitignore").exists(), "the project's own files are not touched"


def test_a_name_is_chosen_when_none_is_given(repo: Path) -> None:
    first = worktree.create(repo)
    second = worktree.create(repo)

    assert first.name != second.name
    assert worktree.check_name(first.name) == first.name
    assert first.branch == f"worktree-{first.name}"


@pytest.mark.parametrize(
    "name", ["", "-rf", "../up", "a/b", "has space", ".hidden", "x.lock", "a..b", "n" * 65]
)
def test_a_name_that_cannot_be_a_folder_and_a_branch_is_refused(repo: Path, name: str) -> None:
    with pytest.raises(worktree.WorktreeError, match="cannot be a worktree name"):
        worktree.check_name(name)
    assert not (repo / ".locus" / "worktrees").exists()


def test_a_name_that_is_a_worktree_already_is_used_as_it_is(repo: Path) -> None:
    made = worktree.create(repo, "again")
    (made.path / "notes.txt").write_text("kept\n", encoding="utf-8")

    back = worktree.create(repo, "again")

    assert not back.created and back.path == made.path and back.branch == made.branch
    assert (back.path / "notes.txt").read_text(encoding="utf-8") == "kept\n"


def test_it_is_made_from_where_the_person_stands(repo: Path) -> None:
    first = worktree.create(repo, "first")
    (first.path / "more.py").write_text("x = 1\n", encoding="utf-8")
    git(first.path, "add", "-A")
    git(first.path, "commit", "-q", "-m", "more")

    second = worktree.create(first.path / "src", "second")

    assert second.repo == repo, "the main checkout is found from inside a worktree"
    assert second.path == repo / ".locus" / "worktrees" / "second"
    assert (second.path / "more.py").is_file(), "made from the commit of the worktree it came from"


def test_what_git_does_not_carry_is_copied_and_what_is_not_committed_is_said(repo: Path) -> None:
    (repo / ".locus").mkdir(exist_ok=True)
    (repo / ".locus" / "settings.local.json").write_text('{"model": "demo:coder"}', "utf-8")
    (repo / "README.md").write_text("# Changed, not committed\n", encoding="utf-8")

    made = worktree.create(repo, "carry")

    carried = made.path / ".locus" / "settings.local.json"
    assert json.loads(carried.read_text(encoding="utf-8")) == {"model": "demo:coder"}
    assert (made.path / "README.md").read_text(encoding="utf-8").startswith("# Demo project")
    assert "2 uncommitted changes of the checkout you started from are not in the worktree" in (
        made.note
    )


def test_outside_a_repository_and_before_the_first_commit_it_says_why(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(worktree.WorktreeError, match="needs a git repository"):
        worktree.create(plain, "x")

    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-q", "-b", "main")
    with pytest.raises(worktree.WorktreeError, match="has no commit yet"):
        worktree.create(empty, "x")
    assert not (empty / ".locus").exists()


def test_a_folder_in_the_way_is_not_taken_over(repo: Path) -> None:
    blocked = repo / ".locus" / "worktrees" / "mine"
    blocked.mkdir(parents=True)
    (blocked / "keep.txt").write_text("mine\n", encoding="utf-8")

    with pytest.raises(worktree.WorktreeError, match="is not a worktree of this repository"):
        worktree.create(repo, "mine")
    assert (blocked / "keep.txt").is_file()


# ------------------------------------------------------- what it holds --


def test_what_a_worktree_holds_is_counted(repo: Path) -> None:
    made = worktree.create(repo, "count")
    assert worktree.state(made).clean
    assert worktree.state(made).describe() == "no changes"

    (made.path / "new.txt").write_text("new\n", encoding="utf-8")
    (made.path / "README.md").write_text("# Edited\n", encoding="utf-8")
    held = worktree.state(made)
    assert (held.changed, held.commits) == (2, 0)
    assert held.describe() == "2 files not committed"

    git(made.path, "add", "-A")
    git(made.path, "commit", "-q", "-m", "work")
    held = worktree.state(made)
    assert (held.changed, held.commits) == (0, 1)
    assert held.describe() == "1 commit not merged"

    git(repo, "merge", "-q", "--ff-only", "worktree-count")
    assert worktree.state(made).clean, "a commit that is on another branch too is not lost"


def test_describe_tells_a_worktree_from_the_main_checkout(repo: Path, tmp_path: Path) -> None:
    made = worktree.create(repo, "here")

    assert worktree.describe(repo) is None
    assert worktree.describe(repo / "src") is None
    assert worktree.describe(tmp_path) is None
    found = worktree.describe(made.path / "src")
    assert found is not None
    assert (found.name, found.path, found.branch, found.repo) == (
        "here",
        made.path,
        "worktree-here",
        repo,
    )
    assert found.ours


# ------------------------------------------------- when a session ends --


def test_a_worktree_nothing_was_changed_in_is_removed_with_its_branch(repo: Path) -> None:
    made = worktree.create(repo, "idle")

    said = worktree.finish(made.path)

    assert said == ["Worktree idle removed: nothing was changed in it."]
    assert not made.path.exists()
    assert "worktree-idle" not in git(repo, "branch", "--list")
    assert worktree.listing(repo) == []


def test_a_worktree_with_changes_is_kept_and_the_person_is_told(repo: Path) -> None:
    made = worktree.create(repo, "busy")
    (made.path / "new.txt").write_text("new\n", encoding="utf-8")

    said = worktree.finish(made.path)

    assert said == [
        f"Worktree busy is kept: {made.path}",
        "  branch worktree-busy: 1 file not committed",
        "  Go back to it:  locus --worktree busy --continue",
        "  Remove it:      locus worktree remove busy",
    ]
    assert (made.path / "new.txt").is_file()


def test_a_worktree_with_commits_is_kept(repo: Path) -> None:
    made = worktree.create(repo, "done")
    (made.path / "new.txt").write_text("new\n", encoding="utf-8")
    git(made.path, "add", "-A")
    git(made.path, "commit", "-q", "-m", "work")

    said = worktree.finish(made.path)

    assert said[1] == "  branch worktree-done: 1 commit not merged"
    assert made.path.is_dir()


def test_a_worktree_locus_code_did_not_make_is_left_alone(repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "by-hand"
    git(repo, "worktree", "add", "-q", "-b", "by-hand", str(other))

    assert worktree.finish(other) == []
    assert other.is_dir()
    assert worktree.finish(repo) == [], "and the main checkout is never one"
    assert worktree.listing(repo) == []


async def test_a_worktree_another_session_is_open_in_is_left_alone(repo: Path) -> None:
    made = worktree.create(repo, "shared")
    session = await Session.create(cwd=made.path, host=RecordingHost(), model="demo:coder")
    try:
        assert worktree.open_sessions(made.path) == 1
        assert worktree.finish(made.path) == []
        assert made.path.is_dir()
    finally:
        await session.close()

    assert worktree.open_sessions(made.path) == 0
    assert worktree.finish(made.path) == ["Worktree shared removed: nothing was changed in it."]


# --------------------------------------------------- listing, removing --


def test_removing_never_loses_work_without_force(repo: Path) -> None:
    made = worktree.create(repo, "work")
    (made.path / "new.txt").write_text("new\n", encoding="utf-8")

    with pytest.raises(worktree.WorktreeError, match=r"work has 1 file not committed: commit"):
        worktree.remove(repo, "work")
    assert made.path.is_dir()

    git(made.path, "add", "-A")
    git(made.path, "commit", "-q", "-m", "work")
    said = worktree.remove(repo, "work")

    assert not made.path.exists()
    assert said.startswith("Removed the worktree work. Its branch worktree-work is kept")
    assert "git branch -D worktree-work" in said
    assert "worktree-work" in git(repo, "branch", "--list")

    back = worktree.create(repo, "work")
    assert (back.path / "new.txt").is_file(), "the kept branch is what the name comes back to"
    assert "worktree-work was already there" in back.note


def test_force_removes_a_worktree_with_what_it_holds(repo: Path) -> None:
    made = worktree.create(repo, "scrap")
    (made.path / "new.txt").write_text("new\n", encoding="utf-8")
    git(made.path, "add", "-A")
    git(made.path, "commit", "-q", "-m", "work")
    (made.path / "more.txt").write_text("more\n", encoding="utf-8")

    said = worktree.remove(repo, "scrap", force=True)

    assert said == "Removed the worktree scrap and its branch worktree-scrap."
    assert not made.path.exists()
    assert "worktree-scrap" not in git(repo, "branch", "--list")


def test_removing_a_name_that_is_not_a_worktree_says_so(repo: Path) -> None:
    with pytest.raises(worktree.WorktreeError, match="there is no worktree named nope"):
        worktree.remove(repo, "nope")


def test_the_list_says_what_each_worktree_holds(repo: Path) -> None:
    worktree.create(repo, "b-clean")
    changed = worktree.create(repo, "a-changed")
    (changed.path / "new.txt").write_text("new\n", encoding="utf-8")

    found = [
        (w.name, w.branch, held.describe() if held else None) for w, held in worktree.listing(repo)
    ]

    assert found == [
        ("a-changed", "worktree-a-changed", "1 file not committed"),
        ("b-clean", "worktree-b-clean", "no changes"),
    ]


# -------------------------------------------------------- the session --


async def test_a_session_in_a_worktree_knows_it_and_says_so(repo: Path) -> None:
    made = worktree.create(repo, "aware")
    session = await Session.create(cwd=made.path, host=RecordingHost(), model="demo:coder")
    try:
        assert session.status()["worktree"] == f"aware, a worktree of {repo}"
        assert session.status()["branch"] == "worktree-aware"
        assert "# Git worktree" in session.system_prompt
        assert f"The main checkout of the repository is {repo}" in session.system_prompt
        assert "merging is the user's decision" in session.system_prompt
    finally:
        await session.close()

    plain = await Session.create(cwd=repo, host=RecordingHost(), model="demo:coder")
    try:
        assert plain.status()["worktree"] is None
        assert "# Git worktree" not in plain.system_prompt
    finally:
        await plain.close()


# ---------------------------------------------------- the command line --


def test_a_run_that_changes_nothing_leaves_no_worktree_behind(home: Path, repo: Path) -> None:
    done = run(home, repo, "-p", "-w", "peek", "-m", "demo:coder", "read README.md")

    assert done.returncode == 0, done.stderr
    assert "# Demo project" in done.stdout
    where = repo / ".locus" / "worktrees" / "peek"
    assert f"Worktree peek: {where} (new, on branch worktree-peek)" in done.stderr
    assert "Worktree peek removed: nothing was changed in it." in done.stderr
    assert not where.exists()
    assert git(repo, "status", "--porcelain") == ""


def test_a_run_that_changes_something_keeps_its_worktree(home: Path, repo: Path) -> None:
    done = run(
        home, repo, "-p", "--worktree=edit", "--mode", "accept-edits", "-m", "demo:coder",
        "write notes.txt",
    )  # fmt: skip

    assert done.returncode == 0, done.stderr
    where = repo / ".locus" / "worktrees" / "edit"
    assert (where / "notes.txt").is_file()
    assert not (repo / "notes.txt").exists(), "the main checkout is not touched"
    assert f"Worktree edit is kept: {where}" in done.stderr
    assert "branch worktree-edit: 1 file not committed" in done.stderr
    assert "locus --worktree edit --continue" in done.stderr

    listed = run(home, repo, "worktree")
    assert listed.returncode == 0
    assert "edit  worktree-edit  1 file not committed" in listed.stdout

    refused = run(home, repo, "worktree", "remove", "edit")
    assert refused.returncode == 2
    assert "edit has 1 file not committed" in refused.stderr
    assert where.is_dir()

    removed = run(home, repo, "worktree", "remove", "edit", "--force")
    assert removed.returncode == 0
    assert removed.stdout.strip() == "Removed the worktree edit and its branch worktree-edit."
    assert not where.exists()
    assert "No worktrees." in run(home, repo, "worktree", "list").stdout


def test_a_quiet_run_prints_only_what_is_kept(home: Path, repo: Path) -> None:
    done = run(home, repo, "-p", "--quiet", "-w", "hush", "-m", "demo:coder", "read README.md")

    assert done.returncode == 0, done.stderr
    assert "Worktree hush" not in done.stderr, "nothing is left, so nothing is said"
    assert not (repo / ".locus" / "worktrees" / "hush").exists()

    kept = run(
        home, repo, "-p", "--quiet", "-w", "hush", "--mode", "accept-edits", "-m", "demo:coder",
        "write notes.txt",
    )  # fmt: skip
    assert kept.returncode == 0, kept.stderr
    assert "Worktree hush is kept:" in kept.stderr


def test_the_command_the_client_runs_at_exit_finishes_a_worktree(
    home: Path, repo: Path, tmp_path: Path
) -> None:
    # `locus worktree finish <path>`: what the interface is given to run when it closes.
    idle = worktree.create(repo, "idle")
    busy = worktree.create(repo, "busy")
    (busy.path / "new.txt").write_text("new\n", encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    removed = run(home, elsewhere, "worktree", "finish", str(idle.path))
    kept = run(home, elsewhere, "worktree", "finish", str(busy.path))
    unknown = run(home, elsewhere, "worktree", "finish", str(elsewhere))

    assert (removed.returncode, removed.stdout) == (0, "")
    assert removed.stderr == "Worktree idle removed: nothing was changed in it.\n"
    assert not idle.path.exists()
    assert (kept.returncode, kept.stdout) == (0, "")
    assert kept.stderr.splitlines() == [
        f"Worktree busy is kept: {busy.path}",
        "  branch worktree-busy: 1 file not committed",
        "  Go back to it:  locus --worktree busy --continue",
        "  Remove it:      locus worktree remove busy",
    ]
    assert (busy.path / "new.txt").is_file()
    assert (unknown.returncode, unknown.stdout, unknown.stderr) == (0, "", "")
    assert "finish" not in run(home, repo, "worktree", "--help").stdout, "not a command for people"


def test_the_session_starts_in_the_same_folder_of_the_worktree(home: Path, repo: Path) -> None:
    done = run(
        home, repo / "src", "-p", "-w", "deep", "--mode", "accept-edits", "-m", "demo:coder",
        "write here.txt",
    )  # fmt: skip

    assert done.returncode == 0, done.stderr
    assert (repo / ".locus" / "worktrees" / "deep" / "src" / "here.txt").is_file()


def test_outside_a_repository_the_option_is_refused_before_anything_runs(
    home: Path, tmp_path: Path
) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()

    done = run(home, plain, "-p", "-w", "x", "-m", "demo:coder", "read README.md")

    assert done.returncode == 2
    assert "a worktree needs a git repository" in done.stderr
    assert done.stdout == ""


def test_a_name_that_cannot_be_used_is_refused(home: Path, repo: Path) -> None:
    done = run(home, repo, "-p", "--worktree=../up", "-m", "demo:coder", "read README.md")

    assert done.returncode == 2
    assert "cannot be a worktree name" in done.stderr


# ------------------------------------------- moving a session that runs --


def script_of(steps: list[Any]) -> Any:
    """A model that makes the calls in ``steps`` in order, then says the last one."""

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        step = steps[min(len(results), len(steps) - 1)]
        return step(results) if callable(step) else step

    return script


def tool_named(session: Session, name: str) -> Any:
    return next(t for t in session.agent.config.tools if t.name == name)


async def test_the_agent_moves_the_session_into_a_worktree_and_works_there(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = [
        tool_call("enter_worktree", call_id="w1", arguments={"name": "try-it"}),
        tool_call("write", call_id="w2", arguments={"path": "notes.txt", "content": "hello\n"}),
        tool_call("bash", call_id="w3", arguments={"command": "pwd"}),
        text("Done in the worktree."),
    ]
    monkeypatch.setattr(DemoModel, "_script", script_of(steps))
    host = MovingHost()
    session = await Session.create(cwd=repo, host=host, model="demo:coder")
    assert {"enter_worktree", "exit_worktree"} <= set(session._tool_names)

    result = await session.prompt(say("try it in a worktree"))

    there = repo / ".locus" / "worktrees" / "try-it"
    assert result.text == "Done in the worktree."
    assert session.cwd == there and session.meta.cwd == str(there)
    assert session.meta.origin == str(repo) and session.worktree is not None
    assert (there / "notes.txt").read_text(encoding="utf-8") == "hello\n"
    assert not (repo / "notes.txt").exists(), "the checkout it left is untouched"
    (entered,) = host.by_tool("enter_worktree")
    assert entered.title == "Enter worktree(try-it)"
    (ran,) = host.by_tool("bash")
    assert printed(there) in (ran.text or "")
    assert host.moves == [str(there)]
    assert ("info", "Moved into the worktree try-it", str(there)) in host.notices
    # The agent was built again for the folder it is in now.
    assert f"git worktree of its own: {there}, on branch worktree-try-it" in session.system_prompt
    assert session.status()["cwd"] == str(there)
    assert session.status()["worktree"] == f"try-it, a worktree of {repo}"
    await session.close()


async def test_entering_asks_first_and_plan_mode_refuses(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = [
        tool_call("enter_worktree", call_id="w1", arguments={}),
        lambda results: text(results[0]),
    ]
    monkeypatch.setattr(DemoModel, "_script", script_of(steps))
    host = MovingHost(answer="reject_once")
    session = await Session.create(cwd=repo, host=host, model="demo:coder")

    await session.prompt(say("go"))
    assert [r.view.tool for r in host.requests] == ["enter_worktree"]
    assert session.cwd == repo and not (repo / ".locus" / "worktrees").exists()

    await session.set_mode("plan")
    result = await session.prompt(say("go"))
    assert "plan mode" in result.text.lower() and session.cwd == repo
    await session.close()


async def test_the_session_comes_back_and_keeps_or_removes_the_worktree(repo: Path) -> None:
    host = MovingHost()
    session = await Session.create(cwd=repo, host=host, model="demo:coder")
    there = repo / ".locus" / "worktrees" / "side"

    await session.prompt(say("/worktree enter side"))
    assert session.cwd == there and host.moves == [str(there)]
    assert "worktree" in [c.name for c in session.command_infos()]
    (there / "new.txt").write_text("work\n", encoding="utf-8")

    await session.prompt(say("/worktree exit remove"))
    assert session.cwd == there, "it holds work: nothing moved"
    assert host.notices[-1][1] == "Worktree" and "1 file not committed" in host.notices[-1][2]
    assert "/worktree exit discard" in host.notices[-1][2]

    await session.prompt(say("/worktree exit"))
    assert session.cwd == repo and session.meta.origin == "" and session.worktree is None
    assert there.is_dir() and (there / "new.txt").is_file(), "kept"
    assert host.moves[-1] == str(repo)
    assert host.notices[-1][1] == f"Back in {repo}" and "is kept at" in host.notices[-1][2]
    assert "# Git worktree" not in session.system_prompt, "built again for the checkout"

    await session.prompt(say("/worktree enter side"))
    assert session.cwd == there, "an existing name goes back to it"
    await session.prompt(say("/worktree exit discard"))
    assert session.cwd == repo and not there.exists()
    assert "worktree-side" not in git(repo, "branch", "--list")
    await session.close()


async def test_the_agent_cannot_throw_work_away_without_the_person(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    steps = [
        tool_call("enter_worktree", call_id="w1", arguments={"name": "side"}),
        tool_call("write", call_id="w2", arguments={"path": "new.txt", "content": "work\n"}),
        tool_call("exit_worktree", call_id="w3", arguments={"action": "remove"}),
        tool_call(
            "exit_worktree",
            call_id="w4",
            arguments={"action": "remove", "discard_changes": True},
        ),
        lambda results: said.extend(results) or text("Left it."),
    ]
    monkeypatch.setattr(DemoModel, "_script", script_of(steps))
    host = MovingHost(
        answer=lambda request: PermissionReply(option="reject_once", feedback="keep that work")
    )
    session = await Session.create(cwd=repo, host=host, model="demo:coder", mode="auto")

    await session.prompt(say("try and clean up"))

    there = repo / ".locus" / "worktrees" / "side"
    assert said[2].startswith("Error: side has 1 file not committed. Keep it, commit and merge")
    (asked,) = host.requests
    assert asked.view.tool == "exit_worktree", "auto mode ran the rest without asking"
    assert asked.view.raw_input == {"action": "remove", "discard_changes": True}
    assert asked.reason == "it throws away work that is kept nowhere else"
    assert session.cwd == there and (there / "new.txt").is_file()
    await session.close()


async def test_a_session_that_ends_in_a_worktree_it_entered(repo: Path) -> None:
    session = await Session.create(cwd=repo, host=MovingHost(), model="demo:coder")
    await session.prompt(say("/worktree enter clean"))
    assert await session.close() == ["Worktree clean removed: nothing was changed in it."]
    assert not (repo / ".locus" / "worktrees" / "clean").exists()
    assert session.meta.cwd == str(repo)

    session = await Session.create(cwd=repo, host=MovingHost(), model="demo:coder")
    await session.prompt(say("/worktree enter busy"))
    there = repo / ".locus" / "worktrees" / "busy"
    (there / "new.txt").write_text("work\n", encoding="utf-8")
    await session.prompt(say("hello"))  # a session with a turn is one that can be resumed
    said = await session.close()
    assert said[0] == f"Worktree busy is kept: {there}"
    assert said[1] == "  branch worktree-busy: 1 file not committed"
    assert said[2] == f"  Go back to it:  locus --resume {session.id}"

    again = await Session.open(store=session.store, host=MovingHost(), model="demo:coder")
    assert again.cwd == there and again.meta.origin == str(repo), "it opens where it was"
    await again.prompt(say("/worktree exit discard"))
    assert again.cwd == repo
    await again.close()


async def test_a_session_whose_worktree_is_gone_opens_where_it_came_from(repo: Path) -> None:
    session = await Session.create(cwd=repo, host=MovingHost(), model="demo:coder")
    await session.prompt(say("/worktree enter gone"))
    (repo / ".locus" / "worktrees" / "gone" / "new.txt").write_text("work\n", encoding="utf-8")
    await session.prompt(say("hello"))
    await session.close()
    worktree.remove(repo, "gone", force=True)

    host = MovingHost()
    again = await Session.open(store=session.store, host=host, model="demo:coder")
    await again.tell_opening()

    assert again.cwd == repo and again.meta.origin == ""
    assert host.notices[-1][1] == "The worktree this session worked in is gone"
    await again.close()


async def test_moving_twice_and_leaving_what_was_not_entered_are_refused(repo: Path) -> None:
    host = MovingHost()
    session = await Session.create(cwd=repo, host=host, model="demo:coder")

    await session.prompt(say("/worktree exit"))
    assert host.notices[-1][2] == "This session is not in a worktree."
    await session.prompt(say("/worktree"))
    assert host.notices[-1][1] == "This session is in the main checkout"
    await session.prompt(say("/worktree enter one"))
    await session.prompt(say("/worktree enter two"))
    assert "already works in the worktree one" in host.notices[-1][2]
    await session.prompt(say("/worktree"))
    assert host.notices[-1][1] == "In the worktree one" and "no changes" in host.notices[-1][2]
    await session.prompt(say("/worktree sideways"))
    assert host.notices[-1][2].startswith("/worktree takes enter [name] or exit")
    await session.close()

    made = worktree.create(repo, "started")
    started = await Session.create(cwd=made.path, host=host, model="demo:coder")
    await started.prompt(say("/worktree exit"))
    assert "was started in the worktree started" in host.notices[-1][2]
    assert await started.close() == [], "the launcher finishes a worktree a session started in"


async def test_outside_a_repository_there_is_nothing_to_move_into(project: Path) -> None:
    session = await Session.create(cwd=project, host=MovingHost(), model="demo:coder")

    assert "enter_worktree" not in session._tool_names
    assert "worktree" not in [c.name for c in session.command_infos()]
    await session.close()


async def test_a_worktree_keeps_the_notes_of_its_project(repo: Path) -> None:
    session = await Session.create(cwd=repo, host=MovingHost(), model="demo:coder")
    assert session.memory is not None
    session.memory.save("Build", "how to build", "Run make.", "project")
    await session.close()

    made = worktree.create(repo, "notes")
    inside = await Session.create(cwd=made.path, host=MovingHost(), model="demo:coder")

    assert inside.memory is not None
    assert [note.title for note in inside.memory.notes()] == ["Build"]
    await inside.close()


async def test_a_headless_run_that_moved_says_what_is_left(home: Path, repo: Path) -> None:
    prompt = 'json {"tool": "enter_worktree", "args": {}}'
    done = run(home, repo, "-p", "-m", "demo:coder", "--mode", "auto", prompt)

    assert done.returncode == 0, done.stderr
    assert "Now working in a new worktree" in done.stdout
    assert " removed: nothing was changed in it." in done.stderr
    assert not list((repo / ".locus" / "worktrees").iterdir())

    quiet = run(home, repo, "-p", "--quiet", "-m", "demo:coder", "--mode", "auto", prompt)
    assert quiet.returncode == 0 and quiet.stderr == ""


# ------------------------------------------- a worktree for a subagent --


def is_main(model: Any) -> bool:
    system = next((m.content or "" for m in model.received_messages[-1] if m.role == "system"), "")
    return "You are Locus Code" in system


def isolated_task(**more: Any) -> Any:
    arguments = {
        "description": "try the change",
        "prompt": "Add a file named tried.txt.",
        "subagent_type": "general",
        "isolation": "worktree",
        **more,
    }
    return tool_call("task", call_id="t1", arguments=arguments)


async def test_a_subagent_works_in_a_worktree_of_its_own(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, str] = {}

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if is_main(self):
            if not results:
                return isolated_task()
            seen["answer"] = results[0]
            return text("It tried.")
        if not results:
            seen["system"] = next(
                m.content for m in self.received_messages[-1] if m.role == "system"
            )
            seen["offered"] = ",".join(sorted(offered))
            arguments = {"path": "tried.txt", "content": "tried\n"}
            return tool_call("write", call_id="s1", arguments=arguments)
        if len(results) == 1:
            return tool_call("bash", call_id="s2", arguments={"command": "pwd"})
        seen["pwd"] = results[1]
        return text("Wrote tried.txt.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = MovingHost()
    session = await Session.create(cwd=repo, host=host, model="demo:coder")

    result = await session.prompt(say("try it on the side"))

    assert result.text == "It tried."
    (place,) = session._isolated
    assert place.path.parent == repo / ".locus" / "worktrees" and place.name.startswith("agent-")
    assert (place.path / "tried.txt").read_text(encoding="utf-8") == "tried\n"
    assert not (repo / "tried.txt").exists(), "nothing of it is in the session's checkout"
    assert session.cwd == repo and host.moves == [], "the session itself did not move"
    assert printed(place.path) in seen["pwd"]
    assert f"git worktree of your own: {place.path}, on branch {place.branch}" in seen["system"]
    assert "lsp" not in seen["offered"] and "task" not in seen["offered"].split(",")
    assert {"read", "write", "bash", "wait_shell"} <= set(seen["offered"].split(","))
    answer = seen["answer"]
    assert answer.startswith("Wrote tried.txt.\n\n[It worked in a git worktree of its own: ")
    assert f"{place.path}, on branch {place.branch}, which holds 1 file not committed" in answer
    assert f"`git merge {place.branch}`" in answer
    assert answer.rstrip().endswith("pass task_id to continue this subagent's conversation]")
    # The worktree was asked for before it was made, and what the subagent did
    # in it was asked for and shown like any other call of the session.
    # (`pwd` only reads, so it runs without a question, as it does in the session.)
    assert [request.view.tool for request in host.requests] == ["task", "write"]
    assert {view.tool for view in host.tools.values()} >= {"task", "write", "bash"}
    (written,) = host.by_tool("write")
    assert written.diffs and written.diffs[0].new == "tried\n", "its diff reaches the view"
    await session.close()


async def test_a_worktree_a_subagent_left_nothing_in_is_removed(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("Nothing to change.")
        if "again" in prompt:
            if not results:
                task_id = answers[0].split("task_id=")[1].split(",")[0]
                return isolated_task(task_id=task_id, isolation="")
            answers.append(results[0])
            return text("Asked again.")
        if not results:
            return isolated_task()
        answers.append(results[0])
        return text("It looked.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=repo, host=MovingHost(), model="demo:coder")

    await session.prompt(say("look on the side"))

    (place,) = session._isolated
    assert "left nothing there" in answers[0] and "The worktree was removed." in answers[0]
    assert not place.path.exists()
    assert place.branch not in git(repo, "branch", "--list")

    await session.prompt(say("ask it again"))
    assert "left nothing there" in answers[1], "it got its worktree back, and it is gone again"
    assert not place.path.exists()
    await session.close()


async def test_a_background_subagent_in_a_worktree_reports_where_it_worked(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if is_main(self):
            return text("Started.") if results else isolated_task(background=True)
        if not results:
            arguments = {"path": "tried.txt", "content": "tried\n"}
            return tool_call("write", call_id="s1", arguments=arguments)
        return text("Wrote tried.txt.")

    monkeypatch.setattr(DemoModel, "_script", script)

    class Staying(MovingHost):
        interactive = True

    host = Staying()
    session = await Session.create(cwd=repo, host=host, model="demo:coder")

    await session.prompt(say("try it in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)

    (started,) = host.by_tool("task")
    assert "in a worktree of its own" in (started.text or started.summary or "")
    (place,) = session._isolated
    assert place.background and (place.path / "tried.txt").is_file()
    assert job.result.startswith("Wrote tried.txt.\n\n[It worked in a git worktree of its own: ")
    await session.close()


async def test_outside_a_repository_a_subagent_cannot_be_given_a_worktree(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("Done.")
        if not results:
            return isolated_task()
        if len(results) == 1:
            return isolated_task(isolation="container")
        said.extend(results)
        return text("No worktree here.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=MovingHost(), model="demo:coder")
    task = tool_named(session, "task")
    assert 'Set `isolation` to "worktree"' not in task.description

    await session.prompt(say("try it on the side"))

    assert said[0].startswith("refused: this project is not a git repository")
    assert said[1] == "unknown isolation 'container': it is \"worktree\" or empty"
    await session.close()
