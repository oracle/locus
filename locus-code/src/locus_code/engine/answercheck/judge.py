# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The first reading of an answer: the SDK's grounding judge, asked in plain text."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from locus.reasoning.gsar import Claim, EvidenceType
from locus.reasoning.gsar_judge import JudgeOutput, safe_default_judge_output

from locus_code.engine.answercheck.evidence import one_line
from locus_code.engine.answercheck.words import ASK, SYSTEM

log = logging.getLogger("locus_code.answercheck")

#: How a model is asked: a system message and a user message, for its reply.
Ask = Callable[[str, str], Awaitable[str]]

#: One line of a verdict: a label, a colon, the report, and after a bar what the results have.
_LINE = re.compile(r"^[\s>*•\-\d.)]*\**(SHOWN|OTHERWISE|NO[ _-]?CALL)\**\s*:\**\s*(.*)$", re.I)
_NONE = re.compile(r"^\W*NONE\W*$", re.I)


def read(said: str) -> JudgeOutput:
    """The verdict in a judge's reply, as the SDK's :class:`JudgeOutput`.

    The reply is one labelled line for each report. Lines are asked for and not
    JSON because a small model now and then writes JSON that does not parse,
    and a line that is wrong costs that line only. Raises :class:`ValueError`
    when the reply holds no verdict: not one labelled line, and no ``NONE``.
    """
    sorted_: dict[str, list[Claim]] = {"SHOWN": [], "OTHERWISE": [], "NOCALL": []}
    answered = False
    for raw in str(said or "").splitlines():
        if _NONE.match(raw):
            answered = True
            continue
        found = _LINE.match(raw.strip())
        if found is None:
            continue
        answered = True
        label = re.sub(r"[ _-]", "", found.group(1).upper())
        report, _, note = found.group(2).partition(" | ")
        text = one_line(report.strip().strip('"“”'))
        if not text:
            continue
        shown = one_line(note)
        sorted_[label].append(
            Claim(
                text=text,
                type=EvidenceType.INFERENCE if label == "NOCALL" else EvidenceType.TOOL_MATCH,
                evidence_refs=[shown] if shown else [],
            )
        )
    if not answered:
        raise ValueError("the reply holds no verdict")
    grounded, contradicted, unshown = sorted_["SHOWN"], sorted_["OTHERWISE"], sorted_["NOCALL"]
    total = len(grounded) + len(contradicted) + len(unshown)
    return JudgeOutput(
        grounding_score=len(grounded) / total if total else 1.0,
        is_grounded=not (contradicted or unshown),
        grounded_claims=grounded,
        contradicted_claims=contradicted,
        ungrounded_claims=unshown,
    )


class Judge:
    """The SDK's grounding judge for the answer of a coding turn.

    A :class:`locus.reasoning.gsar_judge.BaseGSARJudge`: the answer is the
    synthesis, the turn's calls are the evidence. It is asked in plain text, so
    that any model the session can reach will do. As the protocol asks, a
    failure comes back as the safe default (an abstention), and
    :attr:`problem` then says what went wrong.
    """

    def __init__(self, ask: Ask) -> None:
        self._ask = ask
        self.problem = ""

    async def judge(
        self, *, report_synthesis: str, evidence_corpus: str, **kwargs: Any
    ) -> JudgeOutput:
        self.problem = ""
        try:
            said = await self._ask(
                SYSTEM, ASK.format(answer=report_synthesis, results=evidence_corpus)
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.problem = f"the model could not be asked ({type(exc).__name__})"
            log.debug("the answer check's model could not be asked", exc_info=True)
            return safe_default_judge_output(self.problem)
        try:
            return read(said)
        except ValueError as exc:
            self.problem = "its reply could not be read"
            log.debug("the answer check's reply could not be read: %s", exc)
            return safe_default_judge_output(self.problem)
