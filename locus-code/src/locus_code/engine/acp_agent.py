# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine as an Agent Client Protocol agent.

This is the adapter between the wire and :class:`~locus_code.engine.session.Session`:
it turns protocol requests into session calls and what a session reports into
``session/update`` notifications. The contract it implements is
``docs/protocol.md``. Nothing here decides anything about the agent's work.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import signal
from importlib import metadata
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlparse

import acp
from acp import schema as s

from locus_code import __version__
from locus_code.engine import effort as effort_mod
from locus_code.engine import models
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings
from locus_code.engine.store import (
    SessionStore,
    find_session,
    list_sessions,
    valid_session_id,
)
from locus_code.engine.views import (
    BYPASS_MODE,
    MODES,
    CommandInfo,
    PermissionReply,
    PermissionRequest,
    PlanItem,
    Question,
    Severity,
    ToolView,
    UsageView,
)

#: Sessions in one answer to ``session/list``; the rest follow by cursor.
LIST_PAGE = 200
#: How long the client gets to hand over what the person typed while the agent worked.
TYPED_SECONDS = 10.0
#: The longest line read from standard input, as the protocol library sets it.
STDIO_LIMIT_BYTES = 50 * 1024 * 1024

log = logging.getLogger("locus_code.acp")

PROTOCOL_VERSION = 1


def _sdk_version() -> str:
    try:
        return metadata.version("locus-sdk")
    except metadata.PackageNotFoundError:
        return "unknown"


def _text(text: str) -> s.TextContentBlock:
    return s.TextContentBlock(type="text", text=text)


def _tool_meta(view: ToolView, **extra: Any) -> dict[str, Any]:
    locus: dict[str, Any] = {"tool": view.tool}
    if view.summary is not None:
        locus["summary"] = view.summary
    if view.parent_id is not None:
        locus["parentToolCallId"] = view.parent_id
    if view.agent is not None:
        locus["agent"] = view.agent
    if view.duration_ms is not None:
        locus["durationMs"] = round(view.duration_ms)
    if view.is_error:
        locus["isError"] = True
    if view.live:
        locus["live"] = True
    locus.update({k: v for k, v in extra.items() if v is not None})
    return {"locus": locus}


def _tool_content(view: ToolView) -> list[Any]:
    content: list[Any] = [
        s.FileEditToolCallContent(type="diff", path=d.path, old_text=d.old, new_text=d.new)
        for d in view.diffs
    ]
    if view.text:
        content.append(s.ContentToolCallContent(type="content", content=_text(view.text)))
    return content


def _locations(view: ToolView) -> list[s.ToolCallLocation]:
    return [s.ToolCallLocation(path=path) for path in view.locations]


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
                    title=view.title,
                    kind=view.kind,
                    status=view.status,
                    raw_input=view.raw_input,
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
                title=view.title,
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
        call = s.ToolCallUpdate(
            tool_call_id=view.id,
            title=view.title,
            kind=view.kind,
            status="pending",
            raw_input=view.raw_input,
            locations=_locations(view),
            content=_tool_content(view),
            field_meta=_tool_meta(view, reason=request.reason or None, rule=request.rule),
        )
        options = [
            s.PermissionOption(option_id=o.id, name=o.name, kind=o.kind) for o in request.options
        ]
        try:
            response = await self._conn.request_permission(self._id, call, options)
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
        try:
            result = await self._conn.ext_method(
                "locus/ask_user",
                {
                    "sessionId": self._id,
                    "toolCallId": tool_call_id,
                    "questions": [q.as_dict() for q in questions],
                },
            )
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


def mode_state(session: Session) -> s.SessionModeState:
    # The bypass mode is in the list only where the person turned it on.
    offered = (*MODES, BYPASS_MODE) if session.bypass_offered else MODES
    # A mode the administrator turned off is not in the list.
    offered = tuple(m for m in offered if m[0] not in session.settings.disabled_modes)
    return s.SessionModeState(
        current_mode_id=session.mode,
        available_modes=[s.SessionMode(id=m[0], name=m[1], description=m[2]) for m in offered],
    )


def config_options(session: Session) -> list[Any]:
    offered = models.choices(session.model, session.settings)
    options: list[Any] = [
        s.SessionConfigOptionSelect(
            type="select",
            id="model",
            name="Model",
            description="The model this session runs on",
            category="model",
            current_value=session.model,
            options=[
                s.SessionConfigSelectOption(
                    value=name, name=name, description=models.describe(name) or None
                )
                for name in offered
            ],
        )
    ]
    levels = session.effort_levels()
    if levels:
        # Only for a model that has the setting: the option is gone on one
        # that has not, and back after the next change of model.
        options.append(
            s.SessionConfigOptionSelect(
                type="select",
                id="effort",
                name="Effort",
                description="How hard the model thinks",
                category="thought_level",
                current_value=session.effort_shown() or effort_mod.DEFAULT,
                options=[
                    s.SessionConfigSelectOption(
                        value=level, name=level, description=effort_mod.ABOUT[level]
                    )
                    for level in (*levels, effort_mod.DEFAULT)
                ],
            )
        )
    return options


def _block(block: Any) -> dict[str, Any] | None:
    """An ACP content block as the session's neutral prompt block."""
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": "text", "text": block.text}
    if kind == "resource_link":
        uri = str(block.uri)
        if uri.startswith("file://"):
            return {"type": "file", "path": unquote(urlparse(uri).path), "name": block.name}
        return {"type": "text", "text": uri}
    if kind == "resource":
        resource = block.resource
        text = getattr(resource, "text", None)
        if text is None:
            blob = getattr(resource, "blob", None)
            kind = str(getattr(resource, "mime_type", "") or "")
            if blob and kind.startswith("image/"):
                return {"type": "image", "data": blob}
            return None
        uri = str(getattr(resource, "uri", "") or "")
        name = unquote(urlparse(uri).path) if uri.startswith("file://") else uri
        return {"type": "embedded", "name": name or "attachment", "text": text}
    if kind == "image":
        # The type the sender names is not passed on: the bytes say what they are.
        return {"type": "image", "data": block.data}
    return None


class LocusCodeAgent:
    """The ACP agent: one per connection, any number of sessions."""

    def __init__(
        self, *, model: str | None = None, mode: str | None = None, effort: str | None = None
    ) -> None:
        self._default_model = model
        self._default_mode = mode
        #: How hard the model thinks in the sessions of this run, where the
        #: command line said so.
        self._effort = effort
        self._conn: Any = None
        self._can_ask = False
        self._can_secret = False
        self._can_wake = False
        self.sessions: dict[str, Session] = {}
        self._hosts: dict[str, AcpHost] = {}

    def on_connect(self, conn: Any) -> None:
        self._conn = conn

    # --------------------------------------------------------- handshake --

    async def initialize(
        self,
        protocol_version: int,
        client_capabilities: Any = None,
        client_info: Any = None,
        **kwargs: Any,
    ) -> s.InitializeResponse:
        meta = getattr(client_capabilities, "field_meta", None) or {}
        locus = meta.get("locus") if isinstance(meta, dict) else None
        self._can_ask = bool(isinstance(locus, dict) and locus.get("askUser"))
        self._can_secret = bool(isinstance(locus, dict) and locus.get("secretInput"))
        self._can_wake = bool(isinstance(locus, dict) and locus.get("wake"))
        return s.InitializeResponse(
            protocol_version=PROTOCOL_VERSION,
            agent_info=s.Implementation(name="locus-code", title="Locus Code", version=__version__),
            agent_capabilities=s.AgentCapabilities(
                load_session=True,
                prompt_capabilities=s.PromptCapabilities(image=True, embedded_context=True),
                session_capabilities=s.SessionCapabilities(
                    list=s.SessionListCapabilities(),
                    resume=s.SessionResumeCapabilities(),
                    close=s.SessionCloseCapabilities(),
                ),
                field_meta={"locus": {"engine": __version__, "sdk": _sdk_version()}},
            ),
            auth_methods=[],
        )

    async def authenticate(self, method_id: str, **kwargs: Any) -> None:
        return None

    # ---------------------------------------------------------- sessions --

    def _requested(self, kwargs: dict[str, Any]) -> tuple[str | None, str | None]:
        locus = kwargs.get("locus")
        model = self._default_model
        mode = self._default_mode
        if isinstance(locus, dict):
            asked_model, asked_mode = locus.get("model"), locus.get("mode")
            model = asked_model if isinstance(asked_model, str) and asked_model else model
            mode = asked_mode if isinstance(asked_mode, str) and asked_mode else mode
        return model, mode

    def _attach(self, session_id: str) -> AcpHost:
        host = AcpHost(
            self._conn,
            session_id,
            can_ask=self._can_ask,
            owner=self,
            can_secret=self._can_secret,
            can_wake=self._can_wake,
        )
        self._hosts[session_id] = host
        return host

    def _session(self, session_id: str) -> Session:
        session = self.sessions.get(session_id)
        if session is None:
            raise acp.RequestError.invalid_params({"message": f"unknown session {session_id}"})
        return session

    def _later(self, session: Session) -> None:
        """Send the first-screen updates once the response to this request is out."""

        async def announce() -> None:
            await asyncio.sleep(0)
            await session.announce()

        task = asyncio.get_running_loop().create_task(announce())
        task.add_done_callback(lambda t: t.exception())

    async def new_session(self, cwd: str, **kwargs: Any) -> s.NewSessionResponse:
        model, mode = self._requested(kwargs)
        # The session id is not known until the session exists, so the host is
        # made first with a placeholder and told its id afterwards.
        host = AcpHost(
            self._conn,
            "",
            can_ask=self._can_ask,
            owner=self,
            can_secret=self._can_secret,
            can_wake=self._can_wake,
        )
        folder = Path(cwd)
        if not folder.is_dir():
            raise acp.RequestError.invalid_params({"message": f"cwd is not a directory: {cwd}"})
        try:
            session = await Session.create(
                cwd=folder, host=host, model=model, mode=mode, effort=self._effort
            )
        except models.ModelError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
        except OSError as exc:
            raise acp.RequestError.invalid_params({"message": _os_error(exc)}) from exc
        host._id = session.id
        self._hosts[session.id] = host
        self.sessions[session.id] = session
        self._later(session)
        return s.NewSessionResponse(
            session_id=session.id,
            modes=mode_state(session),
            config_options=config_options(session),
            field_meta={"locus": session.status()},
        )

    async def _reopen(self, session_id: str, cwd: str, kwargs: dict[str, Any]) -> Session:
        existing = self.sessions.get(session_id)
        if existing is not None:
            return existing
        if not valid_session_id(session_id):
            raise acp.RequestError.resource_not_found("session")
        store = SessionStore(Path(cwd).resolve(), session_id)
        if not store.exists():
            found = find_session(session_id)
            if found is None:
                raise acp.RequestError.resource_not_found(f"session:{session_id}")
            store = found
        host = self._attach(store.session_id)
        # A saved session keeps its own model and mode unless this request
        # names others; the engine's defaults are for new sessions.
        asked = kwargs.get("locus")
        overrides: dict[str, Any] = asked if isinstance(asked, dict) else {}
        try:
            session = await Session.open(
                store=store,
                host=host,
                model=overrides.get("model"),
                mode=overrides.get("mode"),
                effort=self._effort,
            )
        except models.ModelError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
        except LookupError as exc:
            raise acp.RequestError.resource_not_found(f"session:{session_id}") from exc
        except OSError as exc:
            raise acp.RequestError.invalid_params({"message": _os_error(exc)}) from exc
        self.sessions[session.id] = session
        return session

    async def load_session(self, cwd: str, session_id: str, **kwargs: Any) -> s.LoadSessionResponse:
        session = await self._reopen(session_id, cwd, kwargs)
        await session.replay()
        self._later(session)
        return s.LoadSessionResponse(
            modes=mode_state(session),
            config_options=config_options(session),
            field_meta={"locus": session.status()},
        )

    async def resume_session(
        self, session_id: str, cwd: str, **kwargs: Any
    ) -> s.ResumeSessionResponse:
        session = await self._reopen(session_id, cwd, kwargs)
        self._later(session)
        return s.ResumeSessionResponse(
            modes=mode_state(session),
            config_options=config_options(session),
            field_meta={"locus": session.status()},
        )

    async def list_sessions(
        self, cwd: str | None = None, cursor: str | None = None, **kwargs: Any
    ) -> s.ListSessionsResponse:
        saved = list_sessions(Path(cwd) if cwd else None)
        try:
            start = max(0, int(cursor)) if cursor else 0
        except ValueError:
            start = 0
        page = saved[start : start + LIST_PAGE]
        more = start + LIST_PAGE < len(saved)
        return s.ListSessionsResponse(
            sessions=[
                s.SessionInfo(
                    session_id=m.session_id,
                    cwd=m.cwd,
                    title=m.title or None,
                    updated_at=m.updated_at,
                    field_meta={"locus": {"model": m.model, "turns": m.turns}},
                )
                for m in page
            ],
            next_cursor=str(start + LIST_PAGE) if more else None,
        )

    async def close_session(self, session_id: str, **kwargs: Any) -> s.CloseSessionResponse:
        session = self.sessions.pop(session_id, None)
        self._hosts.pop(session_id, None)
        said: list[str] = []
        if session is not None:
            said = await session.close()
        # What the client prints once its interface is gone: a worktree that is kept.
        return s.CloseSessionResponse(field_meta={"locus": {"farewell": said}} if said else None)

    async def set_session_mode(
        self, session_id: str, mode_id: str, **kwargs: Any
    ) -> s.SetSessionModeResponse:
        session = self._session(session_id)
        try:
            await session.set_mode(mode_id)
        except ValueError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
        return s.SetSessionModeResponse()

    async def set_config_option(
        self, config_id: str, session_id: str, value: str | bool, **kwargs: Any
    ) -> s.SetSessionConfigOptionResponse:
        session = self._session(session_id)
        if config_id == "effort":
            try:
                await session.choose_effort(str(value))
            except (ValueError, models.ModelError) as exc:
                raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
            return s.SetSessionConfigOptionResponse(config_options=config_options(session))
        if config_id != "model":
            raise acp.RequestError.invalid_params({"message": f"unknown option {config_id}"})
        try:
            await session.set_model(str(value))
        except models.ModelError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
        return s.SetSessionConfigOptionResponse(config_options=config_options(session))

    # -------------------------------------------------------------- turn --

    async def prompt(self, session_id: str, prompt: list[Any], **kwargs: Any) -> s.PromptResponse:
        session = self._session(session_id)
        blocks = [b for b in (_block(block) for block in prompt) if b is not None]
        # A prompt that names a wake is the client starting the turn the engine
        # asked for: what it runs is the engine's, not what the request carries.
        asked = kwargs.get("locus")
        wake_id = asked.get("wake") if isinstance(asked, dict) else None
        try:
            if isinstance(wake_id, str) and wake_id:
                result = await session.wake(wake_id)
            else:
                result = await session.prompt(blocks)
        except RuntimeError as exc:
            raise acp.RequestError.invalid_request({"message": str(exc)}) from exc
        meta = {"locus": {"error": result.error}} if result.error else None
        return s.PromptResponse(
            stop_reason=result.stop_reason,
            usage=s.Usage(
                input_tokens=result.tokens.input,
                output_tokens=result.tokens.output,
                total_tokens=result.tokens.total,
                cached_read_tokens=result.tokens.cached or None,
            ),
            field_meta=meta,
        )

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        session = self.sessions.get(session_id)
        if session is not None:
            session.cancel()

    # -------------------------------------------------------- extensions --

    async def ext_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if not method.startswith("locus/"):
            raise acp.RequestError.method_not_found(f"_{method}")
        name = method.split("/", 1)[1]
        session = self._session(str(params.get("sessionId", "")))
        if name == "status":
            return session.status()
        if name == "files":
            query = str(params.get("query", ""))
            asked = params.get("limit", 20)
            limit = asked if isinstance(asked, int) and not isinstance(asked, bool) else 20
            return {"files": await asyncio.to_thread(session.files, query, limit)}
        if name == "shell":
            command = str(params.get("command", "")).strip()
            if not command:
                raise acp.RequestError.invalid_params({"message": "command is empty"})
            return await session.shell(command)
        if name == "compact":
            try:
                return await session.compact(str(params.get("instructions") or ""))
            except Exception as exc:
                raise acp.RequestError.internal_error({"message": str(exc)}) from exc
        if name == "audit":
            return session.audit()
        raise acp.RequestError.method_not_found(f"_{method}")

    async def ext_notification(self, method: str, params: dict[str, Any]) -> None:
        if method == "locus/waiting":
            # The person typed while the agent works: how many messages wait.
            session = self.sessions.get(str(params.get("sessionId", "")))
            count = params.get("count")
            if session is not None and isinstance(count, int) and not isinstance(count, bool):
                session.typed_waiting(count)
        return None

    async def shutdown(self) -> None:
        for session in list(self.sessions.values()):
            await session.close()
        self.sessions.clear()


def _os_error(exc: OSError) -> str:
    """An operating-system error as one line a person can act on."""
    where = f" ({exc.filename})" if exc.filename else ""
    return f"{exc.strerror or exc}{where}"


def checked_line(line: bytes) -> bytes:
    """``line`` as the protocol library can safely read it.

    Two kinds of line stop the library's reader, and with it the engine: one
    Python's JSON reader gives up on in a way that is not a syntax error (a
    number thousands of digits long, nesting thousands deep), and a response
    whose ``error`` is not an object. The first becomes a line that is plainly
    malformed, which is answered with a parse error; the second gets the
    object it should have had.
    """
    if not line.strip():
        return line
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        return line  # the library answers these itself
    except (ValueError, RecursionError):
        return b"{\n"
    if (
        isinstance(message, dict)
        and "method" not in message
        and "error" in message
        and not isinstance(message["error"], dict)
    ):
        message["error"] = {"code": -32603, "message": str(message["error"])[:500]}
        return json.dumps(message).encode("utf-8") + b"\n"
    return line


def _check_lines(reader: asyncio.StreamReader) -> asyncio.StreamReader:
    """Pass each complete line ``reader`` hands out through :func:`checked_line`.

    The protocol library accepts only a real stream reader, so the reader
    itself is kept and its line read is the one thing replaced.
    """
    plain = reader.readuntil

    async def readuntil(separator: bytes = b"\n") -> bytes:
        return checked_line(await plain(separator))

    reader.readuntil = readuntil  # type: ignore[method-assign,assignment]
    return reader


async def serve(
    *, model: str | None = None, mode: str | None = None, effort: str | None = None
) -> int:
    """Run the engine on this process's standard input and output.

    Returns the exit code: 0 when the client closed the connection, 128 plus
    the signal number when a signal ended it.
    """
    from acp.stdio import stdio_streams

    models.ensure_demo_provider()
    agent = LocusCodeAgent(model=model, mode=mode, effort=effort)
    loop = asyncio.get_running_loop()
    serving = asyncio.current_task()
    ended_by: list[int] = []

    def on_signal(signum: int) -> None:
        # The commands first, and now: the loop may never get to shutdown().
        ended_by.append(signum)
        for session in list(agent.sessions.values()):
            with contextlib.suppress(Exception):
                session.backend.interrupt()
                session.backend._stop()
        if serving is not None:
            serving.cancel()

    for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
            loop.add_signal_handler(signum, on_signal, signum)

    reader, writer = await stdio_streams(limit=STDIO_LIMIT_BYTES)
    try:
        # The router finds the protocol's methods on the object by name. The
        # library names its streams from the client's side: it writes to
        # "input" and reads from "output".
        await acp.run_agent(
            cast("Any", agent),
            input_stream=writer,
            output_stream=_check_lines(reader),
            use_unstable_protocol=True,
        )
    except asyncio.CancelledError:
        if not ended_by:
            raise
    finally:
        await agent.shutdown()
    return 128 + ended_by[0] if ended_by else 0


# Kept importable for hosts that want settings without a session.
__all__ = ["AcpHost", "LocusCodeAgent", "config_options", "load_settings", "mode_state", "serve"]
