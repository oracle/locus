# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which function makes what: the table a request is sent through."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx

from locus_code.engine.media_wire.base import (
    CHAT_AUDIO,
    GOOGLE,
    OPENAI_IMAGES,
    OPENROUTER_IMAGES,
    OPENROUTER_VIDEOS,
    SPEECH,
    MediaError,
    Refused,
    Route,
)
from locus_code.engine.media_wire.calls import scrub
from locus_code.engine.media_wire.google import google_image, google_speech, google_video
from locus_code.engine.media_wire.pictures import openai_image, openrouter_image
from locus_code.engine.media_wire.sizes import Ask, Made
from locus_code.engine.media_wire.speech import chat_audio, speech
from locus_code.engine.media_wire.video import openrouter_video

Maker = Callable[[httpx.AsyncClient, Route, Ask], Awaitable[Made]]


IMAGE, SPEECH_KIND, VIDEO = "image", "speech", "video"


#: What each wire shape can make, and with which function.
MAKERS: dict[tuple[str, str], Maker] = {
    (OPENAI_IMAGES, IMAGE): openai_image,
    (OPENROUTER_IMAGES, IMAGE): openrouter_image,
    (SPEECH, SPEECH_KIND): speech,
    (CHAT_AUDIO, SPEECH_KIND): chat_audio,
    (OPENROUTER_VIDEOS, VIDEO): openrouter_video,
    (GOOGLE, IMAGE): google_image,
    (GOOGLE, SPEECH_KIND): google_speech,
    (GOOGLE, VIDEO): google_video,
}


async def make(client: httpx.AsyncClient, route: Route, kind: str, ask: Ask) -> Made:
    """Have ``route`` make one piece of ``kind``."""
    maker = MAKERS.get((route.way, kind))
    if maker is None:
        raise MediaError(f"{route.who} is not set up here to make {kind}")
    try:
        return await maker(client, route, ask)
    except Refused as exc:
        raise Refused(scrub(str(exc), route.key), exc.status, exc.said) from None
    except MediaError as exc:
        raise MediaError(scrub(str(exc), route.key)) from None
    except Exception as exc:
        # Whatever it was, its words are not passed on: a header is in some of them.
        raise MediaError(f"{route.who} could not be asked ({type(exc).__name__})") from None
