# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A box runner's progress, sent to the gateway's run stream.

The runner may describe what it is doing — tokens, thinking, a tool starting
and finishing, a command's output — and nothing else. Decisions, holds,
approvals, sandbox and egress events, the workspace diff and the run's end are
written by the gateway alone, from what it decided and observed itself.
:data:`ALLOWED_TYPES` is that list; :meth:`GatewayEvents.emit` refuses any
other type before it leaves the box, and the gateway refuses it again.

Events are numbered from 0 in the order they were emitted and sent in batches::

    POST /internal/v1/runs/{run_id}/events
    {"seq_from": 12, "events": [{"type": "token", ...}, ...]}

``seq_from`` is the number of the batch's first event, so a batch the gateway
already has (a retry after a lost answer) is recognised and not recorded twice.

**Outages.** When the gateway cannot be reached, a batch waits in the spool
instead of being lost; the next successful :meth:`~GatewayEvents.flush` sends
what is spooled first, in order. A refusal (4xx) is not an outage: it is
raised, because resending the same batch would be refused again, and a
spooled batch that is refused leaves the spool.

**The spool file.** The runner sends what it queued itself. It keeps the
waiting batches in memory and writes them to the spool file
(``/sandbox/.locus/events.jsonl`` by default) only so that the next runner of
the run, a new process after a park, can send what this one could not. A file
is never read back by the process that wrote it, so nothing put there while
the agent's commands run is sent by this runner.

The next runner reads the file once, before any command of its own runs, and
checks every line again as if it came from outside (:meth:`GatewayEvents.emit`'s
rule, and more): a batch is kept only when it is an object with a number and
a list of events, every event has a type a runner may report, and its numbers
are ones the run has already given out. Anything else is dropped. A spool
that is a link, or not a regular file, is not read.
"""

from __future__ import annotations

import contextlib
import json
import logging
from pathlib import Path
from typing import Any

from locus.runner.client import GatewayClient, GatewayError, GatewayUnavailable


__all__ = ["ALLOWED_TYPES", "DEFAULT_SPOOL", "GatewayEvents"]

logger = logging.getLogger(__name__)

#: The event types a runner may report.
ALLOWED_TYPES = frozenset(
    {
        "token",
        "think",
        "tool_start",
        "tool_complete",
        "tool.sandbox.output",
        "harness.exec",
        "playbook_step",
        "playbook_progress",
    }
)

#: Where undelivered batches wait, on the box's persistent volume.
DEFAULT_SPOOL = Path("/sandbox/.locus/events.jsonl")

#: Events per request.
DEFAULT_BATCH = 64


class GatewayEvents:
    """Batched, numbered, spooled event delivery to the gateway.

    Args:
        client: The runner's gateway client.
        spool: The spool file for batches the gateway could not take. It is
            read once, here, and every batch in it is checked before it is
            kept (see the module's notes on the spool file).
        batch_size: Events per request; :meth:`emit` flushes when a batch is full.
        start_seq: The number of the next event (a resumed runner continues
            where it stopped, from what the gateway reported).
    """

    def __init__(
        self,
        client: GatewayClient,
        *,
        spool: Path | str = DEFAULT_SPOOL,
        batch_size: int = DEFAULT_BATCH,
        start_seq: int = 0,
    ) -> None:
        self._client = client
        self._spool = Path(spool)
        self._batch_size = max(1, batch_size)
        self._seq = start_seq
        self._pending: list[dict[str, Any]] = []
        #: Batches the gateway could not take yet, oldest first. The spool file
        #: is this list written down for the next runner, never the other way.
        self._waiting: list[dict[str, Any]] = self._load_spool()

    @property
    def path(self) -> str:
        return f"/internal/v1/runs/{self._client.run_id}/events"

    @property
    def next_seq(self) -> int:
        """The number the next emitted event will get."""
        return self._seq + len(self._pending)

    @property
    def spooled(self) -> int:
        """How many batches are waiting in the spool."""
        return len(self._waiting)

    async def emit(self, event: dict[str, Any]) -> None:
        """Queue one event; send the batch when it is full.

        Raises:
            ValueError: the event has a type a runner may not report.
        """
        kind = event.get("type")
        if kind not in ALLOWED_TYPES:
            raise ValueError(f"a runner may not report {kind!r} events")
        self._pending.append(dict(event))
        if len(self._pending) >= self._batch_size:
            await self.flush()

    async def flush(self) -> bool:
        """Send the spool, then the queued batch. True when nothing is left undelivered.

        Raises:
            GatewayError: the gateway refused a batch.
        """
        batch: dict[str, Any] | None = None
        if self._pending:
            batch = {"seq_from": self._seq, "events": self._pending}
            self._seq += len(self._pending)
            self._pending = []
        if not await self._drain_spool():
            if batch is not None:
                self._keep(batch)
            return False
        if batch is None:
            return True
        try:
            await self._client.request("POST", self.path, json=batch)
        except GatewayUnavailable:
            self._keep(batch)
            return False
        return True

    async def _drain_spool(self) -> bool:
        """Send the waiting batches, oldest first. True when none is left."""
        while self._waiting:
            try:
                await self._client.request("POST", self.path, json=self._waiting[0])
            except GatewayUnavailable:
                self._write_spool()
                return False
            except GatewayError:
                # Sent again it would be refused again: it leaves the spool, so
                # the batches behind it are not held up for good.
                del self._waiting[0]
                self._write_spool()
                raise
            del self._waiting[0]
        self._write_spool()
        return True

    def _keep(self, batch: dict[str, Any]) -> None:
        """Put a batch the gateway could not take at the end of the spool."""
        self._waiting.append(batch)
        self._write_spool()

    def _write_spool(self) -> None:
        """Make the spool file say what is waiting; no file when nothing is.

        The file is replaced whole, so whatever else was at that path (another
        file's content, a link) is gone and never read.
        """
        if not self._waiting:
            # Nothing depends on the removal: a file left behind is checked
            # line by line by the runner that finds it.
            with contextlib.suppress(OSError):
                self._spool.unlink()
            return
        self._spool.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(batch, separators=(",", ":")) + "\n" for batch in self._waiting)
        scratch = self._spool.with_name(self._spool.name + ".tmp")
        scratch.write_text(text, encoding="utf-8")
        scratch.replace(self._spool)

    def _load_spool(self) -> list[dict[str, Any]]:
        """The batches the previous runner of this run left, each checked again."""
        if self._spool.is_symlink() or not self._spool.is_file():
            return []
        try:
            lines = self._spool.read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):
            logger.warning("the event spool could not be read; nothing is taken from it")
            return []
        kept: list[dict[str, Any]] = []
        dropped = 0
        for line in lines:
            if not line.strip():
                continue
            batch = self._checked(line)
            if batch is None:
                dropped += 1
            else:
                kept.append(batch)
        if dropped:
            # A count, never the content: the lines are not the runner's own.
            logger.warning("dropped %d line(s) of the event spool that are not batches", dropped)
        return kept

    def _checked(self, line: str) -> dict[str, Any] | None:
        """The batch a spool line holds, or ``None`` when it may not be sent.

        A batch from the spool was numbered before it was spooled, so its
        numbers are below the number of the next event.
        """
        try:
            batch = json.loads(line)
        except ValueError:
            return None
        if not isinstance(batch, dict):
            return None
        seq_from = batch.get("seq_from")
        events = batch.get("events")
        # ``type(...) is int``: JSON's true and false are ints to isinstance.
        if type(seq_from) is not int or seq_from < 0:
            return None
        if not isinstance(events, list) or not events:
            return None
        if not all(_reportable(event) for event in events):
            return None
        if seq_from + len(events) > self._seq:
            return None
        # Only the two fields a batch has: nothing else on the line is passed on.
        return {"seq_from": seq_from, "events": events}


def _reportable(event: Any) -> bool:
    """Whether ``event`` is an object with a type a runner may report."""
    if not isinstance(event, dict):
        return False
    kind = event.get("type")
    return isinstance(kind, str) and kind in ALLOWED_TYPES
