# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The session's host over the wire: what a session reports becomes ``session/update``
notifications, and its questions become requests to the client.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import acp
from acp import schema as s

from locus_code.engine import render
from locus_code.engine.acp_agent.base import TYPED_SECONDS, log
from locus_code.engine.acp_agent.content import _locations, _text, _tool_content, _tool_meta
from locus_code.engine.acp_agent.options import config_options
from locus_code.engine.views import (
    CommandInfo,
    PermissionReply,
    PermissionRequest,
    PlanItem,
    Question,
    Severity,
    ToolView,
    UsageView,
)

if TYPE_CHECKING:
    from locus_code.engine.acp_agent.agent import LocusCodeAgent


def _as_shown(value: Any) -> Any:
    """What a call was given, as it is sent for a person to read.

    Every string in it has the characters a terminal would not draw shown
    as visible marks (:func:`render.marked`), so that no client can show
    less of a command than the shell would be given. The session keeps
    the arguments as they are: this is a copy for the wire.
    """
    if isinstance(value, str):
        return render.marked(value)
    if isinstance(value, dict):
        return {key: _as_shown(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_shown(item) for item in value]
    return value


class AcpHost:
    """A session's host on an ACP connection."""

    can_approve = True
    #: A person stays with the session between turns: work may go on in the
    #: background, and what it reports reaches them.
    interactive = True
    #: They watch a command run: its output is sent as it comes.
    follows = True

    def __init__(
        self,
        conn: Any,
        session_id: str,
        *,
        can_ask: bool,
        owner: LocusCodeAgent,
        can_secret: bool = False,
        can_wake: bool = False,
    ) -> None:
        self._conn = conn
        self._id = session_id
        self._owner = owner
        self.can_ask = can_ask
        #: The client hides what is typed in answer to a secret question.
        self.can_secret = can_ask and can_secret
        #: The client starts a turn when it is sent a wake.
        self.can_wake = can_wake
        #: Held back while a saved conversation is replayed during ``session/load``.
        self.quiet = False
        #: Set while the client is gone and may come back (an engine on a
        #: socket): resolved with whether one did.
        self._away: asyncio.Future[bool] | None = None

    # ------------------------------------------- a client that goes and comes --

    @property
    def away(self) -> bool:
        return self._away is not None

    def leave(self) -> None:
        """The client is gone. What is put to it from now on waits for one to come back."""
        if self._away is None:
            self._away = asyncio.get_running_loop().create_future()

    def attach(self, conn: Any, owner: LocusCodeAgent, **can: bool) -> None:
        """Another client took the session up: what the session says goes to it."""
        self._conn, self._owner = conn, owner
        self.can_ask = can.get("can_ask", self.can_ask)
        self.can_secret = self.can_ask and can.get("can_secret", self.can_secret)
        self.can_wake = can.get("can_wake", self.can_wake)

    def back(self) -> None:
        """The client has seen where the session stands: put to it what waits for an answer."""
        self._settle(True)

    def give_up(self) -> None:
        """Nobody came back: what waits for an answer is taken as dismissed."""
        self._settle(False)

    def _settle(self, returned: bool) -> None:
        away, self._away = self._away, None
        if away is not None and not away.done():
            away.set_result(returned)

    async def _returns(self) -> bool:
        """Whether a client comes back to answer what the one that went was asked."""
        if self._owner._lingering is None:
            return False
        # The request fails a moment before the session is known to be without a client.
        for _ in range(40):
            if self._away is not None:
                break
            await asyncio.sleep(0.05)
        away = self._away
        return away is not None and await asyncio.shield(away)

    async def _asked(self, ask: Callable[[Any], Awaitable[Any]]) -> Any:
        """Put a question to the client; where it went and may come back, to the one that does."""
        while True:
            try:
                return await ask(self._conn)
            except acp.RequestError:
                raise  # the client answered, with an error
            except Exception:
                if not await self._returns():
                    raise

    async def turn_ended(self, result: Any) -> None:
        """Tell a client that took up a running turn how the turn ended."""
        params = {"sessionId": self._id, "stopReason": result.stop_reason}
        if result.error:
            params["error"] = result.error
        try:
            await self._conn.ext_notification("locus/turn_ended", params)
        except Exception:
            log.debug("the end of the turn was not delivered", exc_info=True)

    async def _send(self, update: Any) -> None:
        try:
            await self._conn.session_update(self._id, update)
        except Exception:
            log.debug("session update not delivered", exc_info=True)

    async def agent_text(self, text: str, message_id: str) -> None:
        await self._send(
            s.AgentMessageChunk(
                session_update="agent_message_chunk", content=_text(text), message_id=message_id
            )
        )

    async def agent_thought(self, text: str, message_id: str) -> None:
        await self._send(
            s.AgentThoughtChunk(
                session_update="agent_thought_chunk", content=_text(text), message_id=message_id
            )
        )

    async def user_text(self, text: str, message_id: str) -> None:
        await self._send(
            s.UserMessageChunk(
                session_update="user_message_chunk", content=_text(text), message_id=message_id
            )
        )

    async def tool(self, view: ToolView, *, started: bool) -> None:
        if started:
            await self._send(
                s.ToolCallStart(
                    session_update="tool_call",
                    tool_call_id=view.id,
                    title=render.marked(view.title),
                    kind=view.kind,
                    status=view.status,
                    raw_input=_as_shown(view.raw_input),
                    locations=_locations(view),
                    content=_tool_content(view),
                    field_meta=_tool_meta(view),
                )
            )
            return
        await self._send(
            s.ToolCallProgress(
                session_update="tool_call_update",
                tool_call_id=view.id,
                title=render.marked(view.title),
                status=view.status,
                content=_tool_content(view),
                locations=_locations(view),
                field_meta=_tool_meta(view),
            )
        )

    async def plan(self, items: list[PlanItem]) -> None:
        await self._send(
            s.AgentPlanUpdate(
                session_update="plan",
                entries=[
                    s.PlanEntry(content=i.content, status=i.status, priority=i.priority)
                    for i in items
                ],
            )
        )

    async def usage(self, usage: UsageView) -> None:
        cost = (
            s.Cost(amount=round(usage.cost_usd, 6), currency="USD")
            if usage.cost_usd is not None
            else None
        )
        await self._send(
            s.UsageUpdate(
                session_update="usage_update",
                used=usage.used,
                size=usage.size or 0,
                cost=cost,
                field_meta={"locus": {"tokens": usage.tokens.as_dict()}},
            )
        )

    async def mode(self, mode: str) -> None:
        await self._send(
            s.CurrentModeUpdate(session_update="current_mode_update", current_mode_id=mode)
        )

    async def model(self, model: str) -> None:
        session = self._owner.sessions.get(self._id)
        if session is None:
            return
        await self._send(
            s.ConfigOptionUpdate(
                session_update="config_option_update", config_options=config_options(session)
            )
        )

    async def commands(self, commands: list[CommandInfo]) -> None:
        await self._send(
            s.AvailableCommandsUpdate(
                session_update="available_commands_update",
                available_commands=[
                    s.AvailableCommand(
                        name=c.name,
                        description=c.description,
                        input=(
                            s.AvailableCommandInput(s.UnstructuredCommandInput(hint=c.hint))
                            if c.hint
                            else None
                        ),
                    )
                    for c in commands
                ],
            )
        )

    async def info(self, title: str, updated_at: str) -> None:
        await self._send(
            s.SessionInfoUpdate(
                session_update="session_info_update", title=title or None, updated_at=updated_at
            )
        )

    async def notice(self, severity: Severity, title: str, description: str = "") -> None:
        await self._send(
            s.SessionUpdateNotice(
                session_update="notice",
                severity=severity,
                title=title,
                description=description or None,
            )
        )

    async def permission(self, request: PermissionRequest) -> PermissionReply:
        view = request.view
        # The text of a request is what is about to run, not what a command
        # printed: it is sent marked, like the arguments.
        asked = replace(view, text=render.marked(view.text)) if view.text else view
        call = s.ToolCallUpdate(
            tool_call_id=view.id,
            title=render.marked(view.title),
            kind=view.kind,
            status="pending",
            raw_input=_as_shown(view.raw_input),
            locations=_locations(view),
            content=_tool_content(asked),
            field_meta=_tool_meta(view, reason=request.reason or None, rule=request.rule),
        )
        options = [
            s.PermissionOption(option_id=o.id, name=o.name, kind=o.kind) for o in request.options
        ]
        try:
            response = await self._asked(
                lambda conn: conn.request_permission(self._id, call, options)
            )
        except Exception:
            log.debug("permission request failed", exc_info=True)
            return PermissionReply(option=None)
        outcome = response.outcome
        feedback = None
        meta = getattr(response, "field_meta", None) or {}
        locus = meta.get("locus") if isinstance(meta, dict) else None
        if isinstance(locus, dict) and isinstance(locus.get("feedback"), str):
            feedback = locus["feedback"]
        option = getattr(outcome, "option_id", None)
        if getattr(outcome, "outcome", None) != "selected":
            option = None
        return PermissionReply(option=option, feedback=feedback)

    async def ask(self, tool_call_id: str, questions: list[Question]) -> list[str] | None:
        asked = {
            "sessionId": self._id,
            "toolCallId": tool_call_id,
            "questions": [q.as_dict() for q in questions],
        }
        try:
            result = await self._asked(lambda conn: conn.ext_method("locus/ask_user", asked))
        except Exception:
            log.debug("ask_user request failed", exc_info=True)
            return None
        if not isinstance(result, dict) or result.get("cancelled"):
            return None
        answers = result.get("answers")
        if isinstance(answers, list):
            given = [str(answer) for answer in answers]
        elif isinstance(answers, dict):
            # The earlier form, keyed by the question's text: two questions
            # with the same text could not both be answered in it.
            given = [str(answers.get(q.question, "")) for q in questions]
        else:
            return None
        return (given + [""] * len(questions))[: len(questions)]

    async def wake(self, wake_id: str, title: str, *, withdrawn: bool = False) -> None:
        params: dict[str, Any] = {"sessionId": self._id, "wakeId": wake_id, "title": title}
        if withdrawn:
            params["withdrawn"] = True
        try:
            await self._conn.ext_notification("locus/wake", params)
        except Exception:
            log.debug("wake not delivered", exc_info=True)

    async def moved(self, cwd: str) -> None:
        try:
            await self._conn.ext_notification("locus/moved", {"sessionId": self._id, "cwd": cwd})
        except Exception:
            log.debug("move not delivered", exc_info=True)

    async def suggest(self, text: str) -> None:
        try:
            await self._conn.ext_notification(
                "locus/suggestion", {"sessionId": self._id, "text": text}
            )
        except Exception:
            log.debug("suggestion not delivered", exc_info=True)

    async def typed(self) -> list[str]:
        try:
            # The agent waits for this at the end of a tool call: a client that
            # does not answer must not hold the turn.
            result = await asyncio.wait_for(
                self._conn.ext_method("locus/typed", {"sessionId": self._id}), TYPED_SECONDS
            )
        except Exception:
            log.debug("typed messages not fetched", exc_info=True)
            return []
        messages = result.get("messages") if isinstance(result, dict) else None
        return [m for m in messages if isinstance(m, str)] if isinstance(messages, list) else []
