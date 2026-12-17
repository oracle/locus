# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Sessions on disk.

One directory per session, grouped by project::

    ~/.locus/sessions/<project-key>/<session-id>/
        meta.json          title, cwd, model, mode, totals, timestamps
        transcript.jsonl   what the person saw, in order: the replay source
        checkpoints/       the conversation the model sees (FileCheckpointer)
        audit.jsonl        every permission decision, hash-chained

``transcript.jsonl`` and ``checkpoints/`` are two views of one conversation
and neither is derived from the other: the transcript is for people (tool
titles, diffs, notices), the checkpoint is for the model.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from locus_code.engine.settings import home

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


class SessionStore:
    """One session's directory."""

    def __init__(self, cwd: Path, session_id: str) -> None:
        self.cwd = cwd
        self.session_id = session_id
        self.dir = sessions_root() / project_key(cwd) / session_id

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

    def exists(self) -> bool:
        return self.meta_path.is_file()

    # -------------------------------------------------------------- meta --

    def load_meta(self) -> SessionMeta | None:
        try:
            data = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        known = set(SessionMeta.__dataclass_fields__)
        try:
            return SessionMeta(**{k: v for k, v in data.items() if k in known})
        except TypeError:
            return None

    def save_meta(self, meta: SessionMeta) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(meta), indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.meta_path)

    # -------------------------------------------------------- transcript --

    def append(self, kind: str, **data: Any) -> None:
        """Record one thing the person saw."""
        self.dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"kind": kind, "at": now_iso(), **data}, default=str)
        with self.transcript_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def transcript(self) -> list[dict[str, Any]]:
        """The recorded transcript, skipping any line that does not parse."""
        entries: list[dict[str, Any]] = []
        try:
            lines = self.transcript_path.read_text(encoding="utf-8").splitlines()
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
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                known = set(SessionMeta.__dataclass_fields__)
                meta = SessionMeta(**{k: v for k, v in data.items() if k in known})
            except (OSError, json.JSONDecodeError, TypeError):
                continue
            # A session nobody typed into is not worth offering to resume.
            if meta.turns > 0:
                found.append(meta)
    found.sort(key=lambda m: m.updated_at, reverse=True)
    return found


def find_session(session_id: str) -> SessionStore | None:
    """The store of a session id (or a unique prefix of one), in any project."""
    root = sessions_root()
    if not root.is_dir() or not session_id:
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
        cwd = Path(json.loads(meta_file.read_text(encoding="utf-8"))["cwd"])
    except (OSError, json.JSONDecodeError, KeyError):
        return None
    store = SessionStore(cwd, chosen[1])
    store.dir = chosen[0]
    return store
