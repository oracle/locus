# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the session reports, put as protocol content: text, a tool call's fields, a
prompt's blocks, and an operating-system error as one line.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote, urlparse

from acp import schema as s

from locus_code.engine.views import (
    ToolView,
)


def _text(text: str) -> s.TextContentBlock:
    return s.TextContentBlock(type="text", text=text)


def _tool_meta(view: ToolView, **extra: Any) -> dict[str, Any]:
    locus: dict[str, Any] = {"tool": view.tool}
    if view.summary is not None:
        locus["summary"] = view.summary
    if view.parent_id is not None:
        locus["parentToolCallId"] = view.parent_id
    if view.agent is not None:
        locus["agent"] = view.agent
    if view.duration_ms is not None:
        locus["durationMs"] = round(view.duration_ms)
    if view.is_error:
        locus["isError"] = True
    if view.live:
        locus["live"] = True
    locus.update({k: v for k, v in extra.items() if v is not None})
    return {"locus": locus}


def _tool_content(view: ToolView) -> list[Any]:
    content: list[Any] = [
        s.FileEditToolCallContent(type="diff", path=d.path, old_text=d.old, new_text=d.new)
        for d in view.diffs
    ]
    if view.text:
        content.append(s.ContentToolCallContent(type="content", content=_text(view.text)))
    return content


def _locations(view: ToolView) -> list[s.ToolCallLocation]:
    return [s.ToolCallLocation(path=path) for path in view.locations]


def _block(block: Any) -> dict[str, Any] | None:
    """An ACP content block as the session's neutral prompt block."""
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": "text", "text": block.text}
    if kind == "resource_link":
        uri = str(block.uri)
        if uri.startswith("file://"):
            return {"type": "file", "path": unquote(urlparse(uri).path), "name": block.name}
        return {"type": "text", "text": uri}
    if kind == "resource":
        resource = block.resource
        text = getattr(resource, "text", None)
        if text is None:
            blob = getattr(resource, "blob", None)
            kind = str(getattr(resource, "mime_type", "") or "")
            if blob and kind.startswith("image/"):
                return {"type": "image", "data": blob}
            return None
        uri = str(getattr(resource, "uri", "") or "")
        name = unquote(urlparse(uri).path) if uri.startswith("file://") else uri
        return {"type": "embedded", "name": name or "attachment", "text": text}
    if kind == "image":
        # The type the sender names is not passed on: the bytes say what they are.
        return {"type": "image", "data": block.data}
    return None


def _os_error(exc: OSError) -> str:
    """An operating-system error as one line a person can act on."""
    where = f" ({exc.filename})" if exc.filename else ""
    return f"{exc.strerror or exc}{where}"
