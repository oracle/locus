# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The agent the protocol talks to: its requests become session calls."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import acp
from acp import schema as s

from locus_code import __version__
from locus_code.engine import models
from locus_code.engine.acp_agent.base import LIST_PAGE, PROTOCOL_VERSION, _sdk_version
from locus_code.engine.acp_agent.content import _block, _os_error
from locus_code.engine.acp_agent.host import AcpHost
from locus_code.engine.acp_agent.lingering import Lingering, catch_up
from locus_code.engine.acp_agent.options import config_options, mode_state
from locus_code.engine.session import Session
from locus_code.engine.store import (
    SessionStore,
    find_session,
    list_sessions,
    valid_session_id,
)


class LocusCodeAgent:
    """The ACP agent: one per connection, any number of sessions."""

    def __init__(
        self,
        *,
        model: str | None = None,
        mode: str | None = None,
        effort: str | None = None,
        lingering: Lingering | None = None,
    ) -> None:
        #: Where the sessions at work go when the client does (an engine on a
        #: socket); ``None`` where the engine ends with its client.
        self._lingering = lingering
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

    async def _caught_up(self, session: Session) -> None:
        """A client took up a session whose turn is running: show what the turn has under
        way, then put to the client what waits for an answer."""
        host = self._hosts.get(session.id)
        if host is not None and host.away:
            await catch_up(session)
            host.back()

    async def _turn(self, session: Session, wake_id: Any, blocks: list[Any]) -> Any:
        """Run one turn of ``session``.

        On a socket the turn is not the request's own: it goes on when the
        client goes, and a client that comes back finds it at work.
        """
        work = (
            session.wake(wake_id)
            if isinstance(wake_id, str) and wake_id
            else session.prompt(blocks)
        )
        if self._lingering is None:
            return await work
        turn = asyncio.ensure_future(work)
        self._lingering.started(session, turn)
        return await asyncio.shield(turn)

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
        if self._lingering is not None and self._lingering.open_in_another(session_id, self):
            raise acp.RequestError.invalid_params(
                {
                    "message": "this session is open in another client of this engine. Close "
                    "it there, or fork it for a second line of work"
                }
            )
        parked = self._lingering.take(session_id) if self._lingering is not None else None
        if parked is not None:
            # At work without a client since its own went: taken up as it is.
            parked.host.attach(
                self._conn,
                self,
                can_ask=self._can_ask,
                can_secret=self._can_secret,
                can_wake=self._can_wake,
            )
            self._hosts[session_id] = parked.host
            self.sessions[session_id] = parked.session
            return parked.session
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
        await self._caught_up(session)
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
        await self._caught_up(session)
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
        if config_id in ("effort", "suggestions"):
            choose = session.choose_effort if config_id == "effort" else session.choose_suggestions
            try:
                await choose(str(value))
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
            result = await self._turn(session, wake_id, blocks)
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
