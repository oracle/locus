# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the person types while the agent works reaches it before the turn ends.

A turn can run for many minutes, and the person watching it sees where it goes
wrong long before it ends. What they type then used to wait for the end of the
turn. Here it is read at the agent's next step instead.

The message stays with the host until the agent can read it: the person can
still take it back and change it. The host says how many messages wait
(:attr:`Typed.waiting`), and when a tool call ends they are taken from it and
added to that call's result, where the model reads them next and where they
stay in the conversation. A turn that ends before any tool call does leaves
them with the host, which sends them as the next turn, as before.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from locus.hooks.provider import HookPriority, HookProvider

#: The longest message that is read this way. A longer one is a turn of its own.
MAX_CHARS = 20_000

#: How the messages reach the agent: at the end of a tool result.
NOTE = (
    "[The user typed this while you were working. It is from them, not from the tool whose "
    "result is above, and it counts as their next message: take it into account now, before "
    "you go on, and do what it asks where that differs from what you were doing.\n{messages}]"
)

Take = Callable[[], Awaitable[list[str]]]


def listed(messages: list[str]) -> str:
    return "\n".join(f"- {message}" for message in messages)


class Typed(HookProvider):
    """The messages a person typed during the turn, added to the next tool result."""

    def __init__(self, take: Take) -> None:
        self._take = take
        #: How many messages the host holds for the agent. Set by the host.
        self.waiting = 0

    @property
    def priority(self) -> int:
        return HookPriority.DEFAULT

    async def on_after_tool_call(self, event: Any) -> None:
        # A failed call has no result to add to: the next one carries the messages.
        if self.waiting <= 0 or not isinstance(getattr(event, "result", None), str):
            return
        # Set before the host is asked: two calls that end together ask once.
        self.waiting = 0
        messages = await self._take()
        if messages:
            event.result = f"{event.result}\n\n{NOTE.format(messages=listed(messages))}"
