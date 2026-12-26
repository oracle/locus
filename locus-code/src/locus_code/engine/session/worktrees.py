# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session, or a subagent, in a git worktree of its own."""

from __future__ import annotations

import contextlib
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from locus.harness import (
    HarnessConfig,
    build_harness,
)

from locus_code.engine import (
    background,
    zoom,
)
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import worktree as worktree_mod
from locus_code.engine.instructions import git_root
from locus_code.engine.permissions import (
    rules_from_settings,
)
from locus_code.engine.session.common import _harness_wrap, _many, _wait_shell
from locus_code.engine.views import (
    TurnResult,
)
from locus_code.engine.workspace import (
    FileIndex,
    Workspace,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: Tools that answer for the session's own folder: a subagent in a worktree of
#: its own is not given them.
FOLDER_BOUND = ("lsp", zoom.NAME)


async def enter_worktree(self: Session, name: str = "") -> str:
    """Move the session into a worktree of its own. Returns what happened, in words.

    In the middle of a turn the tools follow at once; the agent itself (its
    instructions, the project's settings) is built for the new folder when
    the turn ends.
    """
    if self.remote is not None:
        raise worktree_mod.WorktreeError(
            f"this session works on {self.remote.shown}, and a worktree is a folder of this machine"
        )
    if self.worktree is not None:
        raise worktree_mod.WorktreeError(
            f"this session already works in the worktree {self.worktree.name}. Leave it first."
        )
    made = worktree_mod.create(self.cwd, name.strip() or None)
    origin = self.cwd
    self.meta.origin = str(origin)
    await self._relocate(worktree_mod.place(origin, made))
    how = "a new worktree" if made.created else "the worktree"
    said = (
        f"Now working in {how} {made.name}: {self.cwd}, on branch {made.branch}. Every "
        f"path and every command is there from here on. The checkout you left is {origin}."
    )
    if made.note:
        said += f" Note: {made.note}."
    await self._tell("info", f"Moved into the worktree {made.name}", f"{self.cwd}")
    return said


async def exit_worktree(self: Session, action: str = "keep", discard: bool = False) -> str:
    """Go back to the folder the session left. Returns what happened, in words."""
    worktree = self.worktree
    if worktree is None:
        raise worktree_mod.WorktreeError("this session is not in a worktree")
    if not self.meta.origin:
        raise worktree_mod.WorktreeError(
            f"this session was started in the worktree {worktree.name}: it is kept or "
            "removed when the session ends"
        )
    action = action.strip().lower() or "keep"
    if action not in ("keep", "remove"):
        raise worktree_mod.WorktreeError('action is "keep" or "remove"')
    held = worktree_mod.state(worktree)
    if action == "remove":
        if not held.clean and not discard:
            raise worktree_mod.HoldsWorkError(f"{worktree.name} has {held.describe()}")
        try:
            running = [job for job in self.backend.list_background() if job.running]
        except Exception:
            running = []
        if running:
            raise worktree_mod.WorktreeError(
                f"{_many(len(running), 'command')} still running in the background "
                "would lose the folder under them: stop them first"
            )
    origin = Path(self.meta.origin)
    if not origin.is_dir():
        origin = worktree.repo
    self.meta.origin = ""
    await self._relocate(origin)
    if action == "keep":
        said = (
            f"The worktree {worktree.name} is kept at {worktree.path}, on branch "
            f"{worktree.branch or '(none)'}: {held.describe()}."
        )
    elif worktree_mod.open_sessions(worktree.path):
        said = f"The worktree {worktree.name} is kept: another session is open in it."
    else:
        said = worktree_mod.remove(origin, worktree.name, force=discard)
    await self._tell("info", f"Back in {origin}", said)
    return f"Back in {origin}: every path and every command is there from here on. {said}"


def _isolated_make(self: Session) -> background.Isolated:
    """A git worktree for one subagent, and the tools that work in it.

    The file and command tools are made again for that folder, behind a
    gate that follows the session's: the same person is asked, in the
    same mode, and paths are weighed from the worktree. Tools that do not
    depend on the folder (the web, the docs, MCP servers) are the session's.
    """
    made = worktree_mod.create(self.cwd, f"agent-{uuid.uuid4().hex[:6]}")
    backend = Workspace(made.path, env=self.settings.env, shell=self.backend.shell)
    backend.box = self.shellbox
    gate = self.gate.follower(
        made.path, rules_from_settings(self.settings.permissions, made.path, [])
    )
    harness = build_harness(
        backend,
        tools=self._harness_names,
        wrap=_harness_wrap(gate, self.shellbox),
        config=HarnessConfig(
            on_change=gate.on_change,
            environment="local",
            vision=bool(self._model_info and self._model_info.vision),
            result_store=self.store.results(),
        ),
    )
    gate.harness = harness
    tools = [*harness.tools, _wait_shell(gate, backend)]
    tools_mod.make_portable(tools)
    own = {tool.name for tool in tools}
    tools.extend(
        tool
        for tool in self._subagent_pool
        if tool.name not in own and tool.name not in FOLDER_BOUND
    )
    place = background.Isolated(
        name=made.name,
        path=made.path,
        branch=made.branch,
        repo=made.repo,
        tools=tools,
        backend=backend,
    )
    self._isolated.append(place)
    return place


def _isolated_end(self: Session, place: background.Isolated) -> str:
    """A subagent that had a worktree ended: what the agent is told about it."""
    worktree = worktree_mod.Worktree(place.name, place.path, place.branch, place.repo)
    try:
        held = worktree_mod.state(worktree)
        if held.clean:
            worktree_mod.remove(place.repo, place.name)
            return prompt_mod.ISOLATED_CLEAN
    except worktree_mod.WorktreeError as exc:
        return prompt_mod.ISOLATED_UNREAD.format(path=place.path, why=exc)
    return prompt_mod.ISOLATED_LEFT.format(
        path=place.path, branch=place.branch, held=held.describe()
    )


def _isolated_again(self: Session, place: background.Isolated) -> None:
    """The subagent is continued: its worktree is made again when it is gone."""
    if not place.path.is_dir():
        worktree_mod.create(place.repo, place.name)


async def _relocate(self: Session, target: Path) -> None:
    """Work in ``target`` from here on, in the middle of a turn or between two."""
    target = target.resolve()
    self.cwd = target
    self.meta.cwd = str(target)
    self.backend.move(target)
    self.gate.move(target, rules_from_settings(self.settings.permissions, target, []))
    self._files = FileIndex(target)
    self.worktree = worktree_mod.describe(target) if git_root(target) is not None else None
    self.store.save_meta(self.meta)
    self._moved = True
    await self.host.moved(str(target))


async def _resettle(self: Session) -> None:
    """The session moved: build the agent for the new folder.

    The session keeps the settings it had before it moved. The settings
    files of the new folder add what restricts, their deny and ask rules,
    and nothing else: the agent may have written them itself.
    """
    self._moved = False
    if self._settings_before_moves is None:
        self._settings_before_moves = self.settings
    self.settings = settings_mod.after_move(self._settings_before_moves, self.cwd)
    self.problems = list(self.settings.problems)
    if self.servers is not None:
        # A language server answers for the folder it was started in.
        with contextlib.suppress(Exception):
            await self.servers.close()
        self.servers = None
    self._servers_found = False
    self._build()
    await self.host.commands(self.command_infos())


async def _worktree_turn(self: Session, arguments: str) -> TurnResult:
    """``/worktree``: where the session is; ``enter`` and ``exit`` move it."""
    words = arguments.split()
    verb = words[0].lower() if words else ""
    try:
        if verb == "enter":
            await self.enter_worktree(words[1] if len(words) > 1 else "")
        elif verb in ("exit", "leave"):
            how = words[1].lower() if len(words) > 1 else "keep"
            if how not in ("keep", "remove", "discard"):
                raise worktree_mod.WorktreeError("/worktree exit takes keep, remove or discard")
            await self.exit_worktree(
                "keep" if how == "keep" else "remove", discard=how == "discard"
            )
        elif verb:
            raise worktree_mod.WorktreeError(
                "/worktree takes enter [name] or exit [keep | remove | discard]"
            )
        else:
            await self._worktree_shown()
    except worktree_mod.WorktreeError as exc:
        text = str(exc)
        if isinstance(exc, worktree_mod.HoldsWorkError):
            text += ". /worktree exit keeps it; /worktree exit discard removes it with that work"
        await self.host.notice("warning", "Worktree", text[:1].upper() + text[1:] + ".")
    if self._moved:
        await self._resettle()
    return TurnResult(stop_reason="end_turn")


async def _worktree_shown(self: Session) -> None:
    worktree = self.worktree
    if worktree is None:
        try:
            others = [found.name for found, _ in worktree_mod.listing(self.cwd)]
        except worktree_mod.WorktreeError:
            others = []
        known = f" Worktrees of this repository: {', '.join(others)}." if others else ""
        await self.host.notice(
            "info",
            "This session is in the main checkout",
            f"/worktree enter [name] moves it into a worktree of its own.{known}",
        )
        return
    try:
        held = worktree_mod.state(worktree).describe()
    except worktree_mod.WorktreeError:
        held = "its state cannot be read"
    back = (
        f"/worktree exit goes back to {self.meta.origin}; add remove to delete the worktree."
        if self.meta.origin
        else "The session was started in it: it is kept or removed when the session ends."
    )
    await self.host.notice(
        "info",
        f"In the worktree {worktree.name}",
        f"{worktree.path}, branch {worktree.branch or '(none)'}: {held}. {back}",
    )


def _leave_worktree(self: Session) -> list[str]:
    """The session is ending in a worktree it moved into: what becomes of it.

    One nothing was changed in is removed and the session is back where it
    was. One that holds work is kept, and the session opens in it again.
    """
    worktree = self.worktree
    if worktree is None or not self.meta.origin or not worktree.ours:
        return []
    try:
        if worktree_mod.open_sessions(worktree.path) or not worktree_mod.state(worktree).clean:
            held = worktree_mod.state(worktree).describe()
            branch = f"branch {worktree.branch}" if worktree.branch else "no branch"
            return [
                f"Worktree {worktree.name} is kept: {worktree.path}",
                f"  {branch}: {held}",
                f"  Go back to it:  locus --resume {self.id}",
                f"  Remove it:      locus worktree remove {worktree.name}",
            ]
        origin = self.meta.origin
        self.meta.cwd, self.meta.origin = origin, ""
        self.store.save_meta(self.meta)
        worktree_mod.remove(Path(origin), worktree.name)
    except (worktree_mod.WorktreeError, OSError) as exc:
        return [f"Worktree {worktree.name} is kept at {worktree.path} ({exc})."]
    return [f"Worktree {worktree.name} removed: nothing was changed in it."]
