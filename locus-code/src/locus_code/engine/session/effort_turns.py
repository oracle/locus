# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""How hard the model thinks, for this session: what is asked for, what the model takes,
and ``/effort``.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from locus_code.engine import effort as effort_mod
from locus_code.engine import (
    models,
)
from locus_code.engine import tools as tools_mod
from locus_code.engine.session.common import log
from locus_code.engine.views import (
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: Between a subagent's model name and the effort level its agent file names.
#: No model name holds it, and it never leaves the engine.
_EFFORT_MARK = "\x00effort="


def effort_levels(self: Session) -> tuple[str, ...]:
    """The effort levels this session's model takes; empty when it has no such setting."""
    learned = self._effort_learned.get(self.meta.model)
    return models.effort_levels(self.meta.model) if learned is None else learned


def effort_wanted(self: Session, model: str | None = None) -> tuple[str, str]:
    """The level asked for (a level, or ``default``), and who asked.

    The administrator's setting first, then what was chosen in this
    session, what was last chosen for the model, and the settings.
    ``model`` is this session's own unless a subagent's is named.
    """
    settings = self.settings
    named = effort_mod.word(settings.reasoning.get("effort"))
    if named and "reasoning" in settings.locked:
        return named, "administrator"
    own = effort_mod.word(self.meta.effort)
    if own:
        return own, "session"
    kept = effort_mod.saved(model or self.meta.model)
    if kept:
        return kept, "saved"
    if named:
        return named, "settings"
    return effort_mod.DEFAULT, "default"


def _wired(self: Session, spec: Any) -> Any:
    """``spec`` as the task tools take it.

    They hand a subagent's model name to :meth:`_child_model` and nothing
    else, so the level an agent file names travels on that name.
    """
    level = tools_mod.agent_effort(spec)
    if level is None:
        return spec
    return spec.model_copy(
        update={"model": f"{spec.model or self.meta.model}{_EFFORT_MARK}{level}"}
    )


def _child_model(self: Session, named: str) -> Any:
    """The model of a subagent that names its own model or its own effort level.

    Its agent file's level first, then what holds for the session; where
    the administrator set the level, that one.
    """
    name, _, own = named.partition(_EFFORT_MARK)
    wanted, who = self.effort_wanted(name)
    if own and who != "administrator":
        wanted = own
    return models.build_model(
        name, self.settings, effort=wanted, taken=self._effort_learned.get(name)
    )


def effort_held(self: Session) -> str | None:
    """The level this session's model is sent; ``None`` when none is."""
    return models.effort_held(
        self.meta.model, self.effort_wanted()[0], self._effort_learned.get(self.meta.model)
    )


def effort_shown(self: Session) -> str | None:
    """The level as a person is shown it; ``None`` for a model without the setting."""
    if not self.effort_levels():
        return None
    return self.effort_held() or effort_mod.DEFAULT


def _effort_line(self: Session) -> str:
    """What holds now, and why, as one sentence."""
    model = self.meta.model
    takes = self.effort_levels()
    if not takes:
        return f"{model} has no effort setting."
    wanted, who = self.effort_wanted()
    held = self.effort_held()
    said = f"Effort is {held}" if held else "No effort level is sent"
    why = {
        "administrator": f"set by your administrator ({self.settings.managed})",
        "session": "chosen for this session",
        "saved": f"your last choice for {model}",
        "settings": "from the settings",
        "default": (
            f"what {model} usually runs at" if held else f"{model} runs at its provider's default"
        ),
    }[who]
    if held and wanted in effort_mod.LEVELS and wanted != held:
        why += f"; {wanted} was asked for, and {held} is the nearest {model} takes"
    return f"{said}: {why}."


async def set_effort(self: Session, wanted: str) -> tuple[str, str]:
    """Change how hard the model thinks. Returns what a person is told: a title and a line.

    The choice holds for this session and is kept for later ones on the
    same model, except the costliest level. ``default`` forgets it.
    Raises :class:`ValueError` for a word that is not a level, and where
    the administrator set the level.
    """
    level = effort_mod.word(wanted)
    if level is None:
        raise ValueError(
            f"{wanted.strip() or 'That'} is not an effort level. Choose one of "
            f"{', '.join(effort_mod.LEVELS)}, or default."
        )
    if self.effort_wanted()[1] == "administrator":
        raise ValueError(
            f"The effort level is set by your administrator ({self.settings.managed}) "
            "and cannot be changed here."
        )
    model = self.meta.model
    takes = self.effort_levels()
    forgets = level == effort_mod.DEFAULT
    before, saved_before = self.meta.effort, effort_mod.saved(model)
    self.meta.effort = "" if forgets else level
    kept = False
    if takes:
        if forgets:
            effort_mod.save(model, None)
        elif level not in effort_mod.SESSION_ONLY:
            effort_mod.save(model, level)
            kept = True
    try:
        self._build()
    except Exception:
        self.meta.effort = before
        if takes:
            effort_mod.save(model, saved_before)
        self._build()
        raise
    self.store.save_meta(self.meta)
    await self.host.model(model)
    if not takes:
        return (
            f"{model} has no effort setting",
            "Nothing changes on this model. "
            + (
                "The choice is forgotten."
                if forgets
                else f"{level} holds for this session, on a model that has the setting."
            ),
        )
    held = self.effort_held()
    if forgets:
        return (f"Effort is {held or 'the provider default'}", self._effort_line())
    notes = []
    if held != level:
        notes.append(f"{level} is more than {model} takes, so it runs at {held}.")
    notes.append(
        f"It is kept for later sessions on {model}."
        if kept
        else f"{level} holds for this session only: it is not kept for later ones."
    )
    return (f"Effort is now {held}", " ".join(notes))


async def _effort_refused(self: Session, error: str) -> str:
    """After a failed turn: was it the provider refusing the effort level?

    The refusal names the levels the model takes. They are remembered,
    the level is brought down to one of them, and the person is told what
    happened; ``""`` for any other error.
    """
    named = effort_mod.refused(error)
    sent = self.effort_held()
    if named is None or sent is None or sent in named:
        return ""
    model = self.meta.model
    self._effort_learned[model] = named
    try:
        self._build()
    except Exception:  # the turn already failed; this must not hide why
        log.debug("could not rebuild after an effort refusal", exc_info=True)
        return ""
    with contextlib.suppress(Exception):
        await self.host.model(model)
    now = self.effort_held()
    takes = ", ".join(named) if named else "none of the five levels"
    return (
        f"{model} does not take effort {sent}: it takes {takes}. "
        + (f"Effort is now {now}" if now else "No effort level is sent from now on")
        + ". Send your message again."
    )


async def _effort_turn(self: Session, wanted: str) -> TurnResult:
    """``/effort [level]``: how hard the model thinks, shown or changed."""
    done = TurnResult(stop_reason="end_turn")
    word = wanted.strip().lower()
    if word in ("", "status"):
        takes = self.effort_levels()
        said = self._effort_line()
        if takes:
            said += f" {self.meta.model} takes {', '.join(takes)}."
            if self.effort_wanted()[1] != "administrator":
                said += " Change it with /effort <level>, or /effort default."
        await self.host.notice("info", "Effort", said)
        return done
    try:
        await self.choose_effort(word)
    except ValueError as exc:
        await self.host.notice("warning", "Effort was not changed", str(exc))
    return done


async def choose_effort(self: Session, wanted: str) -> None:
    """Change the effort level and say what now holds. Raises as :meth:`set_effort` does."""
    title, line = await self.set_effort(wanted)
    await self._tell("info", title, line)
