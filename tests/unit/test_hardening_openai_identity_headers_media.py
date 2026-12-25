# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The image and speech providers follow the rule of the model clients.

What the OpenAI environment says about the account (``OPENAI_ORG_ID``,
``OPENAI_PROJECT_ID``, ``OPENAI_CUSTOM_HEADERS``) goes to OpenAI's own
endpoint, and to no other endpoint named with ``base_url=``.

Requests are answered by :mod:`respx`; nothing leaves the process, and every
identifier below is a made-up placeholder.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx


pytest.importorskip("openai")

from locus.providers.image import OpenAIImageProvider
from locus.providers.speech import OpenAISpeechProvider


ORGANIZATION = "org-placeholder"
PROJECT = "proj-placeholder"
NOTE = "placeholder-note"
KEY = "placeholder-key"
GATEWAY = "https://gateway.example.com/v1"
OPENAI = "https://api.openai.com/v1"

ACCOUNT_HEADERS = ("openai-organization", "openai-project", "x-account-note")

_IMAGE_REPLY: dict[str, Any] = {"created": 0, "data": [{"url": "https://images.example.com/1"}]}


@pytest.fixture(autouse=True)
def openai_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment set up for an OpenAI account, with no endpoint override."""
    monkeypatch.setenv("OPENAI_ORG_ID", ORGANIZATION)
    monkeypatch.setenv("OPENAI_PROJECT_ID", PROJECT)
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", f"X-Account-Note: {NOTE}")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)


async def _image_headers(base_url: str | None) -> httpx.Headers:
    """The headers of the one request an image generation sends."""
    with respx.mock(assert_all_called=True) as router:
        route = router.post(f"{base_url or OPENAI}/images/generations").mock(
            return_value=httpx.Response(200, json=_IMAGE_REPLY)
        )
        provider = OpenAIImageProvider(api_key=KEY, base_url=base_url)
        await provider.generate("a lighthouse")
        return route.calls.last.request.headers


async def _speech_headers(base_url: str | None) -> httpx.Headers:
    """The headers of the one request a speech synthesis sends."""
    with respx.mock(assert_all_called=True) as router:
        route = router.post(f"{base_url or OPENAI}/audio/speech").mock(
            return_value=httpx.Response(200, content=b"audio")
        )
        provider = OpenAISpeechProvider(api_key=KEY, base_url=base_url)
        await provider.speak("hello")
        return route.calls.last.request.headers


@pytest.mark.parametrize("sent", [_image_headers, _speech_headers])
async def test_another_endpoint_receives_nothing_from_the_environment(sent: Any) -> None:
    headers = await sent(GATEWAY)
    for name in ACCOUNT_HEADERS:
        assert name not in headers, name
    assert headers["authorization"] == f"Bearer {KEY}", "the key the caller passed still goes"


@pytest.mark.parametrize("sent", [_image_headers, _speech_headers])
async def test_the_account_s_own_endpoint_still_receives_them(sent: Any) -> None:
    headers = await sent(None)
    assert headers["openai-organization"] == ORGANIZATION
    assert headers["openai-project"] == PROJECT
    assert headers["x-account-note"] == NOTE
