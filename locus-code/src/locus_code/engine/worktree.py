# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session in a git worktree of its own: ``locus --worktree``, ``/worktree``.

Two sessions in one checkout write the same files. A worktree gives a session
a checkout and a branch of its own, inside the repository
(``.locus/worktrees/<name>``, branch ``worktree-<name>``), made from the commit
the person is on. What the session changes stays on that branch until it is
merged.

A session starts in one (``--worktree``), or moves into one while it runs:
the person with ``/worktree enter``, the agent with ``enter_worktree``. A
session that moved goes back with ``/worktree exit`` or ``exit_worktree``.

When the session ends, a worktree nothing was changed in is removed with its
branch. One that holds changes or commits is kept, and the person is told
where it is and how to go back to it or remove it. Nothing here deletes work
without ``--force``.
"""

from __future__ import annotations

import contextlib
import json
import random
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from locus.tools import tool
from locus.tools.decorator import Tool

from locus_code.engine import oslock
from locus_code.engine.instructions import git_command
from locus_code.engine.winpaths import device_name, on_windows

#: Where worktrees are made, under the top folder of the main checkout.
DIR = Path(".locus") / "worktrees"
BRANCH_PREFIX = "worktree-"

#: Files of the main checkout a worktree is given when git does not carry
#: them: the person's own settings and instructions that are not committed.
CARRIED = (
    Path(".locus") / "settings.json",
    Path(".locus") / "settings.local.json",
    Path("AGENTS.md"),
    Path("LOCUS.md"),
)

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_FIRST = ("amber", "brisk", "calm", "clear", "keen", "quiet", "rapid", "steady", "swift", "warm")
_SECOND = ("birch", "cedar", "delta", "ember", "finch", "harbor", "maple", "otter", "ridge", "wren")


class WorktreeError(Exception):
    """A worktree could not be made, read or removed; the message says why."""


class HoldsWorkError(WorktreeError):
    """A worktree was not removed because it holds work that is nowhere else."""


@dataclass(frozen=True)
class Worktree:
    name: str
    path: Path
    branch: str
    #: The top folder of the repository's main checkout.
    repo: Path
    #: Whether this call made it (``False``: it was already there).
    created: bool = False
    #: Something the person should know about how it was made.
    note: str = ""

    @property
    def ours(self) -> bool:
        """Whether Locus Code made it: only those are removed by it."""
        return self.path.parent == self.repo / DIR


@dataclass(frozen=True)
class State:
    #: Files changed or new, not committed.
    changed: int
    #: Commits that are on no other branch: deleting the branch would lose them.
    commits: int

    @property
    def clean(self) -> bool:
        return not self.changed and not self.commits

    def describe(self) -> str:
        parts = []
        if self.changed:
            parts.append(f"{self.changed} file{'s' if self.changed != 1 else ''} not committed")
        if self.commits:
            parts.append(f"{self.commits} commit{'s' if self.commits != 1 else ''} not merged")
        return ", ".join(parts) or "no changes"


def _run(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        command = git_command(cwd)
    except FileNotFoundError as exc:
        raise WorktreeError(str(exc)) from exc
    try:
        return subprocess.run(
            [*command, *args],
            cwd=cwd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise WorktreeError(f"git {args[0]} did not run: {exc}") from exc


def _git(cwd: Path, *args: str) -> str:
    done = _run(cwd, *args)
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
        reason = said[-1].removeprefix("fatal: ") if said else f"exit {done.returncode}"
        raise WorktreeError(f"git {args[0]}: {reason}")
    return done.stdout.strip()


def _common_dir(cwd: Path) -> Path | None:
    done = _run(cwd, "rev-parse", "--git-common-dir")
    out = done.stdout.strip()
    if done.returncode != 0 or not out:
        return None
    return (cwd / out).resolve()


def main_checkout(cwd: Path) -> Path | None:
    """The top folder of the repository's main checkout, seen from ``cwd``.

    ``cwd`` may be anywhere in that checkout or in one of its worktrees.
    ``None`` outside a repository, and for a repository without a checkout.
    """
    common = _common_dir(cwd)
    if common is None or common.name != ".git":
        return None
    return common.parent


def check_name(name: str) -> str:
    """``name`` when it can be a folder and a branch name, else an error."""
    name = name.strip()
    if not _NAME.fullmatch(name) or ".." in name or name.endswith((".", ".lock")):
        raise WorktreeError(
            f"'{name}' cannot be a worktree name: use letters, digits, '.', '_' and '-', "
            "starting with a letter or a digit (64 at most)"
        )
    if on_windows() and device_name(name):
        raise WorktreeError(
            f"'{name}' cannot be a worktree name: Windows keeps it for a device, "
            "and no folder can have it"
        )
    return name


def _free_name(repo: Path) -> str:
    chooser = random.SystemRandom()
    for attempt in range(200):
        name = f"{chooser.choice(_FIRST)}-{chooser.choice(_SECOND)}"
        if attempt >= 20:
            name += f"-{chooser.randrange(100, 1000)}"
        if not (repo / DIR / name).exists() and not _branch_exists(repo, BRANCH_PREFIX + name):
            return name
    raise WorktreeError("no free worktree name was found: give one after --worktree")


def _branch_exists(repo: Path, branch: str) -> bool:
    return _run(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0


def _registered(repo: Path) -> dict[Path, str]:
    """Every worktree git knows for the repository: its folder and its branch."""
    found: dict[Path, str] = {}
    path: Path | None = None
    for line in _git(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :]).resolve()
            found[path] = ""
        elif line.startswith("branch ") and path is not None:
            found[path] = line[len("branch ") :].removeprefix("refs/heads/")
    return found


def _ignore(repo: Path) -> None:
    """Keep the worktrees folder out of the main checkout's ``git status``.

    The line goes to the repository's own exclude file, which is not part of
    the project and is not committed.
    """
    probe = str(DIR / "x")
    if _run(repo, "check-ignore", "-q", probe).returncode == 0:
        return
    exclude = repo / ".git" / "info" / "exclude"
    with contextlib.suppress(OSError):
        exclude.parent.mkdir(parents=True, exist_ok=True)
        before = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
        gap = "" if not before or before.endswith("\n") else "\n"
        exclude.write_text(
            f"{before}{gap}# Worktrees of Locus Code sessions\n/{DIR.as_posix()}/\n",
            encoding="utf-8",
        )


def _carry(repo: Path, path: Path) -> None:
    """Give the worktree the person's files that git did not check out."""
    for relative in CARRIED:
        source, target = repo / relative, path / relative
        if not source.is_file() or target.exists():
            continue
        with contextlib.suppress(OSError):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def create(cwd: Path, name: str | None = None) -> Worktree:
    """Make the worktree ``name`` for the repository ``cwd`` is in, or find it.

    A new one is made from the commit ``cwd`` is on. A name that is already a
    worktree is used as it is, so a session can go back to it.
    """
    repo = main_checkout(cwd)
    if repo is None:
        raise WorktreeError(f"a worktree needs a git repository, and {cwd} is not inside one")
    name = check_name(name) if name else _free_name(repo)
    path = (repo / DIR / name).resolve()
    branch = BRANCH_PREFIX + name
    known = _registered(repo)
    if path in known and path.is_dir():
        return Worktree(name, path, known[path] or branch, repo)
    if path.exists():
        raise WorktreeError(f"{path} exists and is not a worktree of this repository")
    if _run(cwd, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
        raise WorktreeError("the repository has no commit yet, and a worktree is made from one")
    _ignore(repo)
    # A folder that was deleted by hand is still registered until pruned.
    _run(repo, "worktree", "prune")
    notes = []
    if _branch_exists(repo, branch):
        # The branch of an earlier worktree of that name, kept for its commits.
        _git(repo, "worktree", "add", str(path), branch)
        notes.append(f"the branch {branch} was already there and is used as it is")
    else:
        base = _git(cwd, "rev-parse", "HEAD")
        _git(repo, "worktree", "add", "-b", branch, str(path), base)
    _carry(repo, path)
    pending = len(_git(cwd, "status", "--porcelain").splitlines())
    if pending:
        notes.append(
            f"{pending} uncommitted change{'s' if pending != 1 else ''} of the checkout you "
            "started from are not in the worktree"
        )
    return Worktree(name, path, branch, repo, created=True, note="; ".join(notes))


def place(cwd: Path, worktree: Worktree) -> Path:
    """The folder of ``worktree`` that is the same place in the project as ``cwd``."""
    here = describe(cwd)
    try:
        inside = cwd.resolve().relative_to(here.path if here else worktree.repo.resolve())
    except ValueError:
        inside = Path()
    return worktree.path / inside if (worktree.path / inside).is_dir() else worktree.path


def describe(cwd: Path) -> Worktree | None:
    """The worktree ``cwd`` is in, or ``None`` in a main checkout or outside git."""
    if not cwd.is_dir():
        return None
    try:
        repo = main_checkout(cwd)
        if repo is None:
            return None
        top = Path(_git(cwd, "rev-parse", "--show-toplevel")).resolve()
        if top == repo.resolve():
            return None
        branch = _run(cwd, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    except WorktreeError:
        return None
    return Worktree(top.name, top, "" if branch == "HEAD" else branch, repo.resolve())


def state(worktree: Worktree) -> State:
    """What the worktree holds that is nowhere else."""
    changed = len(_git(worktree.path, "status", "--porcelain").splitlines())
    others = ["--branches", "--remotes"]
    if worktree.branch:
        others.insert(0, f"--exclude={worktree.branch}")
    done = _run(worktree.path, "rev-list", "--count", "HEAD", "--not", *others)
    commits = int(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else 0
    return State(changed=changed, commits=commits)


def listing(cwd: Path) -> list[tuple[Worktree, State | None]]:
    """The worktrees Locus Code made for the repository, with what each holds."""
    repo = main_checkout(cwd)
    if repo is None:
        raise WorktreeError(f"{cwd} is not inside a git repository")
    root = (repo / DIR).resolve()
    found: list[tuple[Worktree, State | None]] = []
    for path, branch in sorted(_registered(repo).items()):
        if path.parent != root:
            continue
        worktree = Worktree(path.name, path, branch, repo.resolve())
        try:
            found.append((worktree, state(worktree) if path.is_dir() else None))
        except WorktreeError:
            found.append((worktree, None))
    return found


def remove(cwd: Path, name: str, *, force: bool = False) -> str:
    """Remove the worktree ``name`` and its branch. Returns what to tell the person.

    Without ``force`` a worktree with uncommitted changes is refused, and a
    branch with commits that are on no other branch is kept.
    """
    repo = main_checkout(cwd)
    if repo is None:
        raise WorktreeError(f"{cwd} is not inside a git repository")
    name = check_name(name)
    path = (repo / DIR / name).resolve()
    known = _registered(repo)
    if path not in known:
        raise WorktreeError(f"there is no worktree named {name}: locus worktree list")
    worktree = Worktree(name, path, known[path], repo.resolve())
    held = State(0, 0)
    if path.is_dir():
        held = state(worktree)
        if held.changed and not force:
            raise WorktreeError(
                f"{name} has {held.describe()}: commit them, or remove it with them using --force"
            )
        _git(repo, "worktree", "remove", *(["--force"] if force else []), str(path))
    _run(repo, "worktree", "prune")
    branch = worktree.branch
    if not branch.startswith(BRANCH_PREFIX) or not _branch_exists(repo, branch):
        return f"Removed the worktree {name}."
    if held.commits and not force:
        return (
            f"Removed the worktree {name}. Its branch {branch} is kept: it has "
            f"{held.describe()}. Merge it, or delete it with: git branch -D {branch}"
        )
    _git(repo, "branch", "-D", branch)
    return f"Removed the worktree {name} and its branch {branch}."


def open_sessions(path: Path) -> int:
    """How many sessions other processes have open in ``path`` or below it."""
    from locus_code.engine.store import sessions_root

    root = sessions_root()
    if not root.is_dir():
        return 0
    path = path.resolve()
    count = 0
    for mark in root.glob("*/*/in-use"):
        try:
            meta = json.loads((mark.parent / "meta.json").read_text(encoding="utf-8"))
            where = Path(str(meta.get("cwd", ""))).resolve()
        except (OSError, ValueError, AttributeError):
            continue
        if where != path and path not in where.parents:
            continue
        try:
            with mark.open("a+", encoding="utf-8") as handle:
                oslock.take(handle)
                oslock.release(handle)
        except (oslock.Held, OSError):
            count += 1
    return count


def finish(path: Path) -> list[str]:
    """What happens to a session's worktree when the session ends.

    Returns the lines to tell the person. A worktree Locus Code did not make,
    and one another session is still open in, are left alone and nothing is
    said.
    """
    worktree = describe(path)
    if worktree is None or not worktree.ours or open_sessions(worktree.path):
        return []
    try:
        held = state(worktree)
        if held.clean:
            remove(worktree.repo, worktree.name)
            return [f"Worktree {worktree.name} removed: nothing was changed in it."]
    except WorktreeError as exc:
        return [f"Worktree {worktree.name} is kept at {worktree.path} ({exc})."]
    branch = f"branch {worktree.branch}" if worktree.branch else "no branch"
    return [
        f"Worktree {worktree.name} is kept: {worktree.path}",
        f"  {branch}: {held.describe()}",
        f"  Go back to it:  locus --worktree {worktree.name} --continue",
        f"  Remove it:      locus worktree remove {worktree.name}",
    ]


# -------------------------------------------------------------------- tools --


class Mover(Protocol):
    """The session, as the two tools below see it."""

    async def enter_worktree(self, name: str = "") -> str: ...

    async def exit_worktree(self, action: str = "keep", discard: bool = False) -> str: ...


#: The tools that move the session. The agent the person talks to has them; a
#: subagent works where it was put.
NAMES = ("enter_worktree", "exit_worktree")


def make_tools(session: Mover) -> list[Tool]:
    """``enter_worktree`` and ``exit_worktree``: the session moves, and comes back."""

    async def enter_worktree(name: str = "") -> str:
        """Move this session into a git worktree of its own: a separate checkout of the
        repository on a new branch, made from the commit you are on.

        Use it when the user asks for a worktree, or for work that must not touch the
        checkout they are in: an experiment, a change that runs beside theirs. From
        then on every path and every command is in the worktree. Uncommitted changes
        of the checkout you leave are not in it. Come back with exit_worktree.

        Args:
            name: A short name for the worktree and its branch (letters, digits, `.`,
                `_`, `-`). Leave empty for a generated one. An existing name goes back
                to that worktree.
        """
        try:
            return await session.enter_worktree(name)
        except WorktreeError as exc:
            return f"Error: {exc}"

    async def exit_worktree(action: str = "keep", discard_changes: bool = False) -> str:
        """Leave the worktree this session moved into and go back to where it was.

        Args:
            action: "keep" leaves the worktree and its branch as they are, to merge
                from or go back to. "remove" deletes them.
            discard_changes: Only with "remove": delete the worktree even though it
                holds files that are not committed or commits that are on no other
                branch. That work is lost, and the user is asked first.
        """
        try:
            return await session.exit_worktree(action, discard_changes)
        except HoldsWorkError as exc:
            return (
                f"Error: {exc}. Keep it, commit and merge that work first, or remove it with "
                "discard_changes set to true, which loses that work."
            )
        except WorktreeError as exc:
            return f"Error: {exc}"

    return [tool(name="enter_worktree")(enter_worktree), tool(name="exit_worktree")(exit_worktree)]
