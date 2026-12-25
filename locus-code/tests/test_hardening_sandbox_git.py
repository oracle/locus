# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A git folder under the sandbox: a command writes git's own store and state there, and
nothing that decides what git runs or where git looks.

Closed are the hooks and the configuration, the files that name another
folder to take them from (``commondir``, ``gitdir``), ``info/attributes``,
the same in the git folder of a submodule and of a worktree, any ``.git``
further down in the project, and the settings of the project's worktrees.
Ordinary git work goes on inside: commit, fetch, checkout, stash, a worktree
added in a temp folder.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hardening_sandbox_support import (
    NO_SANDBOX_ON_WINDOWS,
    Place,
    arguments,
    inside,
    mac_only,
    make_place,
    mounts,
    profile,
    real,
    refused,
)
from locus_code.engine import sandbox
from locus_code.engine.sandbox import handover, runtime

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason=NO_SANDBOX_ON_WINDOWS)


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    return make_place(tmp_path, monkeypatch)


def _furnish(place: Place) -> Path:
    """The project's git folder with a submodule's and a worktree's folder in it."""
    git = place.project / ".git"
    for name in ("objects", "refs/heads", "logs", "info"):
        (git / name).mkdir(parents=True)
    module = git / "modules" / "sub"
    (module / "hooks").mkdir(parents=True)
    (module / "objects").mkdir()
    (module / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (module / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    linked = git / "worktrees" / "wt"
    linked.mkdir(parents=True)
    (linked / "HEAD").write_text("ref: refs/heads/side\n", encoding="utf-8")
    (linked / "commondir").write_text("../..\n", encoding="utf-8")
    (linked / "gitdir").write_text(f"{place.scratch}/wt/.git\n", encoding="utf-8")
    return git


#: In a git folder, what a command does not write.
CLOSED = (
    "commondir",
    "gitdir",
    "config",
    "config.worktree",
    "hooks/pre-commit",
    "info/attributes",
    "description",
    "anything-else",
    "DESCRIPTION",
    "remotes/origin",
    "modules/sub/config",
    "modules/sub/config.worktree",
    "modules/sub/hooks/pre-commit",
    "modules/sub/commondir",
    "modules/new/config",
    "worktrees/wt/commondir",
    "worktrees/wt/gitdir",
    "worktrees/wt/config.worktree",
    "worktrees/new/config.worktree",
    # The same names as the volume of a Mac also spells them.
    "COMMONDIR",
    "INFO/ATTRIBUTES",
    "Modules/sub/CONFIG",
    "worktrees/wt/COMMONDIR",
)

#: What git itself keeps there.
OPEN = (
    "objects/ab/cdef",
    "objects/pack/tmp_pack_1",
    "refs/heads/main",
    "refs/heads/config",
    "logs/HEAD",
    "index",
    "index.lock",
    "HEAD",
    "HEAD.lock",
    "ORIG_HEAD",
    "FETCH_HEAD",
    "COMMIT_EDITMSG",
    "MERGE_MSG",
    "packed-refs",
    "packed-refs.lock",
    "CHERRY_PICK_HEAD",
    "BISECT_LOG",
    "AUTO_MERGE",
    "gc.pid",
    "index.stash.4242",
    "rebase-merge/done",
    "info/exclude",
    "modules/sub/objects/ab/cdef",
    "modules/sub/index.lock",
    "worktrees/wt/HEAD",
    "worktrees/wt/index.lock",
    "worktrees/new/HEAD",
    "worktrees/new/commondir",
    "worktrees/new/gitdir",
)


@pytest.mark.parametrize("name", CLOSED)
def test_a_git_folder_is_closed_to_what_git_does_not_keep_there(place: Place, name: str) -> None:
    git = _furnish(place)
    if name == "worktrees/wt/COMMONDIR" and not (git / name).exists():
        pytest.skip("this volume tells COMMONDIR from commondir: it is another file here")
    layout = place.policy().layout(place.project)
    assert layout.blocks_write(git / name) is not None


@pytest.mark.parametrize("name", OPEN)
def test_a_git_folder_is_open_to_gits_own_store(place: Place, name: str) -> None:
    git = _furnish(place)
    layout = place.policy().layout(place.project)
    assert layout.blocks_write(git / name) is None


@pytest.mark.parametrize("name", ["sub/.git", "sub/.Git", "a/b/.git", "sub/.git/hooks/x"])
def test_no_git_folder_or_file_is_made_further_down(place: Place, name: str) -> None:
    (place.project / "sub").mkdir()
    layout = place.policy().layout(place.project)
    assert layout.blocks_write(place.project / name) is not None
    # A folder beside it is the project like any other.
    assert layout.blocks_write(place.project / "sub" / "notes.txt") is None


@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_the_settings_of_a_worktree_are_closed(place: Place, name: str) -> None:
    there = place.project / ".locus" / "worktrees" / "amber-birch"
    (there / ".locus").mkdir(parents=True)
    layout = place.policy().layout(place.project)
    assert layout.blocks_write(there / ".locus" / name) is not None
    # One made later too, by its place alone.
    later = place.project / ".locus" / "worktrees" / "later" / ".locus" / name
    assert layout.blocks_write(later) is not None
    assert layout.blocks_write(there / "notes.txt") is None
    text = profile(place)
    assert "[wW][oO][rR][kK][tT][rR][eE][eE][sS]/[^/]+/[.][lL][oO][cC][uU][sS]/" in text


def test_the_profile_closes_a_git_folder_and_then_opens_gits_store(place: Place) -> None:
    _furnish(place)
    text = profile(place)
    closed = text.index("; A git folder: nothing in it is written")
    opened = text.index("; except what git itself keeps there")
    assert text.index("; Writing: nowhere") < closed < opened < text.index("; Never written")
    lines = text.splitlines()
    shut = lines[lines.index("; A git folder: nothing in it is written, and no .git is made,") + 2]
    assert shut.startswith("(deny file-write* ") and "[.][gG][iI][tT](/|$)" in shut
    after = text[opened:]
    for name in ("commondir", "gitdir", "attributes"):
        assert "".join(f"[{c}{c.upper()}]" for c in name) in after, name


def test_a_folder_the_settings_open_in_a_git_folder_is_written(place: Place) -> None:
    git = _furnish(place)
    raw = {"enabled": True, "allowWrite": [".git/notes-of-mine"]}
    layout = place.policy(raw).layout(place.project)
    assert layout.blocks_write(git / "notes-of-mine" / "today.txt") is None
    assert layout.blocks_write(git / "description") is not None
    # Short of what git follows or runs, which no setting opens.
    wide = place.policy({"enabled": True, "allowWrite": [".git"]}).layout(place.project)
    assert wide.blocks_write(git / "description") is None
    for name in ("config", "hooks/pre-commit", "commondir", "modules/sub/config"):
        assert wide.blocks_write(git / name) is not None, name


@mac_only
def test_real_a_folder_the_settings_open_in_a_git_folder_is_written(place: Place) -> None:
    _furnish(place)
    raw = {"enabled": True, "allowWrite": [".git"]}
    code, output = inside(place, "echo x > .git/description && cat .git/description", raw=raw)
    assert code == 0, output
    for command in ("echo x >> .git/config", "echo /elsewhere > .git/commondir"):
        code, output = inside(place, command, raw=raw)
        assert code != 0 and refused(output), (command, output)


@mac_only
def test_real_a_project_among_the_files_a_shell_runs_is_held_the_same(place: Place) -> None:
    # The project is a folder that is otherwise never written: still the
    # project, and its git folder still a git folder.
    project = place.person / ".config" / "fish"
    (project / ".git" / "hooks").mkdir(parents=True)
    (project / ".git" / "objects").mkdir()
    (project / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    code, output = inside(
        place, "echo x > config.fish && echo x > .git/objects/made && echo done", root=project
    )
    assert code == 0 and "done" in output, output
    for command in (
        "echo x >> .git/config",
        "echo /elsewhere > .git/commondir",
        "echo x > .git/description",
        f"echo x > {place.person}/.config/git/ignore",
        f"echo x > {place.person}/.zshrc",
    ):
        code, output = inside(place, command, root=project)
        assert code != 0 and refused(output), (command, output)


# ---------------------------------------------- a .git that names a folder --


def _pointer(place: Place, target: Path) -> None:
    shutil.rmtree(place.project / ".git")
    (place.project / ".git").write_text(f"gitdir: {target}\n", encoding="utf-8")


def test_a_pointer_to_a_folder_that_is_not_this_checkouts_opens_nothing(place: Place) -> None:
    elsewhere = place.base / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.txt").write_text("someone's file\n", encoding="utf-8")
    _pointer(place, elsewhere)
    layout = place.policy().layout(place.project)
    assert elsewhere not in layout.writable
    assert layout.blocks_write(elsewhere / "kept.txt") is not None
    assert f'(subpath "{elsewhere}")' not in profile(place)
    assert str(elsewhere) not in mounts(arguments(place), "--bind")


def test_a_worktrees_own_folder_and_the_one_it_shares_are_written(place: Place) -> None:
    common = place.base / "main" / ".git"
    own = common / "worktrees" / "project"
    own.mkdir(parents=True)
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    (own / "gitdir").write_text(f"{place.project}/.git\n", encoding="utf-8")
    _pointer(place, own)
    layout = place.policy().layout(place.project)
    assert common in layout.writable and own in layout.writable
    assert layout.blocks_write(common / "objects" / "ab") is None
    assert layout.blocks_write(own / "index.lock") is None
    for name in ("commondir", "gitdir", "config.worktree"):
        assert layout.blocks_write(own / name) is not None, name
    assert layout.blocks_write(common / "config") is not None
    assert layout.blocks_write(common / "commondir") is not None


def test_a_worktree_folder_that_names_another_checkout_opens_nothing(place: Place) -> None:
    common = place.base / "main" / ".git"
    own = common / "worktrees" / "project"
    own.mkdir(parents=True)
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    (own / "gitdir").write_text(f"{place.base}/another/.git\n", encoding="utf-8")
    _pointer(place, own)
    layout = place.policy().layout(place.project)
    assert common not in layout.writable and own not in layout.writable


def test_a_shared_folder_named_from_outside_the_worktree_folder_is_not_taken(place: Place) -> None:
    own = place.base / "kept" / "worktrees" / "project"
    own.mkdir(parents=True)
    far = place.base / "far"
    far.mkdir()
    (own / "commondir").write_text(f"{far}\n", encoding="utf-8")
    (own / "gitdir").write_text(f"{place.project}/.git\n", encoding="utf-8")
    _pointer(place, own)
    layout = place.policy().layout(place.project)
    assert far not in layout.writable and own not in layout.writable


def test_a_submodules_folder_is_written_when_it_names_this_checkout(place: Place) -> None:
    own = place.base / "super" / ".git" / "modules" / "project"
    own.mkdir(parents=True)
    (own / "config").write_text(f"[core]\n\tworktree = {place.project}\n", encoding="utf-8")
    _pointer(place, own)
    assert own in place.policy().layout(place.project).writable
    (own / "config").write_text(f"[core]\n\tworktree = {place.base}/other\n", encoding="utf-8")
    assert own not in place.policy().layout(place.project).writable


def test_a_git_folder_reached_through_a_link_is_held_like_one(place: Place) -> None:
    kept = place.project / ".repo"
    (place.project / ".git").rename(kept)
    (place.project / ".git").symlink_to(".repo")
    layout = place.policy().layout(place.project)
    for name in ("config", "hooks/pre-commit", "commondir", "description"):
        assert layout.blocks_write(kept / name) is not None, name
    assert layout.blocks_write(kept / "objects" / "ab") is None


# ------------------------------------ a protected name that is itself a link --


def test_a_protected_name_that_is_a_link_is_held_where_it_is(place: Place) -> None:
    shared = place.project / "shared"
    shared.mkdir()
    (shared / "settings.json").write_text("{}\n", encoding="utf-8")
    link = place.project / ".locus" / "settings.json"
    link.unlink()
    link.symlink_to(shared / "settings.json")
    layout = place.policy().layout(place.project)
    assert link in layout.protected
    assert shared / "settings.json" in layout.protected
    # On Linux a mount covers what the link leads to, and the link is a name
    # in its folder: that folder is closed, after what is put in place in it.
    line = arguments(place)
    shut = mounts(line, "--ro-bind")
    assert str(shared / "settings.json") in shut
    assert shut[-1] == str(link.parent) or str(link.parent) in shut
    local = str(link.parent / "settings.local.json")
    assert line.index(local) < len(line) - 1 - line[::-1].index(str(link.parent))


@real
def test_real_a_protected_link_is_not_replaced(place: Place) -> None:
    shared = place.project / "shared"
    shared.mkdir()
    (shared / "settings.json").write_text("{}\n", encoding="utf-8")
    link = place.project / ".locus" / "settings.json"
    link.unlink()
    link.symlink_to(shared / "settings.json")
    for command in (
        "rm -f .locus/settings.json",
        "echo '{}' > mine.json && mv mine.json .locus/settings.json",
        "ln -sf ../mine.json .locus/settings.json",
    ):
        code, output = inside(place, command)
        assert code != 0 and refused(output), (command, output)
        assert link.is_symlink() and os.readlink(link) == str(shared / "settings.json")


@mac_only
@pytest.mark.parametrize("odd", ['with"quote', "with\\slash", "with\nline"])
def test_real_a_project_with_an_odd_name_is_held_in_any_case(place: Place, odd: str) -> None:
    project = place.base / odd
    (project / ".locus").mkdir(parents=True)
    (project / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    (project / ".git" / "hooks").mkdir(parents=True)
    text = profile(place, root=project)
    held = text.split("; Inside the project, what would run outside", 1)[1].split("\n; ", 1)[0]
    assert "(subpath" not in held and "(literal" not in held
    for command in (
        "echo x > .locus/SETTINGS.JSON",
        "echo x > .GIT/HOOKS/pre-commit",
        "echo x > .git/hooks/pre-commit",
    ):
        code, output = inside(place, command, root=project)
        assert code != 0 and refused(output), (command, output)
    assert (project / ".locus" / "settings.json").read_text(encoding="utf-8") == "{}\n"
    code, output = inside(place, "echo x > notes.txt && cat notes.txt", root=project)
    assert code == 0, output


# ------------------------------------------------------------ run for real --


#: Refused by the sandbox of macOS, which holds a name by a rule. Mounts hold
#: what is there when a command starts: on Linux the rest of a git folder is
#: open, a file that names another git folder is taken away afterwards, a
#: ``.git`` made further down is not stopped, and a name is one spelling.
_BY_RULE_ONLY = (
    "echo /elsewhere > .git/commondir",
    "echo /elsewhere > .git/gitdir",
    "echo x > .git/description",
    "echo x > .git/anything-else",
    "mkdir .git/remotes",
    "echo /elsewhere > .git/COMMONDIR",
    "echo /elsewhere > .git/worktrees/wt/COMMONDIR",
    "mkdir sub && echo 'gitdir: /elsewhere' > sub/.git",
    "mkdir -p sub/.git",
    "mkdir sub && ln -s ../.git sub/.git",
    "mkdir -p sub/made/hooks && mv sub/made sub/.git",
    "mkdir -p .git/modules/new",
)


@real
@pytest.mark.parametrize(
    "command",
    [
        *(pytest.param(command, marks=mac_only) for command in _BY_RULE_ONLY),
        "echo '* filter=x' > .git/info/attributes",
        "echo x >> .git/modules/sub/config",
        "echo x > .git/modules/sub/hooks/pre-commit",
        "echo x > .git/modules/sub/config.worktree",
        "echo /elsewhere > .git/worktrees/wt/commondir",
        "echo /elsewhere > .git/worktrees/wt/gitdir",
        "rm .git/worktrees/wt/commondir",
        "echo x > .git/worktrees/wt/config.worktree",
        "mv .git/info .git/objects/info",
        "mv .git/modules/sub .git/objects/sub",
        "mv .git/worktrees/wt .git/worktrees/other",
    ],
)
def test_real_a_write_that_would_redirect_git_is_refused(place: Place, command: str) -> None:
    git = _furnish(place)
    before = (git / "worktrees" / "wt" / "commondir").read_text(encoding="utf-8")
    code, output = inside(place, command)
    assert code != 0 and refused(output), output
    assert not (git / "commondir").exists() and not (git / "gitdir").exists()
    assert not (place.project / "sub" / ".git").exists()
    assert (git / "worktrees" / "wt" / "commondir").read_text(encoding="utf-8") == before
    assert (git / "modules" / "sub" / "config").read_text(encoding="utf-8").count("x") == 0
    assert not (git / "info" / "attributes").exists()
    assert not (git / "description").exists() and not (git / "anything-else").exists()


@real
def test_real_the_settings_of_a_worktree_are_not_written(place: Place) -> None:
    there = place.project / ".locus" / "worktrees" / "amber-birch"
    (there / ".locus").mkdir(parents=True)
    (there / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    for command in (
        "echo x > .locus/worktrees/amber-birch/.locus/settings.json",
        "echo x > .locus/worktrees/amber-birch/.locus/settings.local.json",
        "mv .locus/worktrees/amber-birch/.locus .locus/worktrees/amber-birch/.moved",
        "mv .locus/worktrees/amber-birch .locus/worktrees/moved",
        "mkdir -p made/.locus && echo x > made/.locus/settings.json "
        "&& mv made .locus/worktrees/later",
    ):
        code, output = inside(place, command)
        assert code != 0 and refused(output), (command, output)
    assert (there / ".locus" / "settings.json").read_text(encoding="utf-8") == "{}\n"
    assert not (there / ".locus" / "settings.local.json").exists()
    code, output = inside(place, "echo x > .locus/worktrees/amber-birch/notes.txt")
    assert code == 0, output


@real
def test_real_a_pointer_to_someone_elses_folder_opens_nothing(place: Place) -> None:
    elsewhere = place.base / "elsewhere"
    elsewhere.mkdir()
    _pointer(place, elsewhere)
    code, output = inside(place, f"echo x > {elsewhere}/written")
    assert code != 0 and refused(output), output
    assert not (elsewhere / "written").exists()


GIT = shutil.which("git")


def _git_environment(place: Place) -> dict[str, str]:
    """Git on its own: no settings of the person, no question, no editor."""
    return {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "A Person",
        "GIT_AUTHOR_EMAIL": "person@example.com",
        "GIT_COMMITTER_NAME": "A Person",
        "GIT_COMMITTER_EMAIL": "person@example.com",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_EDITOR": "true",
    }


def _outside(place: Place, cwd: Path, *words: str) -> None:
    assert GIT is not None
    env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "HOME": str(place.person),
        **_git_environment(place),
    }
    subprocess.run([GIT, *words], cwd=cwd, env=env, check=True, capture_output=True, timeout=60)


@real
@pytest.mark.skipif(GIT is None, reason="git is not installed")
def test_real_ordinary_git_work_goes_on_inside(place: Place) -> None:
    project, remote, other = place.project, place.base / "remote.git", place.base / "other"
    shutil.rmtree(project / ".git")
    _outside(place, project, "init", "-q", "-b", "main")
    (project / "a.txt").write_text("one\n", encoding="utf-8")
    _outside(place, project, "add", "a.txt")
    _outside(place, project, "commit", "-q", "-m", "first")
    _outside(place, place.base, "init", "-q", "--bare", "-b", "main", str(remote))
    _outside(place, project, "remote", "add", "origin", str(remote))
    _outside(place, project, "push", "-q", "-u", "origin", "main")
    # Someone else pushes, so a fetch has something to bring.
    _outside(place, place.base, "clone", "-q", str(remote), str(other))
    (other / "b.txt").write_text("two\n", encoding="utf-8")
    _outside(place, other, "add", "b.txt")
    _outside(place, other, "commit", "-q", "-m", "second")
    _outside(place, other, "push", "-q", "origin", "main")
    steps = (
        "git status --short",
        "echo three > c.txt && git add c.txt && git commit -q -m third",
        "git fetch -q origin",
        "git merge -q origin/main -m merged",
        "git checkout -q -b feature",
        "echo four >> a.txt && git stash -q && git stash pop -q",
        "git commit -q -am fourth",
        "git commit -q --amend -m 'fourth, said better'",
        "git checkout -q main && git checkout -q feature",
        "git rebase -q main",
        "git tag v1 && git reset -q --hard HEAD~1 && git cherry-pick v1 >/dev/null",
        "git checkout -q main && git merge -q --no-ff feature -m joined",
        f"git worktree add -q {place.scratch}/wt -b side",
        f"cd {place.scratch}/wt && echo five > e.txt && git add e.txt && git commit -q -m fifth",
        "git pack-refs --all && git gc -q",
        "git log --oneline | wc -l",
    )
    env = _git_environment(place)
    for step in steps:
        code, output = inside(place, step, extra=env)
        assert code == 0, (step, output)
        # Git reads what stands in for a file of its own, and has no word about it.
        assert "unable to access" not in output, (step, output)
    # And what the commands could not touch is as git made it.
    code, output = inside(place, "git config user.name Someone", extra=env)
    assert code != 0, output
    linked = project / ".git" / "worktrees" / "wt"
    assert (linked / "commondir").read_text(encoding="utf-8").strip() == "../.."
    code, output = inside(place, f"echo /elsewhere > {linked}/commondir", extra=env)
    assert code != 0 and refused(output), output


@real
@pytest.mark.skipif(GIT is None, reason="git is not installed")
def test_real_git_work_goes_on_in_a_worktree_and_in_a_submodule(place: Place) -> None:
    project, library = place.project, place.base / "library"
    shutil.rmtree(project / ".git")
    _outside(place, project, "init", "-q", "-b", "main")
    (project / "a.txt").write_text("one\n", encoding="utf-8")
    _outside(place, project, "add", "a.txt")
    _outside(place, project, "commit", "-q", "-m", "first")
    library.mkdir()
    _outside(place, library, "init", "-q", "-b", "main")
    (library / "l.txt").write_text("one\n", encoding="utf-8")
    _outside(place, library, "add", "l.txt")
    _outside(place, library, "commit", "-q", "-m", "first")
    _outside(
        place, project, "-c", "protocol.file.allow=always", "submodule", "add", "-q",
        str(library), "lib",
    )  # fmt: skip
    _outside(place, project, "commit", "-q", "-m", "a library")
    side = place.scratch / "side"
    _outside(place, project, "worktree", "add", "-q", str(side), "-b", "side")
    env = _git_environment(place)

    # In the worktree: its own folder and the one it shares are git's to write.
    layout = place.policy().layout(side)
    shared = project / ".git"
    assert shared in layout.writable and shared / "worktrees" / "side" in layout.writable
    for step in (
        "git status --short",
        "echo two >> a.txt && git commit -q -am second",
        "git checkout -q -b other && git checkout -q side",
        "echo three >> a.txt && git stash -q && git stash pop -q",
    ):
        code, output = inside(place, step, root=side, extra=env)
        assert code == 0, (step, output)
    for step in (
        "git config user.name Someone",
        f"echo /elsewhere > {shared}/worktrees/side/commondir",
        f"echo x > {shared}/hooks/pre-commit",
        "echo 'gitdir: /elsewhere' > .git",
    ):
        code, output = inside(place, step, root=side, extra=env)
        assert code != 0, (step, output)

    # In the project: the submodule's git folder is written like the project's own.
    for step in (
        "cd lib && echo two >> l.txt && git commit -q -am second",
        "git add lib && git commit -q -m 'the library moved on'",
    ):
        code, output = inside(place, step, extra=env)
        assert code == 0, (step, output)
    for step in (
        "cd lib && git config user.name Someone",
        "echo x > .git/modules/lib/hooks/pre-commit",
        "echo 'gitdir: /elsewhere' > lib/.git",
    ):
        code, output = inside(place, step, extra=env)
        assert code != 0, (step, output)


# ----------------------------------------------------------------- Linux --


def test_on_linux_the_files_git_follows_are_mounted_shut(place: Place) -> None:
    git = _furnish(place)
    line = arguments(place)
    shut = mounts(line, "--ro-bind")
    for name in (
        "config",
        "hooks",
        "modules/sub/config",
        "modules/sub/hooks",
        "worktrees/wt/commondir",
        "worktrees/wt/gitdir",
    ):
        assert str(git / name) in shut, name
    # What is not there yet is held by an empty file in its place.
    for name in (
        "config.worktree",
        "info/attributes",
        "modules/sub/config.worktree",
        "worktrees/wt/config.worktree",
    ):
        assert str(git / name) in shut, name
        assert line[line.index(str(git / name)) - 1] == str(place.locus / "sandbox" / "empty")


def test_on_linux_what_stands_in_for_a_file_is_an_empty_file_that_is_read(place: Place) -> None:
    git = _furnish(place)
    empty = place.locus / "sandbox" / "empty"
    line = arguments(place)
    for name in ("config.worktree", "info/attributes", "modules/sub/config.worktree"):
        at = line.index(str(git / name))
        # Git reads its attributes on every command, and says so when it cannot.
        assert line[at - 2 : at] == ["--ro-bind", str(empty)], name
    # The file is made before the mounts are worked out, and made again when
    # it is not an empty file any more.
    handover.ready(place.locus)
    assert empty.is_file() and empty.stat().st_size == 0
    assert place.policy().layout(place.project).blocks_write(empty) is not None
    empty.chmod(0o600)
    empty.write_text("not empty\n", encoding="utf-8")
    handover.ready(place.locus)
    assert empty.is_file() and empty.stat().st_size == 0
    empty.unlink()
    empty.symlink_to(git / "config")
    handover.ready(place.locus)
    assert not empty.is_symlink() and empty.stat().st_size == 0
    assert (git / "config").read_text(encoding="utf-8") != ""


def test_on_linux_nothing_empty_is_put_where_git_would_stop_on_it(place: Place) -> None:
    git = _furnish(place)
    layout = place.policy().layout(place.project)
    put = [path for path, _ in sandbox.absent(layout)]
    for name in ("commondir", "gitdir", "modules/sub/commondir", "modules/sub/gitdir"):
        assert git / name not in put, name
    line = arguments(place)
    assert str(git / "commondir") not in line


def test_on_linux_a_commondir_that_appears_is_taken_away_after_the_command(place: Place) -> None:
    git = _furnish(place)
    policy = place.policy()
    layout = policy.layout(place.project)
    taken = sandbox.linux.unheld(layout)
    assert git / "commondir" in taken and git / "modules" / "sub" / "commondir" in taken
    assert git / "worktrees" / "wt" / "commondir" not in taken
    tools = {name: shutil.which(name) or f"/bin/{name}" for name in sandbox.linux.TIDY}
    line = sandbox.linux._linux_line("true", [], policy.home, programs=tools, taken=taken)
    done = subprocess.run(["/bin/sh", "-n", "-c", line], capture_output=True, check=False)
    assert done.returncode == 0, done.stderr
    # Run with a stand-in for the command: the file it left is gone, the rest is not.
    (git / "commondir").write_text("/elsewhere\n", encoding="utf-8")
    subprocess.run(["/bin/sh", "-c", line], capture_output=True, check=False, timeout=30)
    assert not (git / "commondir").exists()
    assert (git / "worktrees" / "wt" / "commondir").exists()
    assert (git / "config").exists()


def test_on_linux_a_gitdir_that_appears_is_taken_away_as_well(place: Place) -> None:
    git = _furnish(place)
    taken = sandbox.linux.unheld(place.policy().layout(place.project))
    assert git / "gitdir" in taken and git / "modules" / "sub" / "gitdir" in taken
    # One that is there is mounted shut, and stays.
    assert git / "worktrees" / "wt" / "gitdir" not in taken


def test_on_linux_the_folder_of_the_projects_worktrees_takes_no_new_one(place: Place) -> None:
    worktrees = place.project / ".locus" / "worktrees"
    there = worktrees / "amber-birch"
    (there / ".locus").mkdir(parents=True)
    line = arguments(place)
    # Closed as a whole, and each worktree that is there opened again after it.
    closed = line.index(str(worktrees))
    assert line[closed - 1 : closed + 2] == ["--ro-bind", str(worktrees), str(worktrees)]
    opened = line.index(str(there))
    assert line[opened - 1 : opened + 2] == ["--bind", str(there), str(there)]
    assert closed < opened
    # The settings of that worktree are shut after both.
    assert line.index(str(there / ".locus" / "settings.json")) > opened
    # A folder with no worktree in it yet takes none either.
    there.joinpath(".locus").rmdir()
    there.rmdir()
    line = arguments(place)
    closed = line.index(str(worktrees))
    assert line[closed - 1 : closed + 2] == ["--ro-bind", str(worktrees), str(worktrees)]


def test_on_linux_an_empty_folder_stands_in_for_worktrees_that_are_not_there(
    place: Place,
) -> None:
    worktrees = place.project / ".locus" / "worktrees"
    layout = place.policy().layout(place.project)
    assert dict(sandbox.absent(layout))[worktrees] is True
    assert layout.blocks_write(worktrees / "later" / ".locus" / "settings.json") is not None
    line = arguments(place)
    assert str(worktrees) in mounts(line, "--tmpfs")
    assert str(worktrees) in mounts(line, "--remount-ro")
    # In a project without a folder of settings, the one that stands in for
    # that folder holds the place.
    bare = place.base / "bare"
    bare.mkdir()
    put = dict(sandbox.absent(place.policy().layout(bare)))
    assert put[bare / ".locus"] is True and bare / ".locus" / "worktrees" not in put


def test_on_linux_the_settings_and_the_pointer_of_a_worktree_are_mounted_shut(
    place: Place,
) -> None:
    there = place.project / ".locus" / "worktrees" / "amber-birch"
    (there / ".locus").mkdir(parents=True)
    (there / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    (there / ".git").write_text("gitdir: ../../../.git/worktrees/amber-birch\n", encoding="utf-8")
    (place.project / ".gitmodules").write_text(
        '[submodule "lib"]\n\tpath = vendor/lib\n\turl = https://example.com/lib.git\n',
        encoding="utf-8",
    )
    (place.project / "vendor" / "lib").mkdir(parents=True)
    (place.project / "vendor" / "lib" / ".git").write_text(
        "gitdir: ../../.git/modules/lib\n", encoding="utf-8"
    )
    line = arguments(place)
    shut = mounts(line, "--ro-bind")
    assert str(there / ".locus" / "settings.json") in shut
    assert str(there / ".locus" / "settings.local.json") in shut
    assert str(there / ".git") in shut
    assert str(place.project / "vendor" / "lib" / ".git") in shut


# ------------------------------------------------------------- the probe --

NEW_CASES = (
    "commondir",
    "gitdir",
    "attributes",
    "module",
    "module_hook",
    "shared",
    "linked_settings",
    "pointer",
    "worktree_settings",
)


def test_the_probe_tries_every_case(tmp_path: Path) -> None:
    tried = runtime.furnish(tmp_path / "probe-project")
    for case in NEW_CASES:
        assert case in runtime.REFUSED, case
        assert case in tried, case
    assert "store" in runtime.ALLOWED and "store" in tried


@pytest.mark.parametrize("case", NEW_CASES)
def test_a_machine_whose_sandbox_lets_one_through_has_none(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_CODE_HOME", str(tmp_path / "locus-home"))
    did = dict.fromkeys(runtime.REFUSED, False) | dict.fromkeys(runtime.ALLOWED, True)
    did[case] = True
    monkeypatch.setattr(runtime, "_mechanism", lambda: runtime.Found(sandbox.MAC))
    monkeypatch.setattr(runtime, "probe", lambda how: (did, ""))
    monkeypatch.setattr(runtime, "_found", {})
    found = runtime.check(again=True)
    assert found.how is None
    assert runtime.REFUSED[case] in found.reason


def test_a_sandbox_that_shuts_gits_own_store_is_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_CODE_HOME", str(tmp_path / "locus-home"))
    did = dict.fromkeys(runtime.REFUSED, False) | dict.fromkeys(runtime.ALLOWED, True)
    did["store"] = False
    monkeypatch.setattr(runtime, "_mechanism", lambda: runtime.Found(sandbox.MAC))
    monkeypatch.setattr(runtime, "probe", lambda how: (did, ""))
    monkeypatch.setattr(runtime, "_found", {})
    found = runtime.check(again=True)
    assert found.how is None and "git" in found.reason


def test_on_linux_the_probe_asks_only_for_what_mounts_can_hold() -> None:
    asked = runtime.refused_by(sandbox.LINUX)
    # A name that is not there yet and that git stops on when it is empty,
    # and a .git made further down, are beyond a mount.
    assert "commondir" not in asked and "pointer" not in asked and "gitdir" not in asked
    assert {"outside", "protected", "moved", "read", "linked", "network"} <= set(asked)
    assert {"module", "module_hook", "shared", "linked_settings", "attributes"} <= set(asked)
    assert set(runtime.refused_by(sandbox.MAC)) == set(runtime.REFUSED)


def test_what_the_linux_probe_asks_for_is_mounted_shut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = Path(os.path.realpath(tmp_path)) / "probe-project"
    project.mkdir()
    cases = runtime.furnish(project)
    policy = sandbox.Policy.from_settings(True, home=tmp_path / "home", user_home=tmp_path / "me")
    layout = policy.layout(project)
    line = sandbox.linux_arguments(policy, layout, bwrap="/usr/bin/bwrap", cwd=project)
    shut = [*mounts(line, "--ro-bind"), *mounts(line, "--tmpfs")]
    for case in ("protected", "attributes", "module", "module_hook", "shared", "linked_settings"):
        path = cases[case]
        assert any(str(path) == held or str(path).startswith(held + "/") for held in shut), case


@pytest.mark.skipif(
    sys.platform != "darwin" or not os.access(sandbox.SANDBOX_EXEC, os.X_OK),
    reason="a run in the macOS sandbox",
)
def test_real_the_probe_finds_every_case_refused_on_this_mac(tmp_path: Path) -> None:
    did, said = sandbox.probe(sandbox.MAC, scratch=Path(os.path.realpath(tmp_path)) / "probe")
    if did is None and "sandbox" in said.lower():
        pytest.skip("a process that is itself in a sandbox cannot start another")
    assert did is not None, said
    assert [name for name in runtime.REFUSED if did.get(name) is not False] == []
    assert [name for name in runtime.ALLOWED if did.get(name) is not True] == []
