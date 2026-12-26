# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Turns that outlive the connection that started them.

On standard input and output the engine ends with its client. On a socket a
client can go and come back: a window is reloaded, a laptop sleeps for a
moment. A turn that was at work when its client went is not cut off for
that. Its session is *parked*:

- The turn goes on. What it shows is kept with the session, as always.
- A question it puts to the person (a call that needs approval, ``ask_user``)
  waits for a client. Nothing is approved while nobody is there.
- A client that connects and loads the session takes it up as it is: the
  conversation so far, what the turn has under way, the question that waits,
  and, when the turn ends, a ``_locus/turn_ended`` notification in place of
  the answer the first client would have had.
- After :data:`LINGER_SECONDS` without a client the turn is stopped and the
  session is closed, saved like any other. A turn that ends by itself while
  parked closes its session the same way.

A session that was not at work is closed when its client goes, and loaded
from what was saved when one comes back.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from locus_code.engine.acp_agent.base import log

if TYPE_CHECKING:
    from locus_code.engine.acp_agent.agent import LocusCodeAgent
    from locus_code.engine.acp_agent.host import AcpHost
    from locus_code.engine.session import Session

#: How long a turn goes on without a client before it is stopped, in seconds, and
#: the variable that says otherwise (``0``: a turn ends with its connection).
LINGER_SECONDS = 120.0
LINGER_ENV = "LOCUS_CODE_SERVE_LINGER"


def linger_seconds() -> float:
    """How long a turn outlives its connection, as the environment says or the usual time."""
    said = os.environ.get(LINGER_ENV, "").strip()
    try:
        return max(0.0, float(said)) if said else LINGER_SECONDS
    except ValueError:
        return LINGER_SECONDS


def at_work(session: Session) -> bool:
    """Whether a turn of ``session`` is running, or about to."""
    return bool(session._busy or session._turn is not None)


async def catch_up(session: Session) -> None:
    """Show a client that took up a running turn what the turn has under way.

    The conversation as it was saved is replayed first. What is not saved yet
    is the calls that are still running and the message being written.
    """
    turn = session._turn
    if turn is None:
        return
    for view in turn.views.values():
        if view.status in ("pending", "in_progress"):
            await session.host.tool(view, started=True)
    if turn.thought:
        await session.host.agent_thought(turn.thought, turn.message_id + "-thought")
    if turn.streamed:
        await session.host.agent_text(turn.streamed, turn.message_id)


@dataclass
class Parked:
    """A session at work whose client is gone, and when that stops being waited for."""

    session: Session
    host: AcpHost
    timer: asyncio.TimerHandle


class Lingering:
    """The sessions of one engine that are at work without a client."""

    def __init__(
        self, seconds: float | None = None, clients: set[LocusCodeAgent] | None = None
    ) -> None:
        self.seconds = linger_seconds() if seconds is None else seconds
        #: Every client connected to the engine, as the server keeps them.
        self.clients: set[LocusCodeAgent] = set() if clients is None else clients
        self._parked: dict[str, Parked] = {}
        #: The sessions a client took up while their turn ran, with the host
        #: that is told when the turn ends.
        self._rejoined: dict[str, AcpHost] = {}
        self._closing: set[asyncio.Task[None]] = set()

    def __len__(self) -> int:
        return len(self._parked)

    def sessions(self) -> list[Session]:
        return [parked.session for parked in self._parked.values()]

    def open_in_another(self, session_id: str, client: LocusCodeAgent) -> bool:
        """Whether another connected client has ``session_id`` open.

        Two clients on one session would both write its history, and a
        question would be put to one while the other watched: the second is
        refused. ``/fork`` gives a second line of work.
        """
        return any(session_id in other.sessions for other in self.clients if other is not client)

    # ------------------------------------------------------------- a turn --

    def started(self, session: Session, turn: asyncio.Future[Any]) -> None:
        """A turn of ``session`` runs as ``turn``: look after it when it ends."""
        turn.add_done_callback(lambda done: self._turn_over(session, done))

    def _turn_over(self, session: Session, turn: asyncio.Future[Any]) -> None:
        if turn.cancelled():
            return
        failed = turn.exception()  # read here, where nobody else may be left to read it
        parked = self._parked.pop(session.id, None)
        if parked is not None:
            # It ended with nobody there: saved and closed, to be loaded again.
            parked.timer.cancel()
            self._later(self._close(parked, stop=False))
            return
        host = self._rejoined.pop(session.id, None)
        if host is not None and failed is None:
            self._later(host.turn_ended(turn.result()))

    # ---------------------------------------------------- going and coming --

    async def park(self, agent: LocusCodeAgent) -> None:
        """The client of ``agent`` is gone: keep its sessions that are at work, close the rest."""
        loop = asyncio.get_running_loop()
        sessions, hosts = dict(agent.sessions), dict(agent._hosts)
        agent.sessions.clear()
        agent._hosts.clear()
        for session_id, session in sessions.items():
            host = hosts.get(session_id)
            self._rejoined.pop(session_id, None)
            if host is None or self.seconds <= 0 or not at_work(session):
                with contextlib.suppress(Exception):
                    await session.close()
                continue
            host.leave()
            timer = loop.call_later(self.seconds, self._expire, session_id)
            self._parked[session_id] = Parked(session, host, timer)
            log.debug("session %s goes on without a client", session_id)

    def take(self, session_id: str) -> Parked | None:
        """The parked session a client asks for, no longer parked; ``None`` when it is not."""
        parked = self._parked.pop(session_id, None)
        if parked is None:
            return None
        parked.timer.cancel()
        if at_work(parked.session):
            self._rejoined[session_id] = parked.host
        return parked

    def _expire(self, session_id: str) -> None:
        parked = self._parked.pop(session_id, None)
        if parked is not None:
            log.debug("session %s was not taken up again: its turn is stopped", session_id)
            self._later(self._close(parked, stop=True))

    async def _close(self, parked: Parked, *, stop: bool) -> None:
        parked.host.give_up()
        with contextlib.suppress(Exception):
            if stop:
                parked.session.cancel()
            await parked.session.close()

    def _later(self, work: Any) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def close(self) -> None:
        """The engine ends: nothing goes on."""
        parked, self._parked = list(self._parked.values()), {}
        for held in parked:
            held.timer.cancel()
            await self._close(held, stop=True)
        if self._closing:
            await asyncio.gather(*self._closing, return_exceptions=True)
