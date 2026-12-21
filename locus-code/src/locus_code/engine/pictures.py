# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures in a conversation.

A person pastes a picture into the prompt, or mentions a picture file, and a
model that can see pictures gets it. A picture travels inside the message text,
embedded the way the SDK embeds a screenshot in a tool result
(:func:`locus.core.media.encode_image`); each provider adapter then sends it in
its own wire format. Nothing here decides whether a model can see: that is the
model's capability profile, and the session asks it.

What a person is shown, and what the session log keeps, never holds the bytes
of a picture: :func:`shown` replaces each one with a short placeholder.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from typing import Any

from locus.core import media

#: The largest picture sent to a model. It is the strictest provider's limit
#: for one image, and an image past it fails the whole request.
MAX_BYTES = 5_000_000

#: How many pictures one message may carry.
MAX_PER_MESSAGE = 10

#: The picture files a mention or the ``read`` tool sends as a picture.
SUFFIXES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

#: What stands for a picture wherever text is shown to a person.
PLACEHOLDER = "[picture]"

#: What stands for a picture taken out of a conversation, where the model reads it.
REMOVED = "[picture removed: the model in use could not see pictures]"

_LABEL = re.compile(r"\[Image #\d+\]")


class NotAPicture(ValueError):
    """The data offered as a picture cannot be sent as one; the message says why."""


@dataclass(frozen=True)
class Picture:
    """One picture, checked and ready to embed."""

    media_type: str
    data: bytes

    @property
    def size(self) -> int:
        return len(self.data)


def kind_of(data: bytes) -> str | None:
    """The media type the bytes themselves declare, or ``None`` for anything else.

    The type a sender names is not trusted: a mislabelled picture, or a file
    that is no picture at all, fails the model request it rides in.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def checked(data: bytes) -> Picture:
    """``data`` as a picture, or :class:`NotAPicture` saying what is wrong with it."""
    if not data:
        raise NotAPicture("it is empty")
    if len(data) > MAX_BYTES:
        raise NotAPicture(
            f"it is {len(data):,} bytes, over the {MAX_BYTES:,}-byte limit for one picture. "
            "A smaller copy would work"
        )
    kind = kind_of(data)
    if kind is None:
        raise NotAPicture("it is not a PNG, JPEG, GIF or WebP picture")
    return Picture(media_type=kind, data=data)


def decoded(text: str) -> Picture:
    """A picture from its base64 text, as it arrives on the wire."""
    packed = "".join(str(text).split())
    # Refused by length before it is decoded: the limit is on memory too.
    if len(packed) > MAX_BYTES * 4 // 3 + 4:
        raise NotAPicture(
            f"it is over the {MAX_BYTES:,}-byte limit for one picture. A smaller copy would work"
        )
    try:
        data = base64.b64decode(packed, validate=True)
    except (binascii.Error, ValueError):
        raise NotAPicture("its data is not valid base64") from None
    return checked(data)


def label(number: int) -> str:
    """How a message names its ``number``-th picture."""
    return f"[Image #{number}]"


def without_labels(text: str) -> str:
    """``text`` with the picture labels taken out: what the person actually wrote."""
    return _LABEL.sub("", text)


def embedded(number: int, picture: Picture) -> str:
    """The part of a prompt that carries one pasted picture, under its label."""
    return label(number) + media.encode_image(picture.data, picture.media_type)


def is_picture_file(path: str) -> bool:
    """Whether ``path`` names a file that is sent as a picture."""
    dot = path.rfind(".")
    return dot >= 0 and path[dot:].lower() in SUFFIXES


def count(text: str | None) -> int:
    """How many pictures ``text`` carries."""
    return len(media.images(text))


def shown(text: str) -> str:
    """``text`` as a person may see it: each picture replaced by a placeholder."""
    return media.strip_images(text, PLACEHOLDER)


def removed(text: str) -> str:
    """``text`` with each picture replaced by a note that it is no longer there."""
    return media.strip_images(text, REMOVED)


def summary(text: str) -> str | None:
    """One line for a tool result that is a picture, or ``None`` when it holds none."""
    found = media.images(text)
    if not found:
        return None
    size = sum(len(part.data) * 3 // 4 - part.data[-2:].count("=") for part in found)
    kinds = sorted({part.media_type.removeprefix("image/").upper() for part in found})
    what = "Picture" if len(found) == 1 else f"{len(found)} pictures"
    return f"{what} · {'/'.join(kinds)} · {size:,} bytes"


def _parts(text: str) -> list[dict[str, Any]]:
    """``text`` as Responses content parts: its words and its pictures, in order."""
    return [
        {"type": "input_text", "text": part}
        if isinstance(part, str)
        else {"type": "input_image", "image_url": part.data_url}
        for part in media.split_content(text)
    ]


def in_responses_body(body: dict[str, Any]) -> dict[str, Any]:
    """A Responses request body with its embedded pictures sent as pictures.

    A person's message becomes text and image parts. A tool result does too,
    for the latest few that hold a picture; an older one keeps its words and a
    placeholder, as the SDK's other adapters do. A body with no embedded
    picture comes back unchanged.
    """
    items = body.get("input")
    if not isinstance(items, list):
        return body
    results = [
        index
        for index, item in enumerate(items)
        if isinstance(item, dict)
        and item.get("type") == "function_call_output"
        and isinstance(item.get("output"), str)
        and media.has_images(item["output"])
    ]
    recent = set(results[-media.RECENT_IMAGE_RESULTS :])
    for index in results:
        text = items[index]["output"]
        items[index]["output"] = (
            _parts(text)
            if index in recent
            else media.strip_images(text, media.EARLIER_IMAGE_OMITTED)
        )
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if item.get("role") != "user" or not isinstance(content, list):
            continue
        parts: list[Any] = []
        for part in content:
            text = part.get("text") if isinstance(part, dict) else None
            if (
                isinstance(text, str)
                and part.get("type") == "input_text"
                and media.has_images(text)
            ):
                parts.extend(_parts(text))
            else:
                parts.append(part)
        item["content"] = parts
    return body


def tokens(text: str, chars_per_token: int = 4) -> int:
    """A rough token count of ``text``: its words, plus what each picture costs."""
    return media.text_length(text) // chars_per_token + media.IMAGE_TOKEN_ESTIMATE * count(text)


__all__ = [
    "MAX_BYTES",
    "MAX_PER_MESSAGE",
    "PLACEHOLDER",
    "REMOVED",
    "SUFFIXES",
    "NotAPicture",
    "Picture",
    "checked",
    "count",
    "decoded",
    "embedded",
    "in_responses_body",
    "is_picture_file",
    "kind_of",
    "label",
    "removed",
    "shown",
    "summary",
    "tokens",
    "without_labels",
]
