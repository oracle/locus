# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a provider is sent to make a picture, a clip of speech or a video.

One function per wire shape, each over ``httpx``: the request a provider's
own reference describes, and what is read out of its answer. Nothing here
knows where a file is saved or which provider a session uses; that is
``media.py``.

The shapes were read from the providers' references on 2026-12-18:

- OpenAI: ``POST /images/generations`` and ``/images/edits`` (base64 in
  ``data[0].b64_json``), ``POST /audio/speech`` (the audio as the body), and
  speech from an audio chat model (``POST /chat/completions`` with
  ``modalities`` and ``audio``). Its Videos API was shut down on 2026-09-24.
- OpenRouter: ``POST /images``, ``POST /audio/speech`` (raw PCM unless a
  format is named, and which formats exist depends on the model), and video
  as a job: ``POST /videos``, then the ``polling_url`` until it has ended.
- Google Gemini: the Interactions API (``POST /interactions``) for all three,
  with the result in the ``steps`` of the answer; a video runs in the
  background and is polled.

A key travels in a header and never in an address, and it is sent only to
the provider's own site: its host, or a host under it. An address a
provider's answer names is followed without the key when it leads anywhere
else, and not at all when it is written as this machine or a private network
and the provider is not there itself.
"""

from locus_code.engine.media_wire.base import (
    CHAT_AUDIO,
    GOOGLE,
    GOOGLE_REVISION,
    MAX_REDIRECTS,
    OPENAI_IMAGES,
    OPENROUTER_IMAGES,
    OPENROUTER_VIDEOS,
    READ_ALOUD,
    SPEECH,
    WITHHELD,
    MediaError,
    Refused,
    Route,
)
from locus_code.engine.media_wire.calls import inward, same_site, scrub
from locus_code.engine.media_wire.dispatch import IMAGE, MAKERS, SPEECH_KIND, VIDEO, make
from locus_code.engine.media_wire.sizes import SIZE_HELP, Ask, Made, Shape, shape

__all__ = [
    "CHAT_AUDIO",
    "GOOGLE",
    "GOOGLE_REVISION",
    "IMAGE",
    "MAKERS",
    "MAX_REDIRECTS",
    "OPENAI_IMAGES",
    "OPENROUTER_IMAGES",
    "OPENROUTER_VIDEOS",
    "READ_ALOUD",
    "SIZE_HELP",
    "SPEECH",
    "SPEECH_KIND",
    "VIDEO",
    "WITHHELD",
    "Ask",
    "Made",
    "MediaError",
    "Refused",
    "Route",
    "Shape",
    "inward",
    "make",
    "same_site",
    "scrub",
    "shape",
]
