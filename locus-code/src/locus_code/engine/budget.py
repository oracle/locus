# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A limit on what a session spends.

A session keeps what it has cost and how many tokens it has used: the agent's
own calls, its subagents', and the calls nobody typed for (the guess at the
next message, the look at automatic mode, the check of an answer, a goal's
check). A limit is a figure neither may pass:

- ``maxCostUsd``: the most the session may cost, in US dollars;
- ``maxTokens``: the most tokens it may use, sent and received together.

Where it comes from, strongest first:

1. the administrator's settings, when they name ``budget``: nothing else
   changes it;
2. the session's own choice: ``/budget``, or ``--budget`` (and
   ``LOCUS_CODE_BUDGET``) on the run that started or resumed it. It is kept
   with the session, so a resumed session has the limit it was left with;
3. ``budget`` in the settings files.

What the limit does
-------------------

No model call starts once the limit is reached, or once sending the
conversation as it stands would alone pass it. A turn at work is ended after
the step it is on, the subagents it waits for end with it, and the ones
working in the background are stopped. A turn that would start past the limit
is not run, and a schedule that would start one is ended.

The reply to the last call is not known until it is written, so the limit can
be passed by that one reply, and by the reply of each call a subagent already
had under way. It is never passed by more than that.

A cost limit needs a price. A model the engine has no price for (a model OCI
serves is billed at OCI's own rates) cannot be held to a cost: with no token
limit beside it nothing runs, and the refusal says the three ways out. A cost
limit that cannot be measured and stops nothing would be worse than none.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from locus_code.engine import models
from locus_code.engine.settings import Settings

#: The setting an administrator's file fixes, and the variable ``--budget`` sets.
KEY = "budget"
ENV = "LOCUS_CODE_BUDGET"

#: Who set the limit in force.
ADMINISTRATOR = "your administrator"
SESSION = "this session"
SETTINGS = "the settings"

#: A rough size of a token, for what was added to the conversation since the last call.
CHARS_PER_TOKEN = 4

_OFF = ("off", "none", "no", "false")
_SCALES = {"": 1, "k": 1_000, "m": 1_000_000}
_AMOUNT = re.compile(
    r"^(?P<more>\+)?\s*(?P<dollar>\$)?\s*(?P<number>\d+(?:[.,]\d+)?)\s*(?P<scale>[km]?)\s*"
    r"(?P<unit>usd|dollars?|tokens?|tok)?$",
    re.IGNORECASE,
)


class BudgetError(ValueError):
    """A limit that cannot be set, said in words for the person."""


@dataclass(frozen=True)
class Budget:
    """The limit in force; both figures ``None`` when there is none."""

    max_cost_usd: float | None = None
    max_tokens: int | None = None
    #: Who set it: :data:`ADMINISTRATOR`, :data:`SESSION` or :data:`SETTINGS`.
    by: str = ""

    @property
    def limited(self) -> bool:
        return self.max_cost_usd is not None or self.max_tokens is not None

    def stored(self) -> dict[str, Any]:
        """As a session keeps its own choice. No limit is a choice too."""
        kept: dict[str, Any] = {}
        if self.max_cost_usd is not None:
            kept["maxCostUsd"] = self.max_cost_usd
        if self.max_tokens is not None:
            kept["maxTokens"] = self.max_tokens
        return kept or {"off": True}


def _cost(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def _tokens(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 1:
        return None
    return int(value)


def problems(said: dict[str, Any], source: str) -> list[str]:
    """What is wrong with a ``budget`` setting. A figure that is not one limits nothing."""
    found = []
    for key, read in (("maxCostUsd", _cost), ("maxTokens", _tokens)):
        if key in said and said[key] is not None and read(said[key]) is None:
            found.append(f"{source}: budget.{key} is not a number above zero, so it limits nothing")
    return found


def of(settings: Settings, chosen: dict[str, Any] | None) -> Budget:
    """The limit in force for a session that chose ``chosen`` (empty: it chose nothing)."""
    said = settings.budget
    held = Budget(_cost(said.get("maxCostUsd")), _tokens(said.get("maxTokens")))
    if KEY in settings.locked:
        return Budget(held.max_cost_usd, held.max_tokens, ADMINISTRATOR)
    if chosen:
        own = Budget(_cost(chosen.get("maxCostUsd")), _tokens(chosen.get("maxTokens")), SESSION)
        # A record that names no figure and does not say "off" chose nothing:
        # a session file somebody damaged must not read as "no limit".
        if own.limited or chosen.get("off") is True:
            return own
    return Budget(held.max_cost_usd, held.max_tokens, SETTINGS if held.limited else "")


def named_at_start(given: str | None = None) -> dict[str, Any] | None:
    """What ``--budget`` or the environment asks for; ``None`` when neither names a limit.

    Raises :class:`BudgetError` for a value that is not a limit: a run that was
    asked to stay under a figure must not start without one.
    """
    word = given if given is not None else os.environ.get(ENV)
    if word is None or not word.strip():
        return None
    return parse(word, Budget(), spent_usd=0.0, spent_tokens=0).stored()


def parse(word: str, held: Budget, *, spent_usd: float, spent_tokens: int) -> Budget:
    """The limit ``/budget <word>`` asks for, on top of the one in force.

    ``5``, ``$5`` and ``5 usd`` are dollars; ``200k tokens`` is tokens; a
    leading ``+`` is that much more than was spent so far; ``off`` is no limit.
    A figure of one kind leaves the limit of the other kind as it was.
    """
    text = word.strip()
    if text.lower() in _OFF:
        return Budget(by=SESSION)
    match = _AMOUNT.match(text)
    if match is None:
        raise BudgetError(
            f"{text!r} is not a limit. Say an amount in dollars (5), a number of tokens "
            "(500k tokens), that much more than was spent so far (+2), or off."
        )
    unit = (match["unit"] or "").lower()
    in_tokens = unit.startswith("tok")
    if in_tokens and match["dollar"]:
        raise BudgetError(f"{text!r} names both dollars and tokens: say one.")
    amount = float(match["number"].replace(",", ".")) * _SCALES[match["scale"].lower()]
    if amount <= 0:
        raise BudgetError("A limit is above zero; off lifts it.")
    if in_tokens:
        most = int(amount) + (spent_tokens if match["more"] else 0)
        return Budget(held.max_cost_usd, most, SESSION)
    cost = amount + (spent_usd if match["more"] else 0.0)
    return Budget(round(cost, 6), held.max_tokens, SESSION)


@dataclass(frozen=True)
class Standing:
    """Where a session stands against its limit."""

    budget: Budget
    model: str
    #: ``None`` when the session's model has no price and nothing has been priced yet.
    spent_usd: float | None
    spent_tokens: int
    #: What the next call sends: the conversation after the last call, and what
    #: was added to it since.
    next_tokens: int
    prices: models.Prices | None

    @property
    def unmeasured(self) -> bool:
        """A cost limit on a model without a price, and no token limit beside it."""
        budget = self.budget
        return budget.max_cost_usd is not None and self.prices is None and budget.max_tokens is None

    def reached(self) -> str | None:
        """Why no model call may start now, in a sentence; ``None`` when one may."""
        budget = self.budget
        if self.unmeasured:
            return (
                f"The limit of {dollars(budget.max_cost_usd)} cannot be measured: {self.model} "
                "has no price the engine knows"
            )
        if budget.max_cost_usd is not None and self.prices is not None:
            spent = self.spent_usd or 0.0
            sending = self.next_tokens * self.prices.input / 1_000_000
            if spent >= budget.max_cost_usd:
                return f"{dollars(spent)} of {dollars(budget.max_cost_usd)} is spent"
            if spent + sending > budget.max_cost_usd:
                return (
                    f"{dollars(spent)} of {dollars(budget.max_cost_usd)} is spent, and sending "
                    f"the conversation again costs about {dollars(sending)}"
                )
        if budget.max_tokens is not None:
            if self.spent_tokens >= budget.max_tokens:
                return f"{self.spent_tokens:,} of {budget.max_tokens:,} tokens are used"
            if self.spent_tokens + self.next_tokens > budget.max_tokens:
                return (
                    f"{self.spent_tokens:,} of {budget.max_tokens:,} tokens are used, and "
                    f"sending the conversation again takes about {self.next_tokens:,}"
                )
        return None

    def line(self) -> str:
        """One line for ``/status`` and ``/budget``; ``""`` when nothing is limited."""
        budget = self.budget
        if not budget.limited:
            return ""
        parts = []
        if budget.max_cost_usd is not None:
            if self.prices is None and self.spent_usd is None:
                parts.append(f"{dollars(budget.max_cost_usd)} (no price is known for {self.model})")
            else:
                left = max(0.0, budget.max_cost_usd - (self.spent_usd or 0.0))
                parts.append(f"{dollars(budget.max_cost_usd)} ({dollars(left)} left)")
        if budget.max_tokens is not None:
            left_tokens = max(0, budget.max_tokens - self.spent_tokens)
            parts.append(f"{budget.max_tokens:,} tokens ({left_tokens:,} left)")
        return f"{' and '.join(parts)}, set by {budget.by}"


def dollars(amount: float | None) -> str:
    """An amount as the person reads it: cents, or more places for less than a cent."""
    value = amount or 0.0
    return f"${value:.2f}" if value >= 0.01 or value == 0 else f"${value:.4f}"


def ways_out(standing: Standing) -> str:
    """What the person can do about a limit that was reached."""
    if standing.budget.by == ADMINISTRATOR:
        return "The limit is set by your administrator and cannot be changed here."
    if standing.unmeasured:
        return (
            f'Say what {standing.model} costs under "prices" in the settings, limit tokens '
            "instead (/budget 500k tokens), or lift the limit (/budget off)."
        )
    return "/budget +<amount> allows that much more, and /budget off lifts the limit."
