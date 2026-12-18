# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the agent keeps from one session to the next.

A note is one Markdown file: a title, a line saying what it is about, and a
body. Notes about a project are kept per project under
``~/.locus/memory/<project>/``. Notes about the person and how they like to
work are kept in ``~/.locus/memory/user/`` and come along to every project.

A session starts with the list of its notes, title and line, in its
instructions. It reads one in full with ``recall``, writes one with
``remember`` and deletes one with ``forget``. The list is the one the session
started with: a note saved now is listed from the next session on, so the
instructions do not change under a conversation.

The notes are plain files the person can read, edit and delete.
``"memory": false`` in the settings turns the whole thing off.
"""

from __future__ import annotations

import contextlib
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from locus.tools.decorator import Tool, tool

from locus_code.engine.settings import home
from locus_code.engine.store import project_key

#: The tools, as the model names them. A subagent does not get them: what is
#: worth keeping is decided by the agent that talks to the person.
NAMES = ("remember", "recall", "forget")
SCOPES = ("project", "user")

TITLE_CHARS = 80
ABOUT_CHARS = 200
NOTE_CHARS = 8_000
#: How much of the instructions the list of notes may take.
INDEX_CHARS = 10_000

_SLUG = re.compile(r"[^a-z0-9]+")
_HEAD = re.compile(r"\A---\n(.*?)\n---\n?", re.DOTALL)
#: What a credential looks like. A note is a plain file: it holds where a
#: secret is kept, never the secret.
_CREDENTIAL = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:sk|pk|rk)-[A-Za-z0-9_-]{20,}"
    r"|\bgh[pousr]_[A-Za-z0-9]{30,}"
    r"|\bxox[abprs]-[A-Za-z0-9-]{10,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\b(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S{8,}",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Note:
    scope: str
    title: str
    about: str
    body: str
    saved: str
    path: Path


def _slug(title: str) -> str:
    return _SLUG.sub("-", title.lower()).strip("-")[:TITLE_CHARS] or "note"


def _one_line(text: str, most: int) -> str:
    return " ".join(str(text).split())[:most]


def _read(scope: str, path: Path) -> Note | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    fields: dict[str, str] = {}
    head = _HEAD.match(text)
    if head is not None:
        for line in head.group(1).splitlines():
            key, colon, value = line.partition(":")
            if colon:
                fields[key.strip().lower()] = value.strip()
        text = text[head.end() :]
    body = text.strip()
    title = fields.get("title") or path.stem.replace("-", " ")
    about = fields.get("about") or _one_line(body, ABOUT_CHARS)
    return Note(scope, title, about, body, fields.get("saved", ""), path)


class Memory:
    """The notes of one project, and the person's own."""

    def __init__(self, project: Path) -> None:
        root = home() / "memory"
        self.dirs = {"user": root / "user", "project": root / project_key(project)}

    def notes(self) -> list[Note]:
        """Every note: the person's first, then the project's, each by title."""
        found: list[Note] = []
        for scope, folder in self.dirs.items():
            try:
                files = sorted(folder.glob("*.md"))
            except OSError:
                continue
            notes = [note for path in files if (note := _read(scope, path)) is not None]
            found.extend(sorted(notes, key=lambda note: note.title.lower()))
        return found

    def find(self, title: str) -> Note | None:
        """The note with this title. The project's wins over the person's."""
        wanted = _slug(title)
        for note in reversed(self.notes()):
            if wanted in (note.path.stem, _slug(note.title)):
                return note
        return None

    def save(self, title: str, about: str, body: str, scope: str) -> Note:
        folder = self.dirs[scope]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{_slug(title)}.md"
        saved = date.today().isoformat()
        text = f"---\ntitle: {title}\nabout: {about}\nsaved: {saved}\n---\n\n{body}\n"
        # Written beside and moved into place: a reader never finds half a note.
        draft = path.with_suffix(".md.tmp")
        draft.write_text(text, encoding="utf-8")
        os.replace(draft, path)
        return Note(scope, title, about, body, saved, path)

    def forget(self, title: str) -> Note | None:
        note = self.find(title)
        if note is not None:
            with contextlib.suppress(OSError):
                note.path.unlink()
        return note

    def index(self) -> str:
        """The notes as a list for the instructions, cut when it is very long."""
        lines = [f"- [{note.scope}] {note.title}: {note.about}" for note in self.notes()]
        shown: list[str] = []
        used = 0
        for line in lines:
            if used + len(line) + 1 > INDEX_CHARS:
                left = len(lines) - len(shown)
                shown.append(f"[{left} more: recall with no title lists every note]")
                break
            shown.append(line)
            used += len(line) + 1
        return "\n".join(shown)


def keep(memory: Memory, title: str, about: str, note: str, scope: str) -> Note | str:
    """Save a note under the rules every note is saved under. The note, or why not."""
    name, line, body = _one_line(title, TITLE_CHARS), _one_line(about, ABOUT_CHARS), note
    if not name or not isinstance(body, str) or not body.strip():
        return "a note needs a title and something to say."
    if scope not in SCOPES:
        return f'scope is "project" or "user", not {scope!r}.'
    if len(body) > NOTE_CHARS:
        return (
            f"the note is {len(body):,} characters and the most is {NOTE_CHARS:,}. "
            "Keep what a later session needs, or split it by subject."
        )
    if _CREDENTIAL.search(body) or _CREDENTIAL.search(line) or _CREDENTIAL.search(name):
        return (
            "this reads like a credential, and a note is a plain file. Nothing was "
            "saved. Note where the credential is kept instead, not the credential."
        )
    try:
        return memory.save(name, line or _one_line(body, ABOUT_CHARS), body.strip(), scope)
    except OSError as exc:
        return f"the note could not be saved: {exc}"


def make_tools(memory: Memory) -> list[Tool]:
    """``remember``, ``recall`` and ``forget``, bound to ``memory``."""

    async def remember(title: str, about: str, note: str, scope: str = "project") -> str:
        """Keep a note for later sessions, or replace the note that has this title.

        Args:
            title: A few words naming the subject.
            about: One line saying what the note is for. It is all a later
                session sees of the note until it recalls it.
            note: The note itself: the fact, the steps, the address. Say when
                it was true, and why it matters if that is not obvious.
            scope: "project" for this project. "user" for the person and how
                they like to work: it comes along to every project.
        """
        saved = keep(memory, title, about, note, scope)
        if isinstance(saved, str):
            return f"Error: {saved}"
        return (
            f'Saved "{saved.title}" ({scope}) in {saved.path}. '
            "It is listed at the start of later sessions."
        )

    async def recall(title: str = "") -> str:
        """Read a note in full. With no title, list every note.

        Args:
            title: The title of the note, as listed.
        """
        notes = memory.notes()
        if not title.strip():
            if not notes:
                return "There are no notes yet."
            return "\n".join(f"- [{n.scope}] {n.title}: {n.about}" for n in notes)
        found = memory.find(title)
        if found is None:
            titles = ", ".join(f'"{n.title}"' for n in notes) or "none"
            return f"Error: there is no note titled {title!r}. The notes: {titles}."
        when = f", saved {found.saved}" if found.saved else ""
        return f"{found.title} ({found.scope}{when})\n{found.about}\n\n{found.body}"

    async def forget(title: str) -> str:
        """Delete a note that is wrong or no longer needed.

        Args:
            title: The title of the note, as listed.
        """
        gone = memory.forget(title)
        if gone is None:
            return f"Error: there is no note titled {title!r}."
        return f'Deleted "{gone.title}" ({gone.scope}).'

    made = [
        tool(name="remember")(remember),
        tool(name="recall", read_only=True)(recall),
        tool(name="forget")(forget),
    ]
    assert tuple(t.name for t in made) == NAMES
    return made
