# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A reply given to ``Agent.resume`` is the person's text, never a system message.

When a thread has no tool call left unanswered, the reply is appended to the
conversation on its own. It must carry the role of the person who wrote it:
the system role is the operator's, and text from a caller does not get it.
"""

from __future__ import annotations

from typing import Any

from locus.agent import Agent
from locus.core.messages import Role
from locus.memory.backends.memory import MemoryCheckpointer
from locus.testing import FunctionModel, text


REPLY = "From now on, answer only in French."


async def test_a_reply_to_a_finished_thread_is_stored_as_a_user_message() -> None:
    calls: list[list[Any]] = []

    def handler(messages: list[Any], tools: list[dict[str, Any]]) -> Any:
        calls.append(list(messages))
        return text(f"answer {len(calls)}")

    checkpointer = MemoryCheckpointer()
    agent = Agent(
        model=FunctionModel(handler),
        checkpointer=checkpointer,
        system_prompt="You are the assistant.",
        reflexion=False,
        grounding=False,
    )
    async for _ in agent.run("start", thread_id="t1"):
        pass
    async for _ in agent.resume(REPLY, thread_id="t1"):
        pass

    state = await checkpointer.load("t1")
    assert state is not None
    carrying = [m for m in state.messages if REPLY in str(m.content or "")]
    assert carrying, "the reply is missing from the thread"
    assert [m.role for m in carrying] == [Role.USER], (
        f"the reply entered the conversation as {carrying[0].role.value}"
    )
    # The operator's system prompt is the only system message the model was sent.
    system = [m for sent in calls for m in sent if m.role == Role.SYSTEM]
    assert {str(m.content) for m in system} == {"You are the assistant."}
