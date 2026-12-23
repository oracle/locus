# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session as a Markdown document: ``/export``.

The source is the transcript, the record of what the person saw: their
messages, the agent's replies, each tool call with its one-line result, the
file changes as diffs, and the notices. It is a document to read or send, not
a file a session can be reopened from.
"""

from __future__ import annotations

import difflib
import re
from datetime import datetime
from pathlib import Path
from typing import Any

#: The most of one tool's output an export carries.
OUTPUT_CHARS = 4_000
#: The most lines of one file change an export carries.
DIFF_LINES = 200

_UNSAFE = re.compile(r"[^A-Za-z0-9]+")


def default_name(title: str, when: datetime | None = None) -> str:
    """The file an export is written to when the person names none."""
    stamp = (when or datetime.now()).strftime("%Y%m%d-%H%M")
    slug = _UNSAFE.sub("-", title).strip("-").lower()[:40].rstrip("-")
    return f"locus-code-{stamp}{'-' + slug if slug else ''}.md"


def free_path(path: Path) -> Path:
    """``path``, or the first numbered variant of it that does not exist yet."""
    if not path.exists():
        return path
    for number in range(2, 1000):
        candidate = path.with_name(f"{path.stem}-{number}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path


def _fence(text: str) -> str:
    """A code fence longer than any run of backticks in ``text``."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _block(text: str, language: str = "") -> str:
    fence = _fence(text)
    return f"{fence}{language}\n{text}\n{fence}"


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n… ({len(text) - limit:,} more characters)"


def _diff(change: dict[str, Any]) -> str:
    old = change.get("old")
    new = str(change.get("new") or "")
    path = str(change.get("path") or "")
    lines = list(
        difflib.unified_diff(
            (old or "").splitlines(),
            new.splitlines(),
            fromfile=path if old is not None else "/dev/null",
            tofile=path,
            lineterm="",
        )
    )
    if len(lines) > DIFF_LINES:
        lines = [*lines[:DIFF_LINES], f"… ({len(lines) - DIFF_LINES:,} more lines)"]
    return "\n".join(lines)


def _tool(view: dict[str, Any]) -> list[str]:
    title = str(view.get("title") or view.get("tool") or "Tool")
    summary = str(view.get("summary") or "").strip()
    indent = "  " if view.get("parent_id") else ""
    out = [f"{indent}- **{title}**" + (f": {summary}" if summary else "")]
    for change in view.get("diffs") or []:
        if isinstance(change, dict):
            body = _diff(change)
            if body:
                out += ["", _block(body, "diff"), ""]
    text = view.get("text")
    if isinstance(text, str) and text.strip():
        out += ["", _block(_cut(text.strip("\n"), OUTPUT_CHARS)), ""]
    return out


def to_markdown(
    entries: list[dict[str, Any]], *, title: str, facts: dict[str, str], produced: str = ""
) -> str:
    """The transcript ``entries`` as one Markdown document.

    ``produced`` is the listing of what the session recorded for the person
    to take away: it closes the document.
    """
    lines = [f"# {title or 'Locus Code session'}", ""]
    lines += [f"- {name}: {value}" for name, value in facts.items() if value]
    lines.append("")
    in_tools = False
    for entry in entries:
        kind = entry.get("kind")
        if kind == "tool":
            view = entry.get("view")
            if isinstance(view, dict):
                lines += _tool(view)
                in_tools = True
            continue
        if in_tools:
            lines.append("")
            in_tools = False
        text = str(entry.get("text") or "").strip()
        if kind == "user" and entry.get("woke"):
            # A turn nobody typed: what started it, then its prompt if it had one.
            lines += [f"> {entry['woke']}", ""]
            if text:
                lines += ["## Scheduled prompt", "", text, ""]
        elif kind == "user" and text:
            lines += ["## You", "", text, ""]
        elif kind == "assistant" and text:
            lines += ["## Locus Code", "", text, ""]
        elif kind == "plan":
            items = [i for i in entry.get("items") or [] if isinstance(i, dict)]
            marks = {"completed": "x", "in_progress": "~"}
            lines += [
                f"- [{marks.get(str(i.get('status')), ' ')}] {i.get('content', '')}" for i in items
            ]
            lines.append("")
        elif kind == "notice":
            head = str(entry.get("title") or "").strip()
            lines += [f"> {head}" + (f": {text}" if text else ""), ""]
    if produced.strip():
        lines += ["## Produced", "", _block(produced.strip("\n")), ""]
    return "\n".join(lines).rstrip() + "\n"
