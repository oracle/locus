# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session in a git worktree of its own: ``--worktree``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import RecordingHost
from locus_code.engine import worktree
from locus_code.engine.session import Session

SRC = Path(__file__).resolve().parents[1] / "src"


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
        "  Go back to it:  locus-code --worktree busy --continue",
        "  Remove it:      locus-code worktree remove busy",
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
    assert "locus-code --worktree edit --continue" in done.stderr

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
