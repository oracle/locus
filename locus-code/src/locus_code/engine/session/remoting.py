# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session whose workspace is on another machine: what it opens, and what it leaves off.

See :mod:`locus_code.engine.remote` for what a remote workspace is. This
module is where a session reaches one, and the one place that says what a
session does not offer while its tools act somewhere else.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from locus_code.engine import remote as remote_mod
from locus_code.engine import sandbox as sandbox_mod
from locus_code.engine import shells
from locus_code.engine.instructions import MAX_CHARS as INSTRUCTION_CHARS
from locus_code.engine.instructions import NAMES as INSTRUCTION_NAMES
from locus_code.engine.instructions import Instruction, git_root, load_instructions
from locus_code.engine.workspace import Workspace

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: What a session on a remote workspace is told once, when it opens.
LEFT_OFF = (
    "Files are read and changed there, and commands run there, each behind the same "
    "permission rules. The sandbox of this machine does not reach it and is off. Language "
    "servers, worktrees, /rewind and the tools that make or cut pictures, speech and video "
    "work on files of this machine and are not offered. The file tools follow no symbolic "
    "link there. Instructions are read from that folder; settings, skills and memory are "
    "those of the folder you started in."
)


def workspace_at_start(saved: str) -> str:
    """The workspace a run works on: the one it names, checked; ``saved`` is the session's own.

    A conversation is about the files of one place. A saved session goes on
    where it worked, and a run that names another place for it is refused.
    """
    named = remote_mod.named()
    if named:
        remote_mod.parse(named)  # refused here when it is not a workspace
    if saved and named and remote_mod.parse(named) != remote_mod.parse(saved):
        raise remote_mod.WorkspaceError(
            f"This session works on {remote_mod.parse(saved).shown}: its conversation is about "
            f"the files there. {remote_mod.ENV} and --workspace name another place; leave them "
            "out to go on with it, or start a new session there."
        )
    return saved or named


def not_moved(saved: str, turns: int) -> None:
    """Refuse a run that names a remote workspace for a session that worked on this machine."""
    if not saved and turns and remote_mod.named():
        raise remote_mod.WorkspaceError(
            "This session worked on this machine: its conversation is about the files here. "
            f"Start a new session to work on {remote_mod.parse(remote_mod.named()).shown}."
        )


def _open_workspace(self: Session) -> Workspace:
    """The workspace the session's tools act on: this machine's folder, or the one it names."""
    settings = self.settings
    if not self.meta.workspace:
        return Workspace(self.cwd, env=settings.env, shell=shells.choose(settings.shell))
    target = remote_mod.parse(self.meta.workspace)
    held = sandbox_mod.Policy.from_settings(settings.sandbox or None)
    if "sandbox" in settings.locked and held.enabled:
        # Where the administrator holds the sandbox on, every command of the
        # agent is confined by it. One that runs somewhere else would not be,
        # and a host can be this very machine.
        raise remote_mod.WorkspaceError(
            f"Your administrator ({settings.managed}) holds the sandbox on, and it does not "
            f"confine a command that runs on {target.place}. A workspace somewhere else is "
            "not offered here."
        )
    backend = remote_mod.connect(target, settings.env)
    backend._label = target.shown
    self.remote = target
    self._opening.append((f"Working on {target.shown}", LEFT_OFF))
    if backend.created:
        self._opening.append(
            (
                f"The sandbox {target.sandbox} was made for this session",
                "It is kept when the session ends, so that the session can be taken up "
                f"again. `openshell sandbox delete {target.sandbox}` removes it.",
            )
        )
    # A session uses of a workspace what both kinds have: tests/test_remote.py
    # holds the remote one to the list.
    return cast("Workspace", backend)


def _instructions(self: Session) -> list[Instruction]:
    """The instruction files the agent is given.

    On a remote workspace they are the person's own and the ones in the remote
    folder: the project being worked on is there, and the folder the session
    was started in may be another project's.
    """
    found = load_instructions(self.cwd)
    if self.remote is None:
        return found
    own = [item for item in found if item.shown.startswith("~/")]
    for name in INSTRUCTION_NAMES:
        try:
            text = self.backend.read_bytes(name).decode("utf-8", errors="replace").strip()
        except Exception:  # not there, a link, or not to be read: no instructions from it
            continue
        if len(text) > INSTRUCTION_CHARS:
            cut = f"[{name} is cut here: it is over {INSTRUCTION_CHARS:,} characters]"
            text = f"{text[:INSTRUCTION_CHARS]}\n\n{cut}"
        if text:
            own.append(Instruction(path=self.backend.root / name, shown=name, text=text))
    return own


def workdir(self: Session) -> Path:
    """The folder the tools act in: on the host for a remote workspace, else the session's own."""
    return self.backend.root if self.remote is not None else self.cwd


def _git_top(self: Session) -> Path | None:
    """The repository this machine's folder is in, where the session works on that folder."""
    return None if self.remote is not None else git_root(self.cwd)
