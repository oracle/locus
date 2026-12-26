# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The session's spending limit: where it stands, what stops at it, and ``/budget``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from locus_code.engine import budget as budget_mod
from locus_code.engine import models
from locus_code.engine import wake as wake_mod
from locus_code.engine.views import TurnResult

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

TITLE = "The spending limit is reached"


def budget(self: Session) -> budget_mod.Budget:
    """The limit in force: the administrator's, the session's own, or the settings'."""
    return budget_mod.of(self.settings, self.meta.budget)


def budget_standing(self: Session) -> budget_mod.Standing:
    """Where the session stands against its limit."""
    return budget_mod.Standing(
        budget=self.budget,
        model=self.meta.model,
        spent_usd=self.spent,
        spent_tokens=self.tokens.total,
        next_tokens=self.context_used + self._budget_pending,
        prices=models.prices(self.meta.model, self.settings),
    )


def budget_status(self: Session) -> str | None:
    """The limit as ``/status`` shows it; ``None`` when nothing is limited."""
    return self.budget_standing().line() or None


def budget_report(self: Session) -> dict[str, Any] | None:
    """The limit as a run without the interface reports it; ``None`` when nothing is limited."""
    held = self.budget
    if not held.limited:
        return None
    return {
        "maxCostUsd": held.max_cost_usd,
        "maxTokens": held.max_tokens,
        "reached": self._budget_out(),
    }


def budget_stopped(self: Session) -> str:
    """Why the limit ended the last turn before its work was done; ``""`` when it did not."""
    return self._budget_hit


def _budget_out(self: Session) -> bool:
    """Whether the limit stands in the way of another model call."""
    return self.budget.limited and self.budget_standing().reached() is not None


def _budget_added(self: Session, produced: str) -> None:
    """A result of the agent's own call joined the conversation: the next call sends it."""
    self._budget_pending += len(produced) // budget_mod.CHARS_PER_TOKEN
    self._budget_watch()


def _budget_watch(self: Session) -> None:
    """Something was spent or added: stop what is at work once the limit is in the way.

    The turn ends after the step it is on (the agent checks before each model
    call), the subagents it waits for end with it, and the ones working in
    the background are stopped. What was reached is said where the turn ends.
    """
    if self._budget_hit or not self.budget.limited:
        return
    why = self.budget_standing().reached()
    if why is None:
        return
    self._budget_hit = why
    if self._turn is not None:
        self.agent.cancel(thread_id=self.id)
    self.jobs.stop_all()


def _budget_ending(self: Session) -> tuple[str, str]:
    """The notice of a turn the limit ended: its title and what to do."""
    standing = self.budget_standing()
    why = self._budget_hit or standing.reached() or "the limit is reached"
    return "Stopped at the spending limit", f"{why}. {budget_mod.ways_out(standing)}"


async def _over_budget(self: Session, woke: wake_mod.Wake | None, sent: str) -> TurnResult | None:
    """The turn that is not run because the limit is reached; ``None`` when it may run.

    ``sent`` is the message the turn would send, which the next call carries
    on top of the conversation. A schedule that would start such a turn is
    ended: it would be refused again at every round, and nobody may be there
    to read why.
    """
    self._budget_hit = ""
    message = len(sent) // budget_mod.CHARS_PER_TOKEN
    self._budget_pending += message
    if self._budget_broken:
        detail = self._budget_broken
    elif not self.budget.limited:
        return None
    else:
        standing = self.budget_standing()
        why = standing.reached()
        if why is None:
            return None
        detail = f"{why}. {budget_mod.ways_out(standing)}"
    self._budget_pending -= message  # it is not sent
    entry = woke.entry if woke is not None else None
    if entry is not None and self.waker.holds(entry):
        await self.waker.remove(entry)
        detail += f" {entry.title} was ended."
    title = "The spending limit cannot be read" if self._budget_broken else TITLE
    await self._tell("warning", title, detail)
    return TurnResult(stop_reason="max_turn_requests", error=f"{title}: {detail}")


def set_budget(self: Session, wanted: str) -> budget_mod.Budget:
    """Set the session's own limit from ``wanted``, kept with the session.

    Raises :class:`budget_mod.BudgetError` for words that are not a limit and
    where the administrator's settings hold the limit.
    """
    if budget_mod.KEY in self.settings.locked:
        raise budget_mod.BudgetError(
            f"The spending limit is set by your administrator ({self.settings.managed}) "
            "and cannot be changed here."
        )
    chosen = budget_mod.parse(
        wanted, self.budget, spent_usd=self.spent or 0.0, spent_tokens=self.tokens.total
    )
    self.meta.budget = chosen.stored()
    self._budget_hit = ""
    self.store.save_meta(self.meta)
    return chosen


def _budget_at_start(self: Session, given: str | None = None) -> None:
    """Take the limit the run was started with, and say what is wrong with the settings'."""
    for problem in budget_mod.problems(self.settings.budget, "settings"):
        if problem not in self.problems:
            self.problems.append(problem)
    try:
        named = budget_mod.named_at_start(given)
    except budget_mod.BudgetError as exc:
        # Asked to stay under a figure nobody can read: nothing runs without one.
        self._budget_broken = f"{budget_mod.ENV} names no limit, so nothing runs. {exc}"
        self.problems.append(self._budget_broken)
        return
    if named is None:
        return
    if budget_mod.KEY in self.settings.locked:
        self.problems.append(
            "The spending limit of this run is not used: your administrator's settings set it."
        )
        return
    self.meta.budget = named


async def _budget_turn(self: Session, arguments: str) -> TurnResult:
    """``/budget [amount | off]``: the session's limit, shown or changed."""
    done = TurnResult(stop_reason="end_turn")
    if arguments.strip():
        try:
            self.set_budget(arguments)
        except budget_mod.BudgetError as exc:
            await self.host.notice("warning", "The limit was not changed", str(exc))
            return done
    standing = self.budget_standing()
    spent = budget_mod.dollars(standing.spent_usd) if standing.spent_usd is not None else None
    used = f"{standing.spent_tokens:,} tokens used" + (f", {spent} spent" if spent else "")
    line = standing.line()
    if not line:
        detail = (
            f"No limit. {used}. /budget 5 limits the session to $5, /budget 500k tokens "
            "to that many tokens."
        )
    else:
        reached = standing.reached()
        detail = f"{line[:1].upper()}{line[1:]}. {used}."
        if reached:
            detail += f" No model call starts: {reached}. {budget_mod.ways_out(standing)}"
    await self.host.notice("info", "Spending limit", detail)
    await self.host.usage(self.usage())
    return done
