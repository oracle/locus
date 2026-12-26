# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Going back: a mark at each turn, and ``/rewind``."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any

from locus_code.engine import prompt as prompt_mod
from locus_code.engine import rewind as rewind_mod
from locus_code.engine.session.common import _error_text, _many, _relative, _title, log
from locus_code.engine.store import now_iso
from locus_code.engine.views import (
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _on_change(self: Session, change: Any) -> None:
    """The harness is about to write a file: for the diff shown, and for undo."""
    self.gate.on_change(change)
    if self.remote is None:
        # Going back writes files on this machine: a change made somewhere else is not kept.
        self.journal.record(change)


async def _mark_turn(self: Session, number: int, text: str) -> None:
    """Keep what ``/rewind`` needs to come back to the start of this turn."""
    try:
        state = await self.checkpointer.load(self.id)
        if state is not None:
            await self._snapshots.save(state, f"t{number}")
        dropped = self.journal.begin(
            rewind_mod.TurnMark(
                turn=number,
                label=_title(text),
                at=now_iso(),
                context_used=self.context_used,
                had_state=state is not None,
            )
        )
        for old in dropped:
            await self._snapshots.delete(f"t{old}")
    except Exception:
        # Going back is a convenience: a turn never fails for the lack of it.
        log.debug("rewind mark not kept", exc_info=True)


async def _rewind_turn(self: Session, arguments: str) -> TurnResult:
    """``/rewind``: the turns that can be gone back to; ``/rewind <turn>`` goes back."""
    if self.remote is not None:
        await self.host.notice(
            "info",
            "Going back is not offered here",
            f"This session works on {self.remote.shown}, and /rewind puts files back on "
            "this machine. Use the project's version control on the host.",
        )
        return TurnResult(stop_reason="end_turn")
    marks = self.journal.marks()
    wanted = arguments.strip().lower()
    if not marks:
        await self.host.notice("info", "Nothing to rewind", "No turn has been recorded yet.")
        return TurnResult(stop_reason="end_turn")
    if not wanted:
        listed = "; ".join(
            f'{mark.turn}: "{mark.label}"'
            + (f" ({_many(mark.changes, 'file change')})" if mark.changes else "")
            for mark in reversed(marks[-10:])
        )
        await self.host.notice(
            "info",
            "Turns you can go back to",
            f"{listed}. /rewind <number> goes back to before that turn; /rewind last "
            "undoes the latest.",
        )
        return TurnResult(stop_reason="end_turn")
    chosen = marks[-1] if wanted == "last" else None
    if chosen is None and wanted.isdigit():
        chosen = next((mark for mark in marks if mark.turn == int(wanted)), None)
    if chosen is None:
        await self.host.notice(
            "warning", "No such turn", "/rewind lists the turns you can go back to."
        )
        return TurnResult(stop_reason="end_turn")
    if self.jobs.running():
        await self.host.notice(
            "warning",
            "Not rewound",
            "A background agent is still working and may change files. /tasks stop ends it.",
        )
        return TurnResult(stop_reason="end_turn")
    try:
        if chosen.had_state:
            state = await self._snapshots.load(f"t{chosen.turn}")
            if state is None:
                raise LookupError("the conversation as it was then is no longer on disk")
            await self.checkpointer.save(
                state, self.id, metadata={"source": "rewind", "to": chosen.turn}
            )
        else:
            await self.checkpointer.delete(self.id)
    except Exception as exc:
        await self.host.notice("error", "Could not rewind", _error_text(exc))
        return TurnResult(stop_reason="end_turn", error=_error_text(exc))
    undone = await asyncio.to_thread(self.journal.undo, chosen.turn)
    for mark in marks:
        if mark.turn >= chosen.turn:
            with contextlib.suppress(Exception):
                await self._snapshots.delete(f"t{mark.turn}")
    self.store.append("rewind", to=chosen.turn)
    self.context_used = chosen.context_used
    self.meta.context_used = chosen.context_used
    self.meta.updated_at = now_iso()
    self.store.save_meta(self.meta)
    left = [_relative(path, self.cwd) for path in undone.left]
    self._next_notes.clear()
    self._next_notes.append(prompt_mod.rewound_note(left))
    detail = f"{_many(len(undone.restored), 'file')} put back."
    if left:
        detail += f" Left as they are, changed since: {', '.join(left)}."
    detail += " What commands changed is not undone."
    title = f'Back to before turn {chosen.turn}: "{chosen.label}"'
    await self.host.notice("info", title, detail)
    self.store.append("notice", severity="info", title=title, text=detail)
    await self.host.usage(self.usage())
    return TurnResult(stop_reason="end_turn")
