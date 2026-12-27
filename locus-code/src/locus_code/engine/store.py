# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Sessions on disk.

One directory per session, grouped by project::

    ~/.locus/sessions/<project-key>/<session-id>/
        meta.json          title, cwd, model, mode, totals, timestamps
        transcript.jsonl   what the person saw, in order: the replay source
        checkpoints/       the conversation the model sees (FileCheckpointer)
        results/           command output too long to show, kept whole
        audit.jsonl        every permission decision, hash-chained

``transcript.jsonl`` and ``checkpoints/`` are two views of one conversation
and neither is derived from the other: the transcript is for people (tool
titles, diffs, notices), the checkpoint is for the model.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from locus_code.engine import oslock
from locus_code.engine.settings import home
from locus_code.engine.winpaths import device_name, on_windows

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def project_key(cwd: Path) -> str:
    """A directory name for a project path: readable, and unique per path."""
    resolved = str(cwd.resolve())
    slug = _SAFE.sub("-", resolved).strip("-")[-60:] or "root"
    digest = hashlib.sha256(resolved.encode()).hexdigest()[:8]
    return f"{slug}-{digest}"


def sessions_root() -> Path:
    return home() / "sessions"


def new_session_id() -> str:
    return uuid.uuid4().hex


_SESSION_ID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,63}")


def valid_session_id(text: str) -> bool:
    """Whether ``text`` can name a session: a short plain name, never a path.

    An id comes from outside (a flag, a client's request) and becomes a
    directory name: one with a separator, dots or great length must not.
    """
    # On Windows ``nul`` and ``com1`` are devices, in any folder: no session is kept in one.
    return bool(_SESSION_ID.fullmatch(text)) and not (on_windows() and device_name(text))


@dataclass
class SessionMeta:
    """What is known about a session without opening its conversation."""

    session_id: str
    cwd: str
    title: str = ""
    model: str = ""
    mode: str = "default"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    turns: int = 0
    tokens: dict[str, int] = field(default_factory=dict)
    cost_usd: float | None = None
    #: Tokens in the context after the last model call, for the status line.
    context_used: int = 0
    #: The goal the session works toward (``/goal``), empty when there is none.
    goal: str = ""
    #: The folder the session left when it moved into a worktree, to go back
    #: to; empty when it has not moved.
    origin: str = ""
    #: How hard the model thinks, where it was chosen for this session
    #: (``/effort``, ``--effort``); empty when it was not.
    effort: str = ""
    #: The spending limit chosen for this session (``/budget``, ``--budget``);
    #: empty when it chose none and the settings decide.
    budget: dict[str, Any] = field(default_factory=dict)
    #: The remote workspace the session works on, as its address was written
    #: (``--workspace``); empty when it works on this machine.
    workspace: str = ""


_META_TYPES: dict[str, tuple[type, ...]] = {
    "session_id": (str,),
    "cwd": (str,),
    "title": (str,),
    "model": (str,),
    "mode": (str,),
    "created_at": (str,),
    "updated_at": (str,),
    "turns": (int,),
    "tokens": (dict,),
    "cost_usd": (int, float, type(None)),
    "context_used": (int,),
    "goal": (str,),
    "origin": (str,),
    "effort": (str,),
    "budget": (dict,),
    "workspace": (str,),
}


def meta_from(data: Any) -> SessionMeta | None:
    """A session's record from what its file holds, or ``None`` when it is not one.

    The file is read back by every listing: a field of the wrong type in one
    session must cost that session, not the list.
    """
    if not isinstance(data, dict):
        return None
    fields: dict[str, Any] = {}
    for name, kinds in _META_TYPES.items():
        if name not in data:
            continue
        value = data[name]
        if not isinstance(value, kinds) or isinstance(value, bool):
            return None
        fields[name] = value
    tokens = fields.get("tokens", {})
    if not all(isinstance(k, str) and type(v) is int for k, v in tokens.items()):
        return None
    try:
        return SessionMeta(**fields)
    except TypeError:  # no id, or no directory
        return None


#: The key an earlier release kept a dropped result under.
_DROPPED_EARLIER = re.compile(r"dropped-[A-Za-z0-9_.-]{0,120}")


class SessionStore:
    """One session's directory."""

    def __init__(self, cwd: Path, session_id: str) -> None:
        self.cwd = cwd
        self.session_id = session_id
        self.dir = sessions_root() / project_key(cwd) / session_id
        #: Why the session can no longer be saved, once a write has failed.
        self.problem: str | None = None
        self._claim: Any = None

    # ------------------------------------------------------------ layout --

    @property
    def meta_path(self) -> Path:
        return self.dir / "meta.json"

    @property
    def transcript_path(self) -> Path:
        return self.dir / "transcript.jsonl"

    @property
    def checkpoints_dir(self) -> Path:
        return self.dir / "checkpoints"

    @property
    def audit_path(self) -> Path:
        return self.dir / "audit.jsonl"

    @property
    def results_dir(self) -> Path:
        return self.dir / "results"

    def _result_path(self, key: str) -> Path:
        return self.results_dir / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".txt")

    def keep_result(self, key: str, content: str) -> None:
        """Keep ``content`` whole under ``key``, where ``fetch_tool_result`` reads it back."""
        try:
            self.results_dir.mkdir(parents=True, exist_ok=True)
            self._result_path(key).write_text(content, encoding="utf-8")
        except OSError as exc:
            self._failed(exc)

    def kept_result(self, key: str) -> str | None:
        try:
            return self._result_path(key).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def results(self) -> Any:
        """Where a command's output too long to show is kept whole, by key."""
        from locus.tools.result_storage import ToolResultStore

        kept_result = self.kept_result

        class SessionResults(ToolResultStore):
            """The result store of one session.

            The store looks up result keys only. A session opened again may
            hold notes that name a key of the shape an earlier release dropped
            results under, so that one shape is read too. Every key becomes a
            file name by its hash, inside this session's own folder.
            """

            def load(self, key: str, *, run_id: str | None = None) -> str | None:
                if _DROPPED_EARLIER.fullmatch(key):
                    return kept_result(key)
                return super().load(key, run_id=run_id)

        # The harness cuts a command's output at 30,000 characters: whatever it
        # cuts is kept.
        return SessionResults(
            save=self.keep_result,
            load=self.kept_result,
            threshold_chars=30_000,
            preview_chars=8_000,
        )

    def exists(self) -> bool:
        return self.meta_path.is_file()

    # ------------------------------------------------------------ in use --

    def claim(self) -> int | None:
        """Mark the session as open in this process.

        Returns the id of another running process that has it open (``0`` when
        it cannot be told which), else ``None``. The mark is an advisory lock
        the system drops when a process ends, however it ends, so a crash
        leaves nothing to clean up. Two processes on one session are not
        stopped: each is told, because both write one history and neither sees
        what the other did.
        """
        if self._claim is not None:
            return None
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            handle = (self.dir / "in-use").open("a+", encoding="utf-8")
        except OSError:
            return None
        try:
            oslock.take(handle)
        except (oslock.Held, OSError):
            holder = 0
            with contextlib.suppress(OSError, ValueError):
                handle.seek(0)
                holder = int(handle.read().strip() or 0)
            handle.close()
            # Held by this very process: the same session opened twice in it.
            return None if holder == os.getpid() else holder
        with contextlib.suppress(OSError):
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()))
            handle.flush()
        self._claim = handle
        return None

    def release(self) -> None:
        """Let go of the mark :meth:`claim` made."""
        handle, self._claim = self._claim, None
        if handle is not None:
            with contextlib.suppress(OSError):
                handle.close()

    def set_aside(self, path: Path) -> Path | None:
        """Move a file of the session that cannot be read out of the way, and keep it."""
        for number in range(1, 1000):
            target = path.with_name(f"{path.stem}.damaged-{number}{path.suffix}")
            if target.exists():
                continue
            try:
                path.rename(target)
            except OSError:
                return None
            return target
        return None

    def damaged(self, path: Path) -> list[str]:
        """The names of the copies :meth:`set_aside` has kept of ``path``."""
        try:
            return sorted(p.name for p in self.dir.glob(f"{path.stem}.damaged-*{path.suffix}"))
        except OSError:
            return []

    # -------------------------------------------------------------- meta --

    def load_meta(self) -> SessionMeta | None:
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):  # unreadable, not UTF-8, or not JSON
            return None
        return meta_from(data)

    def save_meta(self, meta: SessionMeta) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.meta_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(meta), indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.meta_path)
        except OSError as exc:
            self._failed(exc)

    def _failed(self, exc: OSError) -> None:
        """A write failed. The conversation goes on; what is lost is its record."""
        if self.problem is None:
            self.problem = f"{self.dir}: {exc.strerror or exc}"

    # -------------------------------------------------------- transcript --

    def append(self, kind: str, **data: Any) -> None:
        """Record one thing the person saw."""
        line = json.dumps({"kind": kind, "at": now_iso(), **data}, default=str)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            with self.transcript_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError as exc:
            self._failed(exc)

    def shown(self) -> list[dict[str, Any]]:
        """The transcript as it stands: without the turns a ``/rewind`` went back over."""
        kept: list[dict[str, Any]] = []
        for entry in self.transcript():
            if entry.get("kind") != "rewind":
                kept.append(entry)
                continue
            back_to = entry.get("to")
            start = next(
                (
                    index
                    for index, earlier in enumerate(kept)
                    if earlier.get("kind") == "user" and earlier.get("turn") == back_to
                ),
                None,
            )
            if start is not None:
                del kept[start:]
        return kept

    def transcript(self) -> list[dict[str, Any]]:
        """The recorded transcript, skipping any line that does not parse."""
        entries: list[dict[str, Any]] = []
        try:
            # A damaged byte costs one line, not the whole transcript.
            text = self.transcript_path.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
        except OSError:
            return entries
        for line in lines:
            with contextlib.suppress(json.JSONDecodeError):
                entry = json.loads(line)
                if isinstance(entry, dict):
                    entries.append(entry)
        return entries


def list_sessions(cwd: Path | None = None) -> list[SessionMeta]:
    """Saved sessions, newest first: one project's, or every project's."""
    root = sessions_root()
    if cwd is not None:
        projects = [root / project_key(cwd)]
    else:
        projects = [p for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
    found: list[SessionMeta] = []
    for project in projects:
        if not project.is_dir():
            continue
        for entry in project.iterdir():
            meta_file = entry / "meta.json"
            if not meta_file.is_file():
                continue
            try:
                meta = meta_from(json.loads(meta_file.read_text(encoding="utf-8")))
            except (OSError, ValueError, RecursionError):
                continue
            # A session nobody typed into is not worth offering to resume.
            if meta is not None and meta.turns > 0:
                found.append(meta)
    found.sort(key=lambda m: m.updated_at, reverse=True)
    return found


def find_session(session_id: str) -> SessionStore | None:
    """The store of a session id (or a unique prefix of one), in any project."""
    root = sessions_root()
    if not valid_session_id(session_id) or not root.is_dir():
        return None
    matches: list[tuple[Path, str]] = []
    for project in root.iterdir():
        if not project.is_dir():
            continue
        for entry in project.iterdir():
            if entry.name == session_id or entry.name.startswith(session_id):
                matches.append((entry, entry.name))
    exact = [m for m in matches if m[1] == session_id]
    chosen = exact[0] if exact else (matches[0] if len(matches) == 1 else None)
    if chosen is None:
        return None
    meta_file = chosen[0] / "meta.json"
    try:
        meta = meta_from(json.loads(meta_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError):
        return None
    if meta is None:
        return None
    cwd = Path(meta.cwd)
    store = SessionStore(cwd, chosen[1])
    store.dir = chosen[0]
    return store
