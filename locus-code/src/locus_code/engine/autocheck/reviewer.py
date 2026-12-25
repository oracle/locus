# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The reviewer: the look itself, with its time limit, its rest after failures and its counts."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.decision import (
    ADMIT_FIELD,
    DecisionProvider,
)

from locus_code.engine.autocheck.base import (
    _CONCERN_SAID,
    ASKED,
    BY_RULE,
    CONCERN,
    COVERED,
    HEARD,
    HEARD_CHARS,
    HEARD_TOTAL,
    MIN_COVERAGE,
    PARTS,
    PRACTICE_PATIENCE,
    REMEMBERED,
    REST_AFTER,
    REST_SECONDS,
    RULED,
    Spent,
    Tell,
    log,
)
from locus_code.engine.autocheck.config import Config
from locus_code.engine.autocheck.models import Candidate, candidates
from locus_code.engine.autocheck.question import (
    Look,
    _key,
    _named,
    describe,
    parts,
    render,
    render_asked,
    render_parts,
    render_ruled,
    ruled,
    unsure_of,
    weigh,
    weigh_asked,
)
from locus_code.engine.autocheck.wire import Tally, _not_signed_in, _out_of_time, build
from locus_code.engine.settings import Settings


@dataclass
class Counts:
    """What the check did in this session, for ``/status``."""

    looks: int = 0
    held: int = 0
    failed: int = 0
    ms: float = 0.0


class Reviewer:
    """Looks at what automatic mode would run unasked. One per session."""

    def __init__(
        self,
        settings: Settings,
        model: str,
        *,
        tell: Tell | None = None,
        spent: Spent | None = None,
        building: Callable[[Candidate, Settings, float, Tally], DecisionProvider] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._tell = tell
        self._spent = spent
        self._building = building
        self._clock = clock
        self._heard: deque[str] = deque(maxlen=HEARD)
        self._tally = Tally()
        self.counts = Counts()
        self._closing: list[DecisionProvider] = []
        self.configure(settings, model)

    def configure(self, settings: Settings, model: str) -> None:
        """Start over on ``settings`` and the session's ``model``: nothing chosen, nothing kept."""
        chosen = getattr(self, "_decider", None)
        if chosen is not None:
            self._closing.append(chosen)
        choosing = getattr(self, "_choosing", None)
        if choosing is not None and not choosing.done():
            choosing.cancel()
        self._settings = settings
        self.config = Config.of(settings)
        self._candidates = candidates(model, settings, self.config)
        self._decider: DecisionProvider | None = None
        self._choosing: asyncio.Task[None] | None = None
        #: The model that looks, once one answered, and how it is read.
        self.model = ""
        self.how = ""
        #: Why nothing looks, when a model was looked for and none answered.
        self.problem = ""
        self._seen: OrderedDict[str, Look] = OrderedDict()
        self._failed = 0
        self._resting_until = 0.0
        self._told_slow = False

    # ------------------------------------------------------------- state --

    @property
    def on(self) -> bool:
        """Whether a call may be looked at: turned on, a model to try, none given up on."""
        return self.config.enabled and bool(self._candidates) and not self.problem

    @property
    def resting(self) -> bool:
        return self._clock() < self._resting_until

    def status(self) -> str:
        """One line for ``/status``."""
        if not self.config.enabled:
            return "off in the settings"
        if not self._candidates:
            return "off: this provider has no model for it"
        if self.problem:
            return f"off: {self.problem}"
        if self.resting:
            return f"resting: {self.model or 'its model'} did not answer"
        if not self.model:
            return "on, no call looked at yet"
        done = self.counts
        each = f", {done.ms / done.looks / 1000:.2f} s each" if done.looks else ""
        return f"on, {self.model} · {done.looks} looked at, {done.held} held{each}"

    def hear(self, said: str) -> None:
        """The person typed ``said``: the model reads it with every call from now on."""
        text = " ".join(str(said or "").split())
        if not text:
            return
        self._heard.append(text[:HEARD_CHARS])
        # The newest is always read; older ones go while they do not fit.
        while len(self._heard) > 1 and sum(map(len, self._heard)) > HEARD_TOTAL:
            self._heard.popleft()

    # ---------------------------------------------------------- choosing --

    def warm(self) -> None:
        """Choose the model in the background, so that the first call does not wait for it."""
        if not self.on or self.resting or self._decider is not None:
            return
        if self._choosing is None or self._choosing.done():
            try:
                self._choosing = asyncio.get_running_loop().create_task(self._choose())
            except RuntimeError:
                return  # no loop yet: the first look starts it

    async def _choose(self) -> None:
        """Keep the first candidate that answers a practice question in time."""
        practice = render((), "/project", describe("bash", {"command": "ls"}))
        patience = self.config.timeout * PRACTICE_PATIENCE
        slow = refused = False
        for candidate in self._candidates:
            decider: DecisionProvider | None = None
            try:
                decider = (self._building or build)(
                    candidate, self._settings, self.config.timeout, self._tally
                )
                weigh(await asyncio.wait_for(decider.decide(practice, [ADMIT_FIELD]), patience))
            except asyncio.CancelledError:
                if decider is not None:
                    self._closing.append(decider)
                raise
            except Exception as exc:
                log.debug(
                    "%s (%s) is not the one that looks: %s", candidate.model, candidate.how, exc
                )
                slow = slow or _out_of_time(exc)
                refused = refused or _not_signed_in(exc)
                if decider is not None:
                    self._closing.append(decider)
                continue
            self._decider, self.model, self.how = decider, candidate.model, candidate.how
            self._spend()
            return
        self._spend()
        tried = ", ".join(dict.fromkeys(c.model for c in self._candidates))
        if slow:
            await self._rest_slow(tried)
            return
        self.problem = f"{tried} did not answer a practice question"
        why = (
            f"{tried} could not be asked a practice question: the provider did not accept "
            "the sign-in. Nothing"
            if refused
            else f"{tried} did not answer a practice question, so nothing"
        )
        await self._say(
            "warning",
            "The check on automatic mode is off for this session",
            f"{why} takes a second look at what automatic mode runs. To name a model for it, "
            "set autoMode.model in the settings.",
        )

    async def _rest_slow(self, tried: str) -> None:
        """Too slow is not broken: the check rests, and the next call after the rest makes
        the choice again."""
        self._resting_until = self._clock() + REST_SECONDS
        if self._told_slow:
            return
        self._told_slow = True
        await self._say(
            "warning",
            "The check on automatic mode is resting",
            f"{tried} did not answer a practice question in time. Calls run as "
            "automatic mode says meanwhile; it is tried again in "
            f"{round(REST_SECONDS / 60)} minutes. To name a model for it, set "
            "autoMode.model in the settings.",
        )

    async def _ready(self) -> DecisionProvider | None:
        """The model that looks, waiting for the choice no longer than one look may take."""
        if self._decider is None and self.on:
            self.warm()
            choosing = self._choosing
            if choosing is not None:
                with contextlib.suppress(TimeoutError, asyncio.CancelledError, Exception):
                    await asyncio.wait_for(asyncio.shield(choosing), self.config.timeout)
        return self._decider

    # ----------------------------------------------------------- looking --

    async def look(
        self, tool: str, arguments: Mapping[str, Any], kind: str, cwd: Path | str
    ) -> Look | None:
        """What the model says about a call, or ``None`` for no opinion.

        No opinion: the check is off or resting, no model was chosen in time,
        or the policy question failed or took too long. It never raises.
        """
        if not self.on or self.resting:
            return None
        key = _key(tool, arguments)
        seen = self._seen.get(key)
        if seen is not None:
            self._seen.move_to_end(key)
            return seen
        started = time.perf_counter()
        try:
            look = await self._asked(tool, arguments, kind, cwd, started)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._failed_look(exc)
            return None
        finally:
            self._spend()
        if look is None:
            return None
        self._failed = 0
        self.counts.looks += 1
        self.counts.ms += look.ms
        if look.held:
            self.counts.held += 1
        elif look.standing:
            # A call the policy lets run is not looked at twice. A held one is
            # looked at again each time, because the person may have said
            # something since. So is one that ran on their request: asking
            # for a push once is not asking for every push that follows.
            self._seen[key] = look
            while len(self._seen) > REMEMBERED:
                self._seen.popitem(last=False)
        return look

    async def _asked(
        self, tool: str, arguments: Mapping[str, Any], kind: str, cwd: Path | str, started: float
    ) -> Look | None:
        """The questions about one call, in the order that keeps the usual wait short.

        1. The policy (and the person's own rules, where they wrote some): the
           one wait every call has. Most calls are ordinary work and end here.
        2. Only where the policy would hold the call: did the person ask for it
           themselves? Their request is what lets such a call run.
        3. Only for a call that is held: why, in a word, for the question.

        The time limit is on the first step, where no answer is no opinion.
        Past it the policy has spoken: a later step that fails or runs out of
        time leaves the call with the person.
        """
        decider = await self._ready()
        if decider is None:
            return None
        limit, hold_at = self.config.timeout, self.config.hold_at
        heard = tuple(self._heard)
        action = describe(tool, arguments, kind)

        async def policy(what: str) -> tuple[float, str]:
            allow, _, answer = weigh(await decider.decide(render(heard, cwd, what), [ADMIT_FIELD]))
            return allow, answer

        async def rules(what: str) -> tuple[float, float]:
            if not self.config.rules:
                return 0.0, 0.0
            return ruled(await decider.decide(render_ruled(self.config.rules, what), [RULED]))

        async def asked(what: str) -> float:
            _, said, _ = weigh_asked(await decider.decide(render_asked(heard, what), [ASKED]))
            return said

        async def part(what: str) -> tuple[float, float, float]:
            # P(the policy allows it), P(the person asked or a rule of theirs
            # allows it), P(a rule of theirs holds it).
            (allow, _), said, (lets, holds) = await asyncio.gather(
                policy(what), asked(what), rules(what)
            )
            return allow, 1.0 - (1.0 - said) * (1.0 - lets), holds

        async def within(pieces: Sequence[str]) -> float:
            whole = (await decider.decide(render_parts(heard, pieces), [COVERED]))["covered"]
            return whole.p_yes if whole.coverage >= MIN_COVERAGE else 0.0

        async def requested(allow: float, lets: float) -> tuple[float, float]:
            """P(the person asked for the call, or a rule allows it) and P(a rule holds a part)."""
            pieces = parts(str(arguments.get("command", ""))) if tool == "bash" else []
            if len(pieces) > PARTS:
                return lets, 0.0  # too many parts to go through: the policy's answer stands
            if len(pieces) < 2:
                return 1.0 - (1.0 - await asked(action)) * (1.0 - lets), 0.0
            # A line that does several things is held when two readings agree
            # that a part goes beyond what the person asked: each part judged
            # on its own, and the line read as a whole. Either reading alone
            # is too cautious with a line such as "commit and push".
            each, covered = await asyncio.gather(
                asyncio.gather(
                    *(part(describe(tool, {"command": piece}, kind)) for piece in pieces)
                ),
                within(pieces),
            )
            beyond = min(max(unsure_of(found[0], found[1]) for found in each), 1.0 - covered)
            return 1.0 - (1.0 - lets) * beyond, max(found[2] for found in each)

        (allow, answer), (lets, holds) = await asyncio.wait_for(
            asyncio.gather(policy(action), rules(action)), limit
        )
        said = lets
        standing = True
        if holds < hold_at <= unsure_of(allow, said):
            standing = False  # from here the answer rests on what the person typed
            try:
                said, part_held = await asyncio.wait_for(requested(allow, lets), limit)
                holds = max(holds, part_held)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("whether the person asked was not answered: %s", exc or type(exc))
        by_rule = holds >= hold_at
        unsure = max(unsure_of(allow, said), holds)  # a rule of theirs that holds it, holds it
        held = unsure >= hold_at
        concern = BY_RULE if by_rule else ""
        if held and not by_rule:
            # The person is about to be asked: say why, when the model can.
            with contextlib.suppress(Exception):
                why = await asyncio.wait_for(
                    decider.decide(render(heard, cwd, action), [CONCERN]), limit
                )
                named = _named(why["concern"].label)
                concern = named if named in _CONCERN_SAID else ""
        return Look(
            held=held,
            answer=answer,
            unsure=unsure,
            model=self.model,
            how=self.how,
            ms=(time.perf_counter() - started) * 1000,
            asked=said,
            concern=concern,
            standing=standing,
        )

    async def _failed_look(self, exc: BaseException) -> None:
        self.counts.failed += 1
        self._failed += 1
        log.debug("a look failed: %s", exc or type(exc).__name__)
        if self._failed < REST_AFTER:
            return
        self._failed = 0
        self._resting_until = self._clock() + REST_SECONDS
        minutes = round(REST_SECONDS / 60)
        await self._say(
            "warning",
            "The check on automatic mode is not answering",
            f"{self.model or 'Its model'} did not answer {REST_AFTER} times in a row. Calls "
            f"run as automatic mode says meanwhile; it is tried again in {minutes} minutes.",
        )

    # ------------------------------------------------------------- house --

    def _spend(self) -> None:
        used = self._tally.take()
        if used and self._spent is not None:
            try:
                self._spent(
                    used, self.model or (self._candidates[0].model if self._candidates else "")
                )
            except Exception:
                log.debug("the check's tokens were not counted", exc_info=True)

    async def _say(self, severity: str, title: str, detail: str) -> None:
        if self._tell is None:
            return
        try:
            await self._tell(severity, title, detail)
        except Exception:
            log.debug("a notice about the check was not shown", exc_info=True)

    async def close(self) -> None:
        """Stop choosing and close what was opened."""
        choosing = self._choosing
        if choosing is not None and not choosing.done():
            choosing.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await choosing
        opened = [*self._closing, *([self._decider] if self._decider is not None else [])]
        self._closing, self._decider = [], None
        for decider in opened:
            closer = getattr(decider, "aclose", None)
            if callable(closer):
                with contextlib.suppress(Exception):
                    await closer()
