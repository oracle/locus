# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The traces of a session: started with the agent, kept across a rebuild, sent at the end."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from locus_code.engine import telemetry

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _tracing_hook(self: Session, model: Any) -> Any:
    """The hook that traces the agent being built, where the settings name a collector."""
    problems: list[str] = []
    config = telemetry.read(self.settings, problems)
    held = self._tracing
    if held is not None and held.config != config:
        # The settings changed under the session (a folder was trusted): start over.
        held.close()
        held = self._tracing = None
    if held is None:
        self._loop = asyncio.get_running_loop() if _running() else self._loop
        held = self._tracing = telemetry.start(
            config, model, problems, lambda: self._traces_failed(config.where)
        )
    self.problems.extend(problem for problem in problems if problem not in self.problems)
    return held.hook if held is not None else None


def _running() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _traces_failed(self: Session, where: str) -> None:
    """The collector did not take the traces: said once, from the thread that sends them."""
    said = (
        f"telemetry: traces could not be sent to {where}. The session goes on; nothing "
        "waits for the collector."
    )
    if said not in self.problems:
        self.problems.append(said)
    loop = self._loop
    if loop is None or loop.is_closed():
        return

    def tell() -> None:
        task = loop.create_task(
            self.host.notice("warning", "Traces are not being sent", said.partition(": ")[2])
        )
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    loop.call_soon_threadsafe(tell)


def telemetry_status(self: Session) -> str:
    """Where traces go, as ``/status`` shows it; ``""`` when none are sent."""
    held = self._tracing
    if held is None:
        return ""
    what = (
        "with prompts, answers and tool results"
        if held.config.content
        else "names, timings and token counts only"
    )
    return f"traces to {held.config.where} · {what}"


async def _tracing_close(self: Session) -> None:
    """Send the last spans, off the event loop, and let the exporter go."""
    held, self._tracing = self._tracing, None
    if held is not None:
        await asyncio.to_thread(held.close)
