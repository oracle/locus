# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``skill_file``: the files that come with a skill, read, listed and searched."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.tools import tool

from locus_code.engine.knowledge import window
from locus_code.engine.tools.base import (
    SKILL_FILE_CHARS,
    SKILL_FILE_LINES,
    SKILL_FILES_LISTED,
    SKILL_SEARCH_HITS,
    SKILL_SEARCH_WIDTH,
    SKILL_TEXT_SUFFIXES,
)

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


def make_skill_file(skills: list[Any], mounts: dict[str, dict[str, Path]] | None = None) -> Tool:
    """The ``skill_file`` tool: the files of an installed skill, read-only.

    A skill installed for the person, or shipped with the SDK, lives outside
    the workspace, where the file tools do not reach. This reads only inside
    the directories of the skills the session loaded, and inside the folders
    ``mounts`` adds to a skill: ``{"locus": {"source": <the SDK's package>}}``
    puts the installed SDK's source under ``source/`` of the ``locus`` skill.
    """
    roots: dict[str, Path] = {}
    for item in skills:
        if getattr(item, "path", None) is not None:
            roots[str(item.name)] = Path(item.path)
    added = mounts or {}

    def skill_file(
        skill_name: str,
        path: str = "",
        pattern: str = "",
        offset: int = 0,
        limit: int = SKILL_FILE_LINES,
    ) -> str:
        """Read, list or search the files that belong to a skill, such as its references.

        Use it for the files an activated skill lists under "Resource files",
        wherever the skill is installed. A folder is listed. With ``pattern``
        it returns the lines that contain that text, each with its file and
        line number, across one file or a whole folder; read around a hit
        with ``offset``. A long file comes in parts: the reply says where the
        next part starts.

        Args:
            skill_name: The skill's name, as in the skills catalog.
            path: A file or folder inside the skill, as listed: references/guide.md.
            pattern: Text to look for, any letter case. Leave empty to read or list.
            offset: The line to start reading from, counting from 0.
            limit: How many lines to read.
        """
        root = roots.get(skill_name)
        if root is None:
            known = ", ".join(sorted(roots)) or "none"
            return f"Error: no skill named {skill_name!r} has files. Skills with files: {known}"
        asked = (path if isinstance(path, str) else "").strip().lstrip("/")
        first, _, rest = asked.partition("/")
        prefix = ""
        if first in added.get(skill_name, {}):
            root, asked, prefix = added[skill_name][first], rest, f"{first}/"
        try:
            base = root.resolve()
            target = (base / (asked or ".")).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            return f"Error: {path!r} cannot be read: {exc}"
        if base != target and base not in target.parents:
            return f"Error: {path!r} is outside the {skill_name} skill."
        if isinstance(pattern, str) and pattern.strip():
            return _skill_search(base, target, pattern.strip(), prefix)
        if target.is_dir():
            extra = [f"{name}/" for name in sorted(added.get(skill_name, {}))] if not prefix else []
            return _skill_listing(base, target, prefix, extra if target == base else [])
        if not target.is_file():
            return (
                f"Error: the {skill_name} skill has no file {path!r}. List a folder with "
                f"skill_file(skill_name={skill_name!r}, path=<folder>)."
            )
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            return f"Error: {path!r} cannot be read: {exc}"
        count = limit if isinstance(limit, int) and 0 < limit <= SKILL_FILE_LINES else None
        return window(lines, offset, path, most=count or SKILL_FILE_LINES, chars=SKILL_FILE_CHARS)

    return tool(name="skill_file", read_only=True)(skill_file)


def _inside(base: Path, item: Path) -> bool:
    """Whether ``item`` is a visible file that really lives under ``base``.

    A link that leads out of the folder is not one of its files.
    """
    parts = item.relative_to(base).parts
    if any(part.startswith(".") or part == "__pycache__" for part in parts):
        return False
    try:
        return item.is_file() and base in item.resolve().parents
    except (OSError, RuntimeError):
        return False


def _skill_listing(base: Path, folder: Path, prefix: str, extra: list[str]) -> str:
    """What a folder of a skill holds: sub-folders first, then files."""
    try:
        entries = sorted(folder.iterdir())
    except OSError as exc:
        return f"Error: the folder cannot be listed: {exc}"
    folders = [
        f"{prefix}{item.relative_to(base).as_posix()}/"
        for item in entries
        if item.is_dir() and not item.name.startswith((".", "__pycache__"))
    ]
    files = [
        f"{prefix}{item.relative_to(base).as_posix()}" for item in entries if _inside(base, item)
    ]
    shown = [*extra, *folders, *files]
    if not shown:
        return "[the folder is empty]"
    more = len(shown) - SKILL_FILES_LISTED
    lines = shown[:SKILL_FILES_LISTED]
    if more > 0:
        lines.append(f"[{more} more; search the folder with pattern=...]")
    return "\n".join(lines)


def _skill_search(base: Path, target: Path, pattern: str, prefix: str = "") -> str:
    """The lines under ``target`` that contain ``pattern``: ``file:line: text``."""
    if not target.exists():
        return "Error: nothing at that path in the skill."
    files = [target] if target.is_file() else sorted(target.rglob("*"))
    wanted = pattern.casefold()
    hits: list[str] = []
    for item in files:
        if item.suffix.lower() not in SKILL_TEXT_SUFFIXES or not _inside(base, item):
            continue
        try:
            text = item.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if wanted not in text.casefold():
            continue
        name = prefix + item.relative_to(base).as_posix()
        for number, line in enumerate(text.splitlines()):
            if wanted in line.casefold():
                if len(hits) >= SKILL_SEARCH_HITS:
                    hits.append(
                        f"[more than {SKILL_SEARCH_HITS} lines match; narrow the text or folder]"
                    )
                    return "\n".join(hits)
                hits.append(f"{name}:{number}: {line.strip()[:SKILL_SEARCH_WIDTH]}")
    return "\n".join(hits) if hits else f"No line contains {pattern!r}."
