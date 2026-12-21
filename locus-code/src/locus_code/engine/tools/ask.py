# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``ask_user``: the agent puts questions to the person."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.tools import tool
from locus.tools.context import ToolContext
from pydantic import BaseModel, Field

from locus_code.engine.tools.base import Services, _call_id
from locus_code.engine.views import (
    Question,
)

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


class AnswerOption(BaseModel):
    """One suggested answer."""

    label: str = Field(description="The answer, in a few words.")
    description: str = Field(default="", description="What choosing it means.")


class AskedQuestion(BaseModel):
    """One question for the user."""

    question: str = Field(description="The full question, ending with a question mark.")
    header: str = Field(default="", description="A label of one or two words.")
    options: list[AnswerOption] = Field(
        default_factory=list, description="Two to four suggested answers."
    )
    multi_select: bool = Field(default=False, description="Whether several answers may be chosen.")


def make_ask_user(services: Services) -> Tool:
    """The ``ask_user`` tool: a question to the person, with suggested answers."""

    async def ask_user(
        questions: list[AskedQuestion], wait: bool = True, ctx: ToolContext | None = None
    ) -> str:
        """Ask the user one to four questions.

        Use it when the next step depends on a decision that is the user's to
        make and that you cannot settle from the request or the code: which of
        two designs, which library, whether to keep a behaviour. Do not use it
        for things you can look up, or to ask whether to continue.

        The user picks from the answers you suggest or types their own, and
        the turn continues with the answer. Prefer it to writing the question
        in your reply, which ends the turn.

        With `wait` false the question is put to the user and you go on at
        once: use it when only a later part of the work depends on the answer
        and there is work to do meanwhile. The answer is added to the result
        of a tool call you make later, or reaches you as a message when your
        turn has ended.

        Args:
            questions: One to four questions, each with its text, a short header and the answers.
            wait: Wait for the answers (the default), or go on working while the user answers.
        """
        parsed: list[Question] = []
        for item in questions[:4]:
            q = item if isinstance(item, AskedQuestion) else AskedQuestion.model_validate(item)
            parsed.append(
                Question(
                    question=q.question,
                    header=q.header,
                    multi_select=q.multi_select,
                    options=[{"label": o.label, "description": o.description} for o in q.options],
                )
            )
        if not parsed:
            return "Error: no question was given."
        if wait is False:
            return services.ask_later(_call_id(ctx, "ask_user"), parsed)
        answers = await services.host.ask(_call_id(ctx, "ask_user"), parsed)
        if answers is None:
            services.stop_turn()
            return (
                "The user dismissed the question without answering. Stop here and wait for "
                "them to say what they want."
            )
        return "The user answered:\n" + answer_lines(parsed, answers)

    return tool(name="ask_user", read_only=True)(ask_user)


def answer_lines(questions: list[Question], answers: list[str]) -> str:
    """Each question with the answer it got."""
    return "\n".join(
        f"- {asked.question}\n  Answer: {answer or '(no answer)'}"
        for asked, answer in zip(questions, answers, strict=False)
    )
