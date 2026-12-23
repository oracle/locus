# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What signing in is made of: the limits, the models offered, and the questions put to the
person.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from locus_code.engine.connections import (
    Connection,
)

CHECK_SECONDS = 15.0


#: The browser sign-in waits this long for the person.
SIGN_IN_SECONDS = 300.0


KEY_TRIES = 3


#: Model ids kept from what an endpoint lists.
MAX_MODELS = 200


#: Offered when a model is picked; any other id can be typed.
OFFERED_MODELS = 4


OCI_REGIONS = ("us-chicago-1", "us-ashburn-1", "us-phoenix-1", "eu-frankfurt-1", "uk-london-1")


OCI_MODELS = (
    "openai.gpt-oss-120b",
    "google.gemini-2.5-pro",
    "xai.grok-4.7",
    "meta.llama-4-maverick-17b-128e-instruct-fp8",
)


_NEW_SIGN_IN = "\x00new"


_NO_KEY = "\x00none"


#: A well-known family first, so the handful offered is not five of one vendor.
_FAMILIES = ("claude", "gpt", "gemini", "codex", "llama", "grok")


#: Models that are listed beside the chat models and cannot hold a session.
_NOT_CHAT = (
    "embed", "moderation", "whisper", "tts", "image", "dall-e", "audio", "realtime",
    "transcribe", "rerank", "guard", "banana", "sora", "video", "speech",
)  # fmt: skip


@dataclass(frozen=True)
class Option:
    label: str
    description: str = ""
    #: What choosing it returns; the label when empty.
    value: str = ""


class Prompter(Protocol):
    """How the sign-in asks the person. ``None`` from a question means they left."""

    async def choose(self, question: str, options: list[Option], *, header: str = "") -> str | None:
        """One of ``options`` (its value), or what the person typed instead."""

    async def text(
        self,
        question: str,
        *,
        header: str = "",
        secret: bool = False,
        options: list[Option] | None = None,
    ) -> str | None:
        """What the person typed. With ``secret`` it is not echoed and not kept."""

    async def say(self, text: str, *, problem: bool = False) -> None: ...


@dataclass(frozen=True)
class Outcome:
    """How a sign-in ended."""

    connection: Connection | None
    message: str

    @property
    def model(self) -> str:
        return self.connection.start_model() if self.connection is not None else ""


@dataclass(frozen=True)
class Checked:
    """What trying a key against its provider showed."""

    #: ``True`` accepted, ``False`` rejected, ``None`` could not be tried.
    ok: bool | None
    detail: str = ""
    models: tuple[str, ...] = ()


CANCELLED = Outcome(None, "Sign-in cancelled. Nothing was stored.")
