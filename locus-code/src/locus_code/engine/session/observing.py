# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The observation pack: large old tool outputs sent as placeholders the agent reads back.

A long session sends every tool output again with every model call. With
``"observationPack": true`` in the settings, the SDK's
:class:`~locus.memory.observation_pack.ObservationPack` keeps each large
output whole in the session's own folder and, once the output is a few calls
old, sends a short placeholder in its place: where it came from, its first
and last lines, and an id. ``obs_recall`` reads the exact text back by that
id, a page at a time.

What the session adds to the SDK's mechanism:

- The archive is in the session's folder, so it is kept, resumed, copied by
  ``/fork`` and removed with the session.
- ``obs_recall`` is behind the permission gate like every other tool, and
  its calls are on the audit log.
- ``/compact`` archives the outputs it clears, as the compaction the agent
  does by itself already does.

It is off unless the settings turn it on. With it on, an output up to the
pack's inline limit is sent whole until it is old, where it would otherwise
be cut on arrival: a short session can send more with it than without.
"""

from __future__ import annotations

import contextlib
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.memory.observation_pack import session_directory_name
from locus.tools.decorator import Tool, tool

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: The tool that reads an archived output back, by the name the SDK's placeholders give it.
NAME = "obs_recall"

#: The folder of a session's archive, inside the session's own.
FOLDER = "observation-pack"

#: The size, in bytes, from which an output is archived: the least, the most, and the usual.
_THRESHOLD = (2 * 1024, 1024 * 1024)
#: How many model calls carry an output whole before a placeholder goes: the least and the most.
_FULL_SENDS = (0, 20)


def _number(value: Any, low: int, high: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return int(min(max(value, low), high))


def problems(said: dict[str, Any]) -> list[str]:
    """What is wrong with an ``observationPack`` setting."""
    found = []
    for key in ("thresholdBytes", "fullSends"):
        if key in said and _number(said[key], 0, 1) is None:
            found.append(f"observationPack.{key} is not a number, so the usual one is used")
    return found


def _observation_config(self: Session) -> dict[str, Any] | None:
    """The pack as the agent is given it; ``None`` while the settings leave it off."""
    said = self.settings.observation_pack
    if said.get("enabled") is not True:
        return None
    config: dict[str, Any] = {"enabled": True, "directory": str(self.store.dir)}
    threshold = _number(said.get("thresholdBytes"), *_THRESHOLD)
    if threshold is not None:
        config["threshold_bytes"] = threshold
    sends = _number(said.get("fullSends"), *_FULL_SENDS)
    if sends is not None:
        config["full_sends"] = sends
    return config


def _pack(self: Session) -> Any:
    """The agent's pack, when it has one."""
    return getattr(getattr(self, "agent", None), "_observation_pack", None)


def _recall_tool(self: Session) -> Tool:
    """``obs_recall``, reading from this session's archive."""

    async def obs_recall(id: str, offset: int = 0, line: int | None = None) -> str:
        """Read back the exact text of an earlier tool output that was archived to save
        context. Pass the id from its placeholder (obs_...) and a byte offset (0 to start,
        then the returned next_offset to continue), or a 1-based line to start at. Returns
        up to 16 KB or 400 lines per call.

        Args:
            id: The id the placeholder names, as in obs_0123456789abcdef01234567.
            offset: Byte offset to start at; the previous call's next_offset to continue.
            line: 1-based line to start at instead of a byte offset.
        """
        pack = self._pack()
        if pack is None:
            return "Nothing is archived in this session: the observation pack is off."
        text, _ = pack.recall(pack.session_key(self.id, None), id, offset=offset, line=line)
        return str(text)

    return tool(name=NAME, read_only=True, idempotent=True)(obs_recall)


def _observation_archive(self: Session) -> Any:
    """Where ``/compact`` archives the outputs it clears; ``None`` with the pack off."""
    pack = self._pack()
    return pack.archive_for(pack.session_key(self.id, None)) if pack is not None else None


def observation_status(self: Session) -> str:
    """The pack as ``/status`` shows it; ``""`` while it is off."""
    pack = self._pack()
    if pack is None:
        return ""
    stats = pack.stats(pack.session_key(self.id, None))
    if not stats.swaps and not stats.archived_on_arrival:
        return "on · nothing archived yet"
    saved = stats.bytes_saved // 1024
    return (
        f"on · {stats.swaps + stats.archived_on_arrival} outputs archived, "
        f"{saved:,} KB not sent again, {stats.recalls} read back"
    )


def archive_of(folder: Path, session_id: str) -> Path:
    """Where the archive of the session ``session_id`` is, in its folder ``folder``."""
    return folder / session_directory_name(session_id) / FOLDER


def _copy_archive(self: Session, folder: Path, session_id: str) -> None:
    """Give a copy of this session its archive: the placeholders it took over lead there."""
    mine = archive_of(self.store.dir, self.id)
    if not mine.is_dir():
        return
    theirs = archive_of(folder, session_id)
    with contextlib.suppress(OSError):
        theirs.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(mine, theirs, symlinks=False, dirs_exist_ok=True)
