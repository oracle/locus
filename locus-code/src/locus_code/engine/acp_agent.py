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
import logging
from importlib import metadata
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlparse

import acp
from acp import schema as s

from locus_code import __version__
from locus_code.engine import models
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings
from locus_code.engine.store import SessionStore, find_session, list_sessions
from locus_code.engine.views import (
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

    def __init__(self, conn: Any, session_id: str, *, can_ask: bool, owner: LocusCodeAgent) -> None:
        self._conn = conn
        self._id = session_id
        self._owner = owner
        self.can_ask = can_ask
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

    async def ask(self, tool_call_id: str, questions: list[Question]) -> dict[str, str] | None:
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
        if not isinstance(answers, dict):
            return None
        return {str(k): str(v) for k, v in answers.items()}


def mode_state(session: Session) -> s.SessionModeState:
    return s.SessionModeState(
        current_mode_id=session.mode,
        available_modes=[s.SessionMode(id=m[0], name=m[1], description=m[2]) for m in MODES],
    )


def config_options(session: Session) -> list[Any]:
    offered = models.choices(session.model, session.settings)
    return [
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
            return None
        uri = str(getattr(resource, "uri", "") or "")
        name = unquote(urlparse(uri).path) if uri.startswith("file://") else uri
        return {"type": "embedded", "name": name or "attachment", "text": text}
    return None


class LocusCodeAgent:
    """The ACP agent: one per connection, any number of sessions."""

    def __init__(self, *, model: str | None = None, mode: str | None = None) -> None:
        self._default_model = model
        self._default_mode = mode
        self._conn: Any = None
        self._can_ask = False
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
        return s.InitializeResponse(
            protocol_version=PROTOCOL_VERSION,
            agent_info=s.Implementation(name="locus-code", title="Locus Code", version=__version__),
            agent_capabilities=s.AgentCapabilities(
                load_session=True,
                prompt_capabilities=s.PromptCapabilities(image=False, embedded_context=True),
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
            model = locus.get("model") or model
            mode = locus.get("mode") or mode
        return model, mode

    def _attach(self, session_id: str) -> AcpHost:
        host = AcpHost(self._conn, session_id, can_ask=self._can_ask, owner=self)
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
        host = AcpHost(self._conn, "", can_ask=self._can_ask, owner=self)
        try:
            session = await Session.create(cwd=Path(cwd), host=host, model=model, mode=mode)
        except models.ModelError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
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
            )
        except models.ModelError as exc:
            raise acp.RequestError.invalid_params({"message": str(exc)}) from exc
        except LookupError as exc:
            raise acp.RequestError.resource_not_found(f"session:{session_id}") from exc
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
        return s.ListSessionsResponse(
            sessions=[
                s.SessionInfo(
                    session_id=m.session_id,
                    cwd=m.cwd,
                    title=m.title or None,
                    updated_at=m.updated_at,
                    field_meta={"locus": {"model": m.model, "turns": m.turns}},
                )
                for m in saved[:200]
            ]
        )

    async def close_session(self, session_id: str, **kwargs: Any) -> s.CloseSessionResponse:
        session = self.sessions.pop(session_id, None)
        self._hosts.pop(session_id, None)
        if session is not None:
            await session.close()
        return s.CloseSessionResponse()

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
        try:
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
            limit = int(params.get("limit", 20) or 20)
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
        return None

    async def shutdown(self) -> None:
        for session in list(self.sessions.values()):
            await session.close()
        self.sessions.clear()


async def serve(*, model: str | None = None, mode: str | None = None) -> None:
    """Run the engine on this process's standard input and output."""
    models.ensure_demo_provider()
    agent = LocusCodeAgent(model=model, mode=mode)
    try:
        # The router finds the protocol's methods on the object by name.
        await acp.run_agent(cast("Any", agent), use_unstable_protocol=True)
    finally:
        await agent.shutdown()


# Kept importable for hosts that want settings without a session.
__all__ = ["AcpHost", "LocusCodeAgent", "config_options", "load_settings", "mode_state", "serve"]
