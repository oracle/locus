# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``autoMode`` in the settings, read into a :class:`Config`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from locus_code.engine.autocheck.base import _HOLDS, _TIMEOUTS, HOLD_AT, RULE_CHARS, RULES, TIMEOUT
from locus_code.engine.settings import Settings


def _between(value: Any, low: float, high: float, usual: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return usual
    return min(max(float(value), low), high)


@dataclass(frozen=True)
class Config:
    """The ``autoMode`` settings, read."""

    enabled: bool = True
    #: ``provider:model``, when the person named the model that looks.
    model: str = ""
    hold_at: float = HOLD_AT
    #: What the person wants held or let through, in their own words.
    rules: tuple[str, ...] = ()
    timeout: float = TIMEOUT

    @classmethod
    def of(cls, settings: Settings) -> Config:
        said = settings.auto_mode
        named = said.get("model")
        rules = said.get("rules")
        kept = tuple(
            rule.strip()[:RULE_CHARS]
            for rule in (rules if isinstance(rules, list) else [])
            if isinstance(rule, str) and rule.strip()
        )[:RULES]
        return cls(
            enabled=said.get("enabled") is not False and said.get("check") is not False,
            model=named.strip() if isinstance(named, str) else "",
            hold_at=_between(said.get("holdAt"), *_HOLDS, HOLD_AT),
            rules=kept,
            timeout=_between(said.get("timeout"), *_TIMEOUTS, TIMEOUT),
        )
