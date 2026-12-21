# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a prompt carries beside its words: files named in it, and pictures."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code.engine import (
    pictures,
)
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.session.common import (
    _relative,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

ATTACH_MAX_CHARS = 60_000
_TOO_MANY_PICTURES = f"a message carries at most {pictures.MAX_PER_MESSAGE} pictures"


async def _ingest(self: Session, blocks: list[dict[str, Any]]) -> tuple[str, list[str], list[str]]:
    """What a message holds: the person's text, what is attached, and notes on pictures.

    A mentioned file is read through the gate. A picture, pasted or
    mentioned, is attached for a model that can see it; for one that
    cannot, the person is told and so is the model. A picture that cannot
    be sent keeps its number, so the labels in the text still name the
    right ones.
    """
    texts: list[str] = []
    attachments: list[str] = []
    notes: list[str] = []
    refused: list[str] = []
    pasted = 0  # image blocks so far: the number in each one's label
    carried = 0  # pictures the message will take to the model
    unseen = 0  # pictures the model cannot be shown
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            texts.append(str(block.get("text", "")))
        elif kind == "file":
            path = str(block.get("path", ""))
            if not path:
                continue
            shown = _relative(path, self.cwd)
            texts.append(f"@{shown}")
            body = await self._read_attachment(shown)
            held = pictures.count(body)
            if held and carried + held > pictures.MAX_PER_MESSAGE:
                refused.append(f"{shown}: {_TOO_MANY_PICTURES}")
                body = pictures.shown(body)
                held = 0
            carried += held
            if pictures.is_picture_file(shown) and not self.sees_pictures:
                unseen += 1
            attachments.append(prompt_mod.attached_file(shown, body))
        elif kind == "embedded":
            name = str(block.get("name") or "attachment")
            body = str(block.get("text", ""))[:ATTACH_MAX_CHARS]
            attachments.append(prompt_mod.attached_file(name, body))
        elif kind == "image":
            pasted += 1
            name = pictures.label(pasted)
            if not self.sees_pictures:
                unseen += 1
                continue
            try:
                if carried >= pictures.MAX_PER_MESSAGE:
                    raise pictures.NotAPicture(_TOO_MANY_PICTURES)
                picture = pictures.decoded(str(block.get("data", "")))
            except pictures.NotAPicture as exc:
                refused.append(f"{name}: {exc}")
                notes.append(f"{name} could not be attached: {exc}.")
                continue
            carried += 1
            attachments.append(pictures.embedded(pasted, picture))
    text = " ".join(part for part in texts if part).strip()
    # A label the person did not place still belongs in what the log keeps.
    missing = [n for n in range(1, pasted + 1) if pictures.label(n) not in text]
    text = " ".join([text, *(pictures.label(n) for n in missing)]).strip()
    if unseen:
        what = "a picture" if unseen == 1 else f"{unseen} pictures"
        await self.host.notice(
            "warning",
            f"{self.meta.model} cannot see pictures",
            f"The message had {what}, not sent. /model lists the models; "
            "the ones marked vision can see pictures.",
        )
        notes.append(
            f"The user attached {what} to this message. This model cannot see pictures, "
            "so none was sent. Say so if the request depends on what a picture shows."
        )
    if refused:
        title = "A picture was not sent" if len(refused) == 1 else "Pictures were not sent"
        await self.host.notice("warning", title, "; ".join(refused) + ".")
    return text, attachments, notes


async def _read_attachment(self: Session, path: str) -> str:
    """A mentioned file, read with the agent's own ``read`` so the rules apply."""
    target = (self.cwd / path) if not os.path.isabs(path) else Path(path)
    if target.is_dir():
        try:
            reader = self.harness.tool("ls")
            return str(await reader.execute(path=path))[:ATTACH_MAX_CHARS]
        except Exception as exc:
            return f"(could not list {path}: {exc})"
    try:
        reader = self.harness.tool("read")
        body = str(await reader.execute(path=path))
    except Exception as exc:
        return f"(could not read {path}: {exc})"
    if pictures.count(body):
        return body  # a picture is whole or it is nothing; `read` bounds its size
    if len(body) > ATTACH_MAX_CHARS:
        body = body[:ATTACH_MAX_CHARS] + "\n[cut here: read the file for the rest]"
    return body
