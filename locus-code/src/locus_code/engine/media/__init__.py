# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Pictures, speech and video the agent has made for it.

``generate_image``, ``generate_speech`` and ``generate_video`` send a
description to a provider the person is signed in to and save what comes
back as a file in the project. A language model does not make these itself:
each kind is made by a media model, and which one is a setting::

    "media": {
      "image": "openai:gpt-image-2.5-flare",
      "speech": "openrouter:google/gemini-3.8-flash-tts",
      "video": "openrouter"
    }

A value is the name a provider is signed in under, then a model; with the
name alone the provider's usual model is used. A kind that is not set goes
to the first provider signed in that can make it. A kind nobody can make
has no tool, and :func:`available` says what to sign in to.

A file is saved inside the project, under ``generated/`` unless a path is
named, and never over an existing file: the name gets a number instead. Its
ending is the type that was actually returned, whatever was asked for.

The provider bills the person's account for each call, a video the most.
This module never reads the stored sign-ins: it is handed ``key_for``, which
answers for one provider name with its key and address.

Models and addresses were checked on 2026-12-18:

- OpenAI: https://developers.openai.com/api/docs/guides/image-generation,
  https://developers.openai.com/api/docs/guides/audio-chat-completions and
  https://developers.openai.com/api/docs/deprecations (the speech models of
  ``/audio/speech`` end on 2027-01-06, so speech uses ``gpt-audio-1.5``; the
  Videos API ended on 2026-09-24, so there is no video from OpenAI).
- Google Gemini: https://ai.google.dev/gemini-api/docs/image-generation,
  https://ai.google.dev/gemini-api/docs/speech-generation and
  https://ai.google.dev/gemini-api/docs/omni (Veo in the Gemini API ended on
  2026-10-22; video is Gemini Omni Flash).
- OpenRouter: https://openrouter.ai/docs/openapi/openapi.yaml
"""

from locus_code.engine.media.base import (
    IMAGE,
    MAX_PROMPT_CHARS,
    MOST_SECONDS,
    ORDER,
    PROVIDERS,
    SPEECH,
    TOOLS,
    VIDEO,
    VIDEO_SECONDS,
    KeyFor,
    Signed,
)
from locus_code.engine.media.choice import available, choices, choose, missing, routes
from locus_code.engine.media.files import (
    _MP4,
    SLUG_CHARS,
    facts,
    finish,
    kind_of,
    mp4_facts,
    pcm_to_wav,
    picture_size,
    saved_path,
    slug,
    wav_seconds,
)
from locus_code.engine.media.toolset import make_tools

__all__ = [
    "IMAGE",
    "MAX_PROMPT_CHARS",
    "MOST_SECONDS",
    "ORDER",
    "PROVIDERS",
    "SLUG_CHARS",
    "SPEECH",
    "TOOLS",
    "VIDEO",
    "VIDEO_SECONDS",
    "_MP4",
    "KeyFor",
    "Signed",
    "available",
    "choices",
    "choose",
    "facts",
    "finish",
    "kind_of",
    "make_tools",
    "missing",
    "mp4_facts",
    "pcm_to_wav",
    "picture_size",
    "routes",
    "saved_path",
    "slug",
    "wav_seconds",
]
