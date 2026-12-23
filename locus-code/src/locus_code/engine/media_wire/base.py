# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a request for media is made of: the routes, the limits, and what comes back."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

#: The wire shapes.
OPENAI_IMAGES = "openai-images"


OPENROUTER_IMAGES = "openrouter-images"


SPEECH = "speech"


CHAT_AUDIO = "chat-audio"


OPENROUTER_VIDEOS = "openrouter-videos"


GOOGLE = "google-interactions"


GOOGLE_REVISION = "2026-05-20"


#: How long one request may take, in seconds.
IMAGE_SECONDS = 300.0


SPEECH_SECONDS = 180.0


SUBMIT_SECONDS = 120.0


POLL_SECONDS = 60.0


DOWNLOAD_SECONDS = 300.0


#: The pause between two looks at a running job: the first, and the longest.
POLL_FIRST = 3.0


POLL_MOST = 10.0


#: Nothing larger than this is taken from a provider.
MAX_BYTES = 300 * 1024 * 1024


MAX_REDIRECTS = 5


WITHHELD = "[key withheld]"


READ_ALOUD = (
    "Read the user's text aloud exactly as written, in the language it is written in. "
    "Add nothing, leave nothing out, and do not answer it."
)


#: Set by tests: how a pause is taken, and what time it is.
sleep = asyncio.sleep


clock = time.monotonic


Progress = Callable[[str], Awaitable[None]]


class MediaError(Exception):
    """Nothing was made; the message says why, in plain words and without a key."""


#: Words of a refusal that is about what was asked for, and not about who was asked.
_ABOUT_THE_REQUEST = re.compile(
    r"safety|moderat|content[ _-]?(?:polic|filter|manage)|usage[ _-]?polic|blocked|violat"
    r"|flagged|harmful|sensitive|inappropriate|responsible ai|not allowed|prohibited",
    re.IGNORECASE,
)


class Refused(MediaError):
    """The provider answered the request with an error status."""

    def __init__(self, text: str, status: int = 0, said: str = "") -> None:
        super().__init__(text)
        self.status = status
        #: The provider's own words, without the key.
        self.said = said

    @property
    def elsewhere(self) -> bool:
        """Whether the same request may go to somebody else.

        When this provider cannot serve it: the sign-in, the credit, the model
        or the region. Not when it turned down what was asked for, because
        another provider is not a way around that; and not when it failed on
        its side or ran out of time, because it may have made something.
        """
        if not 400 <= self.status < 500 or self.status == 408:
            return False
        return not _ABOUT_THE_REQUEST.search(self.said)


@dataclass(frozen=True)
class Route:
    """Where a request goes: one provider, one model, and the key for it."""

    #: The name the provider is signed in under: the prefix of ``label``.
    name: str
    way: str
    model: str
    key: str = field(repr=False)
    base_url: str
    #: The provider's own name, for messages.
    said: str = ""
    #: What signs a request where a key in a header does not: Oracle Cloud.
    auth: httpx.Auth | None = field(default=None, repr=False, compare=False)

    @property
    def label(self) -> str:
        return f"{self.name}:{self.model}"

    @property
    def who(self) -> str:
        return self.said or self.name
