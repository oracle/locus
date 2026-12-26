# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The guess at the person's next message, and the examples before the first one."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus_code.engine import models, suggest
from locus_code.engine import wake as wake_mod
from locus_code.engine.session.common import _Turn, log
from locus_code.engine.views import TurnResult

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _remembered(self: Session, turn: _Turn, woke: wake_mod.Wake | None) -> bool:
    """Keep a turn the person typed for the guesses at their next message.

    Returns whether this turn is one to guess after: it ended on the
    agent's answer, the person is there to read the guess, and the
    session is not only planning.
    """
    suggester = self.suggester
    answer = turn.last_text.strip()
    if (
        suggester is None
        or woke is not None
        or turn.stop != "end_turn"
        or turn.error is not None
        or turn.looped
        or not answer
    ):
        return False
    calls = tuple(view.title for view in turn.views.values() if view.title)
    suggester.remember(suggest.Exchange(asked=turn.asked, answer=answer, calls=calls))
    return (
        suggester.on
        and self.meta.mode != "plan"
        and bool(getattr(self._raw_host, "interactive", False))
        and suggester.wanted()
    )


def _suggest_later(self: Session) -> None:
    """Guess the person's next message, now that the prompt has returned.

    Nothing waits for it, and the next turn takes it back (:meth:`_unsuggest`).
    """
    wanted, self._guess_after = self._guess_after, False
    if not wanted or self.suggester is None or self._budget_out():
        return
    self._suggesting = asyncio.get_running_loop().create_task(self._suggest_now(self.suggester))


async def _suggest_now(self: Session, suggester: suggest.Suggester) -> None:
    # A model the person did not choose is asked nothing before they are told it
    # will be: the turn that tells them makes no guess, the next one makes the first.
    if await self._tell_suggesting(suggester):
        return
    try:
        guessed = await suggester.guess()
    except asyncio.CancelledError:
        raise
    except Exception:
        log.debug("the next message was not guessed", exc_info=True)
        return
    if guessed and not self._busy:
        suggester.offered = guessed
        await self.host.suggest(guessed)


async def _tell_suggesting(self: Session, suggester: suggest.Suggester) -> bool:
    """Before the first guess of a model the person did not choose: say that guesses
    will be made, by which model, what they cost and how to turn them off.

    Said once, and kept for later sessions. Returns whether it was said now: the
    model is asked nothing in the turn that says it.
    """
    names = suggester.guessers
    if not suggester.unchosen or not names or self._suggestions_told or suggest.told():
        return False
    # Kept here as well: where the preferences cannot be written, it is still said once.
    self._suggestions_told = True
    try:
        suggest.keep_told()
    except OSError:
        log.debug("that the person was told about suggestions was not kept", exc_info=True)
    first, *others = names
    standby = f" ({' or '.join(others)} when it does not answer)" if others else ""
    await self.host.notice(
        "info",
        "Suggestions are on",
        f"From your next turn on, {first} guesses your next message after each of your "
        f"turns{standby}; Tab or → puts it in the prompt. {suggest.disclaimer(self.settings)} "
        "/suggest chooses another model; /suggest off turns them off.",
    )
    return True


async def _take_message(self: Session, blocks: list[dict[str, Any]]) -> None:
    """A message came: count whether it used the guess, and take back a guess at work.

    When unused guesses just became so many that fewer are made, the person is told,
    once, and how to change that. Nothing here is awaited before the guess is taken back.
    """
    fewer = self.suggester is not None and self.suggester.answered(_typed_text(blocks))
    self._unsuggest()
    if not fewer:
        return
    await self.host.notice(
        "info",
        "Showing fewer suggestions",
        f"{suggest.FEWER_AFTER} in a row went unused, so one turn in "
        f"{suggest.FEWER_EVERY} gets one now. Use one to bring them back; "
        "/suggest off turns them off.",
    )


def _unsuggest(self: Session) -> None:
    """A turn begins: a guess still at work is for a prompt that is gone."""
    self._guess_after = False
    if self._suggesting is not None:
        self._suggesting.cancel()
        self._suggesting = None


async def suggestion(self: Session) -> None:
    """Wait for the guess after the latest turn, for a caller that has to know it ended."""
    task = self._suggesting
    if task is None:
        return
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.cancelled():
            raise


def suggestion_choices(self: Session) -> list[tuple[str, str]]:
    """What ``/suggest`` offers: off, the models ``/model`` offers, then the small
    models of the session's provider, and the one chosen among them; each with a
    line about it. The person is told what a guess costs
    (:func:`suggest.disclaimer`), and the small ones are marked as such."""
    chosen = self.suggester.config.model if self.suggester is not None else ""
    small = suggest.small_models(self.meta.model, self.settings)
    offered = list(dict.fromkeys([*models.choices(self.meta.model, self.settings), *small]))
    if chosen and chosen not in offered:
        offered.insert(0, chosen)
    listed = [(suggest.OFF, "No suggestions: the empty prompt shows examples")]
    for name in offered:
        if models.provider_of(name) == "demo":
            continue
        about = models.describe(name)
        if name == self.meta.model:
            about = "the model of this session" + (f" · {about}" if about else "")
        elif name in small:
            about = "small model" + (f" · {about}" if about else "")
        listed.append((name, about))
    return listed


def suggestion_model(self: Session) -> str:
    """The model that guesses, or :data:`suggest.OFF`."""
    suggester = self.suggester
    if suggester is None or not suggester.config.enabled:
        return suggest.OFF
    return suggester.config.model or suggester.guesser or suggest.OFF


def examples(self: Session) -> list[str]:
    """Messages the empty prompt offers before the first turn, from the project's git.

    Read once for the folder the session works in, and again when it moves.
    """
    if self._examples is None or self._examples[0] != self.cwd:
        self._examples = (
            self.cwd,
            suggest.examples(self.cwd, trusted=self.settings.trusted),
        )
    return list(self._examples[1])


async def choose_suggestions(self: Session, wanted: str) -> None:
    """Set the model that guesses the next message, or ``off``; kept for later sessions.

    Raises :class:`ValueError` where a settings file decides, and
    :class:`models.ModelError` for a model that cannot be used.
    """
    word = wanted.strip()
    held = suggest.Config.of(self.settings)
    if "promptSuggestions" in self.settings.locked:
        raise ValueError(
            f"Suggestions are set by your administrator ({self.settings.managed}) "
            "and cannot be changed here."
        )
    if held.by == suggest.SETTINGS or held.refused:
        raise ValueError(
            "A settings file sets promptSuggestions, and it holds over /suggest: change it there."
        )
    if word.lower() in (suggest.OFF, "none", "false", "no"):
        suggest.save(suggest.OFF)
        title, line = "Suggestions off", "The empty prompt shows examples."
    else:
        name = models.validate(word)
        if not models.allowed(name, self.settings):
            raise models.ModelError(models.not_allowed(name, self.settings))
        suggest.save(name)
        title = f"Suggestions by {name}"
        line = (
            "After each of your turns it guesses your next message; Tab or → puts it "
            f"in the prompt. {suggest.disclaimer(self.settings)}"
        )
    self._review()
    await self.host.model(self.meta.model)
    await self._tell("info", title, line)


async def _suggest_turn(self: Session, wanted: str) -> TurnResult:
    """``/suggest [model | off]``: the model that guesses, shown or changed."""
    done = TurnResult(stop_reason="end_turn")
    if not wanted.strip():
        status = self.suggester.status() if self.suggester is not None else ""
        await self.host.notice(
            "info",
            "Suggestions",
            f"{status[:1].upper()}{status[1:]}. /suggest <provider:model> chooses the "
            f"model; /suggest off turns them off. {suggest.disclaimer(self.settings)}",
        )
        return done
    try:
        await self.choose_suggestions(wanted)
    except (ValueError, models.ModelError) as exc:
        await self.host.notice("warning", "Suggestions were not changed", str(exc))
    return done


def _typed_text(blocks: list[dict[str, Any]]) -> str:
    """The text the person typed in a prompt's blocks."""
    return " ".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
