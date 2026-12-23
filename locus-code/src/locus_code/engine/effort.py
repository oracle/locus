# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How hard a model thinks: one setting for every model that has one.

Providers name it differently and take different levels. Claude takes
``effort`` in ``output_config``; the OpenAI reasoning models take
``reasoning_effort``, whoever serves them. Here it is one scale of five
levels, and this module knows three things about a model:

- which of the levels it takes (:func:`levels`);
- which one it runs at when nobody chose (:func:`usual`);
- which one is sent for a level a person asked for (:func:`held`): the level
  itself, or the highest the model takes below it.

The tables are what the providers answered when asked. A model newer than
the tables may take other levels, and its provider says which when it
refuses one: :func:`refused` reads that answer.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from locus_code.engine.settings import home

#: The scale, lowest first.
LEVELS = ("low", "medium", "high", "xhigh", "max")
#: Not a level: what the model runs at when nobody chose.
DEFAULT = "default"
#: Other words for :data:`DEFAULT`.
_DEFAULT_WORDS = frozenset({DEFAULT, "auto", "unset", "none", "off"})

ABOUT = {
    "low": "quick answers, least thought",
    "medium": "balanced",
    "high": "more thought on each step",
    "xhigh": "extended thought, for hard problems",
    "max": "as much as the model has; slow, and it costs the most",
    DEFAULT: "what the model runs at when nobody chose",
}

#: Kept for one session only: the level that costs the most should not be
#: what every later session starts at without anybody deciding so.
SESSION_ONLY = frozenset({"max"})

PREFERENCES_FILE = "preferences.json"

#: The providers whose OpenAI-style requests carry ``reasoning_effort``.
OPENAI_KINDS = frozenset({"openai", "oci", "openrouter", "openai-compatible"})

_CLAUDE = re.compile(
    r"^claude-(?:opus-(?:4-[6-9]|[5-9])|sonnet-(?:4-[6-9]|[5-9])|haiku-[5-9]|fable-\d|mythos-\d)"
)
#: The first Claude models with the setting have no level between high and max.
_CLAUDE_NO_XHIGH = re.compile(r"^claude-(?:opus|sonnet)-4-6")
_CLAUDE_MEDIUM = re.compile(r"^claude-(?:opus|sonnet|haiku)-5-5")
_CLAUDE_XHIGH = re.compile(r"^claude-opus-4-7")

#: OpenAI models that take every level: GPT-5.6 and later, the Codex models
#: from 5.3 and the ``-pro`` models from 5.5.
_GPT_ALL = re.compile(
    r"^gpt-(?:5\.[6-9]|[6-9]|[1-9]\d)|^gpt-5\.[3-9](?:\.\d+)?-codex|^gpt-5\.[5-9]-pro"
)
#: Up to ``xhigh``: GPT-5.2 to 5.5.
_GPT_XHIGH = re.compile(r"^gpt-5\.[2-5](?:$|[-.])|^gpt-5\.1-codex-max")
#: Up to ``high``: the first GPT-5 models and the o-series.
_GPT_HIGH = re.compile(r"^gpt-5(?:$|-|\.[01](?:$|-))|^o[1-9](?:$|-)")


def claude_name(model: str) -> str:
    """``model`` as Anthropic names it: no vendor in front, dashes for dots."""
    return model.strip().lower().rsplit("/", 1)[-1].replace(".", "-")


def _gpt_name(kind: str, model: str) -> str | None:
    """The OpenAI name in ``model``, or ``None`` when it is another vendor's."""
    name = model.strip().lower()
    if kind == "oci":
        # A cloud id names its vendor first: ``openai.gpt-6-sol``.
        if not name.startswith("openai."):
            return None
        return name.removeprefix("openai.")
    vendor, _, rest = name.rpartition("/")
    if vendor and vendor.rsplit("/", 1)[-1] != "openai":
        return None
    return rest


def levels(kind: str, model: str) -> tuple[str, ...]:
    """The levels ``model`` takes; empty when it has no such setting.

    ``kind`` is the provider that builds the model, ``model`` its name there.
    """
    if kind == "anthropic":
        name = claude_name(model)
        if not _CLAUDE.match(name):
            return ()
        return (
            tuple(lv for lv in LEVELS if lv != "xhigh") if _CLAUDE_NO_XHIGH.match(name) else LEVELS
        )
    if kind in OPENAI_KINDS:
        gpt = _gpt_name(kind, model)
        if gpt is None:
            return ()
        if _GPT_ALL.match(gpt):
            return LEVELS
        if _GPT_XHIGH.match(gpt):
            return LEVELS[:4]
        if _GPT_HIGH.match(gpt):
            return LEVELS[:3]
    return ()


def usual(kind: str, model: str) -> str | None:
    """The level ``model`` runs at when nobody chose.

    ``None`` where nothing is sent and the provider's own default applies:
    it is not the same for every model, and the provider does not say.
    """
    if kind != "anthropic" or not levels(kind, model):
        return None
    name = claude_name(model)
    if _CLAUDE_MEDIUM.match(name):
        return "medium"
    if _CLAUDE_XHIGH.match(name):
        return "xhigh"
    return "high"


def word(wanted: Any) -> str | None:
    """``wanted`` as a level name or :data:`DEFAULT`; ``None`` when it is neither."""
    text = str(wanted or "").strip().lower()
    if text in LEVELS:
        return text
    return DEFAULT if text in _DEFAULT_WORDS else None


def at_most(wanted: str, taken: tuple[str, ...]) -> str | None:
    """The highest level in ``taken`` that is not above ``wanted``; the lowest when all are."""
    if not taken:
        return None
    limit = LEVELS.index(wanted)
    below = [lv for lv in taken if LEVELS.index(lv) <= limit]
    return below[-1] if below else taken[0]


def held(kind: str, model: str, wanted: Any, taken: tuple[str, ...] | None = None) -> str | None:
    """The level sent to ``model`` for what a person ``wanted``.

    ``None`` when nothing is sent: the model has no such setting, or nobody
    chose and the provider's default applies. ``taken`` overrides the table,
    for a model whose provider said what it takes.
    """
    takes = levels(kind, model) if taken is None else taken
    if not takes:
        return None
    level = word(wanted)
    if level is None or level == DEFAULT:
        level = usual(kind, model)
        if level is None:
            return None
    return at_most(level, takes)


_NAMED = re.compile(r"'([a-z]+)'")
_REFUSAL = re.compile(
    r"(?:supported values are|input should be)[:\s]*((?:'[a-z]+'[,\s]*(?:and|or)?[,\s]*)+)", re.I
)


#: Every value a provider's effort setting can have, the ones below ``low`` included.
_EFFORT_WORDS = frozenset({*LEVELS, "none", "minimal"})


def refused(error: str) -> tuple[str, ...] | None:
    """The levels a provider said it takes when it refused one; ``None`` for any other error.

    Not every refusal names the setting, so it is known by what it lists:
    two or more values, each of them one the setting can have.
    """
    text = error.replace("\\'", "'").replace('\\"', '"')
    match = _REFUSAL.search(text)
    if match is None:
        return None
    named = set(_NAMED.findall(match.group(1).lower()))
    if len(named) < 2 or not named <= _EFFORT_WORDS:
        return None
    return tuple(lv for lv in LEVELS if lv in named)


# ------------------------------------------------- kept between sessions --


def _preferences() -> dict[str, Any]:
    try:
        data = json.loads((home() / PREFERENCES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def saved(model: str) -> str | None:
    """The level the person last chose for ``model`` (``provider:model``), if any."""
    kept = _preferences().get("effort")
    level = kept.get(model) if isinstance(kept, dict) else None
    return level if level in LEVELS else None


def save(model: str, level: str | None) -> Path:
    """Keep ``level`` for later sessions on ``model``; ``None`` forgets it. Returns the file."""
    path = home() / PREFERENCES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _preferences()
    kept = data.get("effort")
    kept = dict(kept) if isinstance(kept, dict) else {}
    if level is None:
        kept.pop(model, None)
    else:
        kept[model] = level
    if kept:
        data["effort"] = kept
    else:
        data.pop("effort", None)
    # Written whole and moved into place: a reader never sees half a file.
    draft = path.with_name(f".{path.name}.{os.getpid()}")
    draft.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(draft, path)
    return path
