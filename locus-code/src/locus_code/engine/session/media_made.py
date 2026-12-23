# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools that make pictures, speech and video, and the record of what they made."""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any

from locus.tools.decorator import Tool

from locus_code.engine import ledger as ledger_mod
from locus_code.engine import (
    media,
    mediasign,
    render,
)
from locus_code.engine.permissions import (
    KIND_MEDIA,
)
from locus_code.engine.session.common import _error_text

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


def _media_tools(self: Session) -> list[Tool]:
    """``generate_image`` and its kin, for the kinds somebody signed in can make."""
    if self.settings.media.get("enabled") is False:
        return []
    try:
        made = media.make_tools(
            lambda: self.cwd,
            mediasign.key_for(lambda: self.settings),
            lambda: self.settings.media,
            progress=self._media_progress,
            transport=self._media_transport,
        )
    except Exception as exc:
        self.problems.append(f"media: the tools could not be made: {_error_text(exc)}")
        return []
    return [
        self.gate.guard(
            self._recorded(tool),
            kind=KIND_MEDIA,
            asset=lambda arguments: str(arguments.get("path") or "generated/"),
        )
        for tool in made
    ]


def _recorded(self: Session, tool: Tool) -> Tool:
    """``tool``, with the file it saves recorded as something the session produced."""
    inner = tool.fn

    async def generate(**arguments: Any) -> Any:
        result = await inner(**arguments)
        saved = media.saved_path(str(result))
        if saved is not None:
            about = str(arguments.get("prompt") or arguments.get("text") or "")
            self.ledger.artifact(
                ledger_mod.Artifact(
                    path=saved,
                    title=render.display_name(tool.name) + ": " + " ".join(about.split())[:80],
                )
            )
        return result

    vars(generate)["__signature__"] = inspect.signature(inner)
    generate.__name__ = getattr(inner, "__name__", tool.name)
    generate.__doc__ = getattr(inner, "__doc__", None)
    return tool.model_copy(update={"fn": generate})


async def _media_progress(self: Session, call_id: str, text: str) -> None:
    """Show what a long media job is doing on the row of its call."""
    turn = self._turn
    view = turn.views.get(call_id) if turn is not None else None
    if view is None or view.status not in ("pending", "in_progress"):
        return
    view.summary = " ".join(str(text).split())[:80]
    await self.host.tool(view, started=False)
