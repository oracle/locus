# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Serving over a WebSocket on this machine.

``locus acp`` speaks the Agent Client Protocol on its standard input and
output, to the one program that started it. ``locus acp --port 8765`` speaks
the same protocol over a WebSocket instead, so that a client which did not
start the engine (an editor window, a desktop app) can reach one that is
already running, and several can at once. One text frame is one JSON-RPC
message; everything in ``docs/code/protocol.md`` holds as it does on stdio.

An engine reads files and runs commands, so who may connect is the whole
question:

- **Only this machine.** The socket is bound to the loopback address. To
  reach an engine on another machine, forward a port over SSH.
- **Only with the token.** A connection has to carry ``Authorization: Bearer
  <token>``. The token is made when the engine starts and written to a file
  only the person can read, ``~/.locus/serve/<port>.json``, with the address;
  it is printed nowhere. ``LOCUS_CODE_SERVE_TOKEN`` names one instead.
- **Not from a web page.** A browser sends an ``Origin`` with every WebSocket
  it opens, and cannot add the header the token goes in. A connection with an
  ``Origin`` is refused, token or not, so a page the person happens to visit
  cannot talk to the engine.

Each connection is a client of its own, with its own sessions. When it
closes, its sessions are closed and saved, and a client that comes back takes
one up again with ``session/load``. A turn that was at work goes on for a
while without its client: :mod:`~locus_code.engine.acp_agent.lingering`.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
import secrets
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from locus_code.engine import installed, models
from locus_code.engine.acp_agent.agent import LocusCodeAgent
from locus_code.engine.acp_agent.base import STDIO_LIMIT_BYTES, log
from locus_code.engine.acp_agent.lingering import Lingering
from locus_code.engine.acp_agent.stdio import _ending_signals, checked_line
from locus_code.engine.settings import home

#: The one address the engine listens on, and where on it the protocol is spoken.
HOST = "127.0.0.1"
PATH = "/acp"

#: The variable that names the token, for a client that cannot read the file.
TOKEN_ENV = "LOCUS_CODE_SERVE_TOKEN"

#: How many connections may wait to be taken up.
BACKLOG = 64

#: WebSocket close code for a connection that may not be made.
REFUSED = 1008

_PARSE_ERROR = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}


class Unavailable(Exception):
    """The engine cannot listen; the message says why, for the person."""


def connection_file(port: int) -> Path:
    """Where the address and the token of the engine on ``port`` are kept."""
    return home() / "serve" / f"{port}.json"


def _write_connection(port: int, token: str) -> Path:
    """Write the file a client of this person reads to find the engine. Theirs alone."""
    path = connection_file(port)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        path.parent.chmod(0o700)
    said = {"url": f"ws://{HOST}:{port}{PATH}", "token": token, "pid": os.getpid()}
    # Made closed, not closed afterwards: there is no moment at which others can read it.
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
    held = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(held, "w", encoding="utf-8") as out:
        json.dump(said, out)
    return path


class _Frames:
    """A WebSocket as the protocol library reads one: a message in, a message out."""

    def __init__(self, websocket: Any) -> None:
        self._ws = websocket

    async def send(self, message: dict[str, Any]) -> None:
        await self._ws.send_text(json.dumps(message))

    async def receive(self) -> dict[str, Any] | None:
        from starlette.websockets import WebSocketDisconnect

        while True:
            try:
                event = await self._ws.receive()
            except (WebSocketDisconnect, RuntimeError):
                return None
            if event["type"] == "websocket.disconnect":
                return None
            text = event.get("text")
            if text is None:
                continue  # the protocol is text: a binary frame says nothing
            try:
                # The same check a line on standard input gets before it is read.
                message = json.loads(checked_line(text.encode("utf-8")))
            except (ValueError, RecursionError):
                message = None
            if isinstance(message, dict):
                return message
            with contextlib.suppress(Exception):
                await self.send(_PARSE_ERROR)

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._ws.close()


def _may_connect(headers: Any, token: str) -> bool:
    """Whether a connection with these headers is the person's own client."""
    if headers.get("origin") is not None:
        return False  # a page in a browser, whatever else it sends
    kind, _, given = (headers.get("authorization") or "").partition(" ")
    return kind.lower() == "bearer" and hmac.compare_digest(given.strip(), token)


def _app(
    token: str, options: dict[str, Any], agents: set[LocusCodeAgent], lingering: Lingering
) -> Any:
    from acp.agent.connection import AgentSideConnection
    from starlette.applications import Starlette
    from starlette.routing import WebSocketRoute

    async def serve_client(websocket: Any) -> None:
        if not _may_connect(websocket.headers, token):
            await websocket.close(code=REFUSED)
            return
        await websocket.accept()
        agent = LocusCodeAgent(**options, lingering=lingering)
        agents.add(agent)
        # The router finds the protocol's methods on the object by name, as on stdio.
        speaks: Any = agent
        connection = AgentSideConnection(
            speaks, _Frames(websocket), listening=False, use_unstable_protocol=True
        )
        try:
            await connection.listen()
        finally:
            agents.discard(agent)
            with contextlib.suppress(Exception):
                await connection.close()
            # The client is gone. A turn at work goes on for a while, in case it
            # comes back; everything else of its is closed.
            await lingering.park(agent)

    return Starlette(routes=[WebSocketRoute(PATH, serve_client)])


async def _leave_when_idle(server: Any, busy: Callable[[], bool], seconds: float) -> None:
    """End the engine once nobody has been connected, and no turn at work, for ``seconds``."""
    loop = asyncio.get_running_loop()
    quiet_since = loop.time()
    while not server.should_exit:
        await asyncio.sleep(min(1.0, seconds / 4))
        if busy():
            quiet_since = loop.time()
        elif loop.time() - quiet_since >= seconds:
            server.should_exit = True


async def serve_socket(
    *,
    port: int,
    model: str | None = None,
    mode: str | None = None,
    effort: str | None = None,
    idle_exit: float | None = None,
) -> int:
    """Run the engine on a WebSocket of this machine until it is told to end.

    ``port`` 0 takes any free one. With ``idle_exit`` the engine ends by
    itself once no client has been connected for that many seconds: a client
    that starts an engine for itself need not stop it. Returns the exit code.
    """
    try:
        import uvicorn
        import websockets  # noqa: F401 - what serves the WebSocket for uvicorn
    except ImportError:
        raise Unavailable(
            "Listening on a socket needs a WebSocket package, which is not installed. "
            + installed.adding("serve")
        ) from None
    models.ensure_demo_provider()
    listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listening.bind((HOST, port))
        # Listening from here on, before the file that says where is written: a
        # client that reads the file and connects at once waits its turn, and is
        # not refused because the server had not taken the socket up yet.
        listening.listen(BACKLOG)
    except OSError as exc:
        listening.close()
        raise Unavailable(f"Port {port} on this machine cannot be listened on: {exc}") from None
    port = listening.getsockname()[1]
    token = os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(32)
    agents: set[LocusCodeAgent] = set()
    lingering = Lingering(clients=agents)
    app = _app(token, {"model": model, "mode": mode, "effort": effort}, agents, lingering)

    class Server(uvicorn.Server):
        """The server, with the signals left to the engine.

        Its own handling ends the process the moment serving stops: the
        connection file would stay, and commands would run on.
        """

        @contextlib.contextmanager
        def capture_signals(self) -> Any:
            yield

    # The implementation uvicorn keeps up, where this uvicorn has it; its first one otherwise.
    known = getattr(uvicorn.config, "WS_PROTOCOLS", {})
    server = Server(
        uvicorn.Config(
            app,
            ws="websockets-sansio" if "websockets-sansio" in known else "websockets",
            ws_max_size=STDIO_LIMIT_BYTES,
            lifespan="off",
            access_log=False,
            log_level="warning",
        )
    )
    ended_by: list[int] = []

    def on_signal(signum: int) -> None:
        # The commands first, and now: closing the connections takes a moment.
        ended_by.append(signum)
        running = [s for agent in list(agents) for s in agent.sessions.values()]
        for session in [*running, *lingering.sessions()]:
            with contextlib.suppress(Exception):
                session.backend.interrupt()
                session.backend._stop()
        server.should_exit = True

    loop = asyncio.get_running_loop()
    for signum in _ending_signals():
        with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
            loop.add_signal_handler(signum, on_signal, signum)
    path = _write_connection(port, token)
    # For the person, and without the token: a client reads that from the file.
    print(f"locus acp: listening on ws://{HOST}:{port}{PATH}; clients read {path}", file=sys.stderr)
    watching = (
        loop.create_task(
            _leave_when_idle(server, lambda: bool(agents) or len(lingering) > 0, idle_exit)
        )
        if idle_exit
        else None
    )
    try:
        await server.serve(sockets=[listening])
    finally:
        if watching is not None:
            watching.cancel()
        with contextlib.suppress(OSError):
            path.unlink()
        for agent in list(agents):
            with contextlib.suppress(Exception):
                await asyncio.shield(agent.shutdown())
        with contextlib.suppress(Exception):
            await asyncio.shield(lingering.close())
        log.debug("the socket is closed")
    return 128 + ended_by[0] if ended_by else 0
