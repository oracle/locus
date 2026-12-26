# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A turn's answer put next to what its tools returned."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus_code.engine import answercheck
from locus_code.engine.session.common import _Turn, log

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def _revise(self: Session, draft: str, ctx: Any) -> str | None:
    """With ``answerCheck.mode`` set to ``revise``: what sends the agent back, once, over
    an answer that the turn's tool results do not back."""
    checker, turn = self.checker, self._turn
    if (
        checker is None
        or turn is None
        or not checker.revises
        or getattr(ctx, "attempt", 0) != 0
        or not checker.worth(draft, turn.evidence)
    ):
        return None
    finding = await checker.check(draft, list(turn.evidence))
    turn.checked = draft.strip()
    if finding is None:
        return None
    await self._flush_text(turn)
    await self._tell("info", "The answer was sent back to the agent", finding.found())
    return finding.send_back()


def _check_later(self: Session, turn: _Turn) -> None:
    """Put the turn's answer next to what its tools returned, now that the turn is over.

    Nothing waits for it: what it finds is said under the answer when it is found.
    """
    checker = self.checker
    answer = turn.last_text.strip()
    if (
        checker is None
        or turn.stop != "end_turn"
        or turn.error is not None
        or turn.looped
        or answer == turn.checked
        or not checker.worth(answer, turn.evidence)
        or self._budget_out()
    ):
        return
    task = asyncio.get_running_loop().create_task(
        self._check_now(checker, answer, list(turn.evidence))
    )
    self._checks.add(task)
    self._last_check = task
    task.add_done_callback(self._checks.discard)


async def _check_now(
    self: Session, checker: answercheck.Checker, answer: str, evidence: list[answercheck.Piece]
) -> answercheck.Finding | None:
    try:
        finding = await checker.check(answer, evidence)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.debug("the answer was not checked", exc_info=True)
        return None
    if finding is not None:
        await self._tell("warning", finding.title(), finding.detail())
    return finding


async def answer_checked(self: Session) -> answercheck.Finding | None:
    """Wait for the check of the latest turn's answer; what it found, or ``None``.

    For a run nobody watches, where a notice a moment later would reach no one.
    The check has its own time limit, so the wait has one too.
    """
    task = self._last_check
    if task is None:
        return None
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if task.cancelled():
            return None  # the session closed under it
        raise
    except Exception:
        return None
