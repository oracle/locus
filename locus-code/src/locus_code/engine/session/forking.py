# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session as a document, and a copy of a session: ``/export`` and ``/fork``."""

from __future__ import annotations

import contextlib
import shutil
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from locus.memory.backends import FileCheckpointer

from locus_code.engine import ledger as ledger_mod
from locus_code.engine.session.common import TITLE_MAX_CHARS, _error_text, _relative, _short
from locus_code.engine.store import SessionMeta, SessionStore, new_session_id, now_iso
from locus_code.engine.views import (
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def _export_turn(self: Session, arguments: str) -> TurnResult:
    """``/export``: the conversation as a Markdown file in the workspace."""
    from locus_code.engine import export

    entries = self.store.shown()
    if not any(entry.get("kind") in ("user", "assistant") for entry in entries):
        await self.host.notice("info", "Nothing to export yet", "The conversation is empty.")
        return TurnResult(stop_reason="end_turn")
    named = arguments.strip()
    target = Path(named).expanduser() if named else Path(export.default_name(self.meta.title))
    if not target.is_absolute():
        target = self.cwd / target
    if named and target.exists():
        await self.host.notice(
            "warning", "Not exported", f"{_short(target)} already exists. Name another file."
        )
        return TurnResult(stop_reason="end_turn")
    target = export.free_path(target)
    text = export.to_markdown(
        entries,
        title=self.meta.title,
        facts={
            "Session": self.id,
            "Folder": str(self.cwd),
            "Model": self.meta.model,
            "Started": self.meta.created_at,
            "Exported": now_iso(),
        },
        produced=ledger_mod.shown(self.ledger.produced, lambda path: _relative(path, self.cwd)),
    )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        await self.host.notice("error", "Could not export", _error_text(exc))
        return TurnResult(stop_reason="end_turn", error=_error_text(exc))
    await self.host.notice("info", "Exported", f"{_short(target)} · {len(text):,} characters")
    return TurnResult(stop_reason="end_turn")


async def fork(self: Session, title: str = "") -> SessionMeta:
    """Save the conversation so far as a second session. Returns the new one.

    The copy has what the person saw and what the model remembers, under
    its own id; this session goes on as before, and the two share nothing
    from here. The audit log is not copied: it records what was decided
    in this session.
    """
    copy = SessionStore(self.cwd, new_session_id())
    state = await self.agent.get_state(self.id)
    copy.dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        shutil.copyfile(self.store.transcript_path, copy.transcript_path)
    if state is not None:
        await FileCheckpointer(copy.checkpoints_dir).save(
            state, copy.session_id, metadata={"source": "fork", "of": self.id}
        )
    self._copy_archive(copy.dir, copy.session_id)
    named = " ".join(title.split()) or f"{self.meta.title or 'Session'} (fork)"
    meta = replace(
        self.meta,
        session_id=copy.session_id,
        title=named[:TITLE_MAX_CHARS],
        tokens=dict(self.meta.tokens),
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    copy.save_meta(meta)
    if copy.problem:
        raise OSError(copy.problem)
    return meta


async def _fork_turn(self: Session, title: str) -> TurnResult:
    """``/fork``: keep a copy of the conversation as it stands."""
    if not self.meta.turns:
        await self.host.notice("info", "Nothing to fork yet", "The conversation has not started.")
        return TurnResult(stop_reason="end_turn")
    try:
        made = await self.fork(title)
    except Exception as exc:
        await self.host.notice("error", "Could not fork", _error_text(exc))
        return TurnResult(stop_reason="end_turn", error=_error_text(exc))
    await self.host.notice(
        "info",
        "Forked",
        f'The conversation so far is saved as "{made.title}". This session goes on; open '
        f"the copy with /resume, or with: locus --resume {made.session_id}",
    )
    return TurnResult(stop_reason="end_turn")
