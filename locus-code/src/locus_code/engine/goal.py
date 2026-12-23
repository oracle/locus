# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A goal the session works toward until it is met: ``/goal``.

A turn ends when the agent thinks it is done. A goal is a condition the person
names once ("every test in tests/ passes"), and the end of a turn is then
checked against it: a second model call reads what the conversation shows was
done and says whether the condition holds. When it does not, the agent is sent
on with what is still missing, in the same turn, until the goal is met, the
agent needs the person, or the checks of one turn are used up.

The check judges from the record (the commands that ran and what they
returned, the files that changed), not from what the agent says about its
work. It has no tools and decides nothing else.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any

from locus_code.engine import models
from locus_code.engine.advisor import digest
from locus_code.engine.settings import Settings

#: How many times in one turn the agent is sent on, unless the settings say.
CHECKS = 10
MAX_CHECKS = 50
#: A goal is a condition, not a document.
GOAL_CHARS = 2000
JUDGE_SECONDS = 120.0
VERDICT_TOKENS = 400
REASON_CHARS = 400

#: What ``/goal`` takes to drop the goal.
CLEAR_WORDS = frozenset({"clear", "off", "none", "stop", "done"})

SYSTEM = """\
You check whether an AI coding agent has met a goal its user set. You are given the goal, a \
digest of the conversation (the user's messages, the agent's replies, its tool calls and \
what they returned, some of it shortened) and the agent's latest message.

Judge from what the digest shows was done and verified: the commands that ran and what they \
returned, the files that were changed. What the agent says about its own work is a claim, \
not evidence. When the goal names something that can be checked (tests pass, a command \
succeeds, a file exists) and the digest does not show that check passing after the last \
change, the goal is not met.

Reply with one JSON object and nothing else:
{"met": true or false, "blocked": true or false, "reason": "<one sentence>"}
- met: the goal holds, and the digest shows it.
- blocked: the goal is not met, and the agent cannot go on without the user: it asked them \
a question, or it needs a decision, a permission, a credential or access it does not have.
- reason: when met, what shows it; otherwise what is still missing, concretely enough for \
the agent to act on."""

ASK = """\
<goal>
{goal}
</goal>

<conversation>
{digest}
</conversation>

<latest_message>
{last}
</latest_message>

Is the goal met?"""

START = """\
Work toward this goal until it is met:

{goal}

When you stop, the goal is checked against what the conversation shows you did and verified. \
If it is not met you are sent on with what is missing. Verify your work before you stop \
(run the tests, the command or the check the goal names), and if you cannot go on without \
me, say what you need."""

GO_ON = """\
The goal is not met yet: {reason}

The goal: {goal}

Go on with the work. Verify it before you stop. If you cannot go on without the user, say \
exactly what you need from them and stop."""

NOTE = """\
(A goal is set for this session: {goal}
When your turn ends it is checked against what you did and verified, and you are sent on \
until it is met. Answer the message above first.)"""

_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


class GoalError(Exception):
    """The goal could not be checked; the message says why."""


@dataclass(frozen=True)
class Verdict:
    met: bool
    blocked: bool
    reason: str


@dataclass
class Goal:
    text: str
    #: How many times it has been checked since it was set.
    checks: int = 0
    last: Verdict | None = None

    def status(self) -> str:
        """One line on where the goal stands."""
        if self.last is None:
            return "not checked yet"
        times = f"checked {self.checks} time{'s' if self.checks != 1 else ''}"
        if self.last.met:
            return f"met ({times}): {self.last.reason}"
        waiting = "waiting for you" if self.last.blocked else "not met yet"
        return f"{waiting} ({times}): {self.last.reason}"


def enabled(settings: Settings) -> bool:
    return settings.goal.get("enabled") is not False


def checks_per_turn(settings: Settings) -> int:
    asked = settings.goal.get("checks")
    if isinstance(asked, bool) or not isinstance(asked, int):
        return CHECKS
    return max(1, min(asked, MAX_CHECKS))


def judge_model(settings: Settings, session_model: str) -> str:
    """The model that checks the goal: the one named in the settings, else the session's."""
    named = settings.goal.get("model")
    return named.strip() if isinstance(named, str) and named.strip() else session_model


def clean(text: str) -> str:
    """A goal as it is kept: one paragraph, not longer than a goal should be."""
    text = " ".join(text.split())
    return text if len(text) <= GOAL_CHARS else text[: GOAL_CHARS - 1].rstrip() + "…"


def read_verdict(answer: str) -> Verdict:
    """The verdict in a judge's reply. Raises when there is none to read."""
    found = _OBJECT.search(answer)
    if found is None:
        raise GoalError("the check did not answer with a verdict")
    try:
        data = json.loads(found.group(0))
    except ValueError as exc:
        raise GoalError("the check's verdict could not be read") from exc
    if not isinstance(data, dict) or not isinstance(data.get("met"), bool):
        raise GoalError("the check's verdict does not say whether the goal is met")
    reason = " ".join(str(data.get("reason") or "").split())
    if len(reason) > REASON_CHARS:
        reason = reason[: REASON_CHARS - 1].rstrip() + "…"
    met = data["met"]
    return Verdict(
        met=met,
        blocked=not met and data.get("blocked") is True,
        reason=reason or ("the goal holds" if met else "the check gave no reason"),
    )


class Judge:
    """The model that checks a goal, built on first use."""

    def __init__(self, name: str, settings: Settings) -> None:
        self.name = name
        self._settings = settings
        self._model: Any = None

    async def check(
        self, goal: str, messages: list[Any], last: str
    ) -> tuple[Verdict, dict[str, int]]:
        """Whether ``goal`` is met by what ``messages`` show, and what the call used."""
        from locus.core.messages import Message

        try:
            if self._model is None:
                self._model = models.build_model(self.name, self._settings)
            response = await asyncio.wait_for(
                self._model.complete(
                    [
                        Message.system(SYSTEM),
                        Message.user(
                            ASK.format(
                                goal=goal, digest=digest(messages), last=last.strip() or "(none)"
                            )
                        ),
                    ],
                    max_tokens=VERDICT_TOKENS,
                ),
                JUDGE_SECONDS,
            )
        except TimeoutError as exc:
            raise GoalError(f"{self.name} did not answer in {JUDGE_SECONDS:.0f} s") from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise GoalError(f"{self.name} could not be asked: {exc}") from exc
        verdict = read_verdict(response.message.content or "")
        return verdict, dict(response.usage or {})
