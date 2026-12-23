# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The three kinds of media, their tools and limits, and the providers that make them."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

from locus_code.engine import media_wire as wire

if TYPE_CHECKING:
    pass


IMAGE, SPEECH, VIDEO = wire.IMAGE, wire.SPEECH_KIND, wire.VIDEO


KINDS = (IMAGE, SPEECH, VIDEO)


#: The tool of each kind.
NAMES = {IMAGE: "generate_image", SPEECH: "generate_speech", VIDEO: "generate_video"}


TOOLS = tuple(NAMES.values())


#: What a kind is called in a sentence, and one piece of it.
_CALLED = {IMAGE: "pictures", SPEECH: "speech", VIDEO: "video"}


_ONE = {IMAGE: "a picture", SPEECH: "speech", VIDEO: "a video"}


#: The folder a file goes to when no path is named.
FOLDER = "generated"


SETTING = "media"


#: The length of a video when none is named, in seconds.
VIDEO_SECONDS = 5


MOST_SECONDS = 60


#: The longest a video is waited for, in seconds.
VIDEO_WAIT = 900.0


MAX_REFERENCES = 4


MAX_REFERENCE_BYTES = 20 * 1024 * 1024


MAX_PROMPT_CHARS = 8_000


MAX_SPEECH_CHARS = 20_000


#: The day the table below was checked against the providers' references.
CHECKED = "2026-12-18"


@dataclass(frozen=True)
class Offer:
    """How one provider makes one kind: the wire shape and its usual model."""

    way: str
    model: str


@dataclass(frozen=True)
class Provider:
    label: str
    base_url: str
    offers: Mapping[str, Offer]


#: The providers that make media, by the name they are signed in under.
PROVIDERS: dict[str, Provider] = {
    # Its address has the region in it, so the sign-in names it; requests are
    # signed, not sent with a key.
    "oci": Provider(
        "OCI Generative AI",
        "",
        {
            IMAGE: Offer(wire.OPENAI_IMAGES, "openai.gpt-image-1.5"),
            SPEECH: Offer(wire.SPEECH, "openai.gpt-4o-mini-tts"),
        },
    ),
    "openai": Provider(
        "OpenAI",
        "https://api.openai.com/v1",
        {
            IMAGE: Offer(wire.OPENAI_IMAGES, "gpt-image-2.5-flare"),
            SPEECH: Offer(wire.CHAT_AUDIO, "gpt-audio-1.5"),
        },
    ),
    "gemini": Provider(
        "Google Gemini",
        "https://generativelanguage.googleapis.com/v1beta",
        {
            IMAGE: Offer(wire.GOOGLE, "gemini-3.1-flash-image"),
            SPEECH: Offer(wire.GOOGLE, "gemini-3.8-flash-tts"),
            VIDEO: Offer(wire.GOOGLE, "gemini-omni-1.2-flash"),
        },
    ),
    "openrouter": Provider(
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        {
            IMAGE: Offer(wire.OPENROUTER_IMAGES, "google/gemini-3.1-flash-image"),
            SPEECH: Offer(wire.SPEECH, "google/gemini-3.8-flash-tts"),
            VIDEO: Offer(wire.OPENROUTER_VIDEOS, "google/gemini-omni-1.2-flash"),
        },
    ),
}


#: Who is tried first for a kind that is not set.
ORDER = ("oci", "openai", "gemini", "openrouter")


#: Any other endpoint that speaks the OpenAI API: the standard paths, and a
#: model that has to be named, because there is no usual one.
COMPATIBLE = {IMAGE: wire.OPENAI_IMAGES, SPEECH: wire.SPEECH}


_HOSTS = (
    ("oraclecloud.com", "oci"),
    ("api.openai.com", "openai"),
    ("openrouter.ai", "openrouter"),
    ("generativelanguage.googleapis.com", "gemini"),
)


@dataclass(frozen=True)
class Signed:
    """What a request to a signed-in provider needs."""

    key: str = field(default="", repr=False)
    #: Empty for the provider's usual address.
    base_url: str = ""
    #: What signs a request where a key in a header does not: Oracle Cloud.
    auth: httpx.Auth | None = field(default=None, repr=False)


#: ``key_for(name)``: what the provider signed in under ``name`` needs, as a
#: :class:`Signed` or as a key and an address, or ``None`` when nobody is.
KeyFor = Callable[[str], "Signed | tuple[str, str] | None"]


Settings = Mapping[str, Any] | Callable[[], Mapping[str, Any]] | None


#: ``progress(call_id, text)``: what a long job is doing, for the tool's view.
Progress = Callable[[str, str], Awaitable[None]]
