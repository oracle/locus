# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Serving over standard input and output, with every incoming line checked first."""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
from typing import Any, cast

import acp

from locus_code.engine import models, winstdin
from locus_code.engine.acp_agent.agent import LocusCodeAgent
from locus_code.engine.acp_agent.base import STDIO_LIMIT_BYTES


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


def _ending_signals() -> list[int]:
    """The signals that end the engine, as far as this system has them.

    Windows has no ``SIGHUP``, and its event loop takes no signal handlers at
    all: there the client ends the engine by closing its input.
    """
    names = ("SIGTERM", "SIGHUP", "SIGINT")
    return [int(getattr(signal, name)) for name in names if hasattr(signal, name)]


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

    for signum in _ending_signals():
        with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
            loop.add_signal_handler(signum, on_signal, signum)

    # On Windows a thread waits on the input from here on, and a program handed
    # that same pipe would wait with it: what the engine starts gets an empty one.
    winstdin.withhold()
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
