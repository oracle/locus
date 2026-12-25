# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the OpenAI environment says about the account goes to OpenAI only.

The ``openai`` client reads ``OPENAI_ORG_ID``, ``OPENAI_PROJECT_ID`` and
``OPENAI_CUSTOM_HEADERS`` whenever it is built. Locus builds that client for
many endpoints that are not OpenAI's: every compatible provider, the OCI
transport, a gateway named with ``base_url=``. Those endpoints get none of
the three unless the caller passes the value explicitly.

Requests are answered by :mod:`respx`; nothing leaves the process, and every
identifier below is a made-up placeholder.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx


pytest.importorskip("openai")

from locus.core.messages import Message
from locus.models import get_model
from locus.models.native.openai import OpenAIModel
from locus.models.providers.oci import OCIChatCompletionsModel
from locus.rag.embeddings.openai import OpenAIEmbeddings


ORGANIZATION = "org-placeholder"
PROJECT = "proj-placeholder"
NOTE = "placeholder-note"
KEY = "placeholder-key"
GATEWAY = "https://gateway.example.com/v1"
OPENAI = "https://api.openai.com/v1"
OCI_ENDPOINT = "https://fake-oci.test/openai/v1"

_CHAT_REPLY: dict[str, Any] = {
    "id": "chat-1",
    "object": "chat.completion",
    "created": 0,
    "model": "some-model",
    "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}
_EMBEDDING_REPLY: dict[str, Any] = {
    "object": "list",
    "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}],
    "model": "some-model",
    "usage": {"prompt_tokens": 1, "total_tokens": 1},
}


class _NoopSigner:
    def do_request_sign(self, prepared: Any) -> None:
        return None


@pytest.fixture(autouse=True)
def openai_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """An environment set up for an OpenAI account, with no endpoint override."""
    monkeypatch.setenv("OPENAI_ORG_ID", ORGANIZATION)
    monkeypatch.setenv("OPENAI_PROJECT_ID", PROJECT)
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", f"X-Account-Note: {NOTE}")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)


async def _chat_headers(model: Any, base_url: str) -> httpx.Headers:
    """Headers of the one chat request ``model`` sends to ``base_url``."""
    with respx.mock:
        route = respx.post(f"{base_url}/chat/completions").mock(
            return_value=httpx.Response(200, json=_CHAT_REPLY)
        )
        await model.complete([Message.user("hi")])
    return route.calls.last.request.headers


async def _embedding_headers(embedder: OpenAIEmbeddings, base_url: str) -> httpx.Headers:
    """Headers of the one embeddings request ``embedder`` sends to ``base_url``."""
    with respx.mock:
        route = respx.post(f"{base_url}/embeddings").mock(
            return_value=httpx.Response(200, json=_EMBEDDING_REPLY)
        )
        await embedder.embed("hello")
    return route.calls.last.request.headers


def _assert_nothing_from_the_environment(headers: httpx.Headers) -> None:
    assert "openai-organization" not in headers
    assert "openai-project" not in headers
    assert "x-account-note" not in headers
    assert ORGANIZATION not in str(headers.raw)
    assert PROJECT not in str(headers.raw)
    assert NOTE not in str(headers.raw)


async def test_openai_itself_receives_the_organization_and_project() -> None:
    headers = await _chat_headers(OpenAIModel(api_key=KEY, max_retries=0), OPENAI)

    assert headers["openai-organization"] == ORGANIZATION
    assert headers["openai-project"] == PROJECT


async def test_a_compatible_endpoint_receives_nothing_from_the_environment() -> None:
    model = get_model("openai-compatible:some-model", base_url=GATEWAY, api_key=KEY, max_retries=0)

    _assert_nothing_from_the_environment(await _chat_headers(model, GATEWAY))


async def test_a_named_compatible_provider_receives_nothing_from_the_environment() -> None:
    model = get_model("groq:some-model", api_key=KEY, max_retries=0)

    headers = await _chat_headers(model, "https://api.groq.com/openai/v1")

    _assert_nothing_from_the_environment(headers)
    assert headers["authorization"] == f"Bearer {KEY}"


async def test_the_oci_transport_receives_nothing_from_the_environment() -> None:
    model = OCIChatCompletionsModel(
        model="openai.gpt-5.5",
        auth_type="instance_principal",
        compartment_id="ocid1.compartment.oc1..placeholder",
        base_url=OCI_ENDPOINT,
        max_retries=0,
    )
    object.__setattr__(model, "_build_signer", lambda: _NoopSigner())

    _assert_nothing_from_the_environment(await _chat_headers(model, OCI_ENDPOINT))


async def test_an_organization_passed_explicitly_is_sent_where_the_caller_points() -> None:
    model = OpenAIModel(api_key=KEY, base_url=GATEWAY, organization="org-explicit", max_retries=0)

    headers = await _chat_headers(model, GATEWAY)

    assert headers["openai-organization"] == "org-explicit"
    assert "openai-project" not in headers
    assert "x-account-note" not in headers


async def test_headers_passed_explicitly_are_sent_where_the_caller_points() -> None:
    model = OpenAIModel(
        api_key=KEY,
        base_url=GATEWAY,
        default_headers={"OpenAI-Project": "proj-explicit", "X-Account-Note": "explicit"},
        max_retries=0,
    )

    headers = await _chat_headers(model, GATEWAY)

    assert headers["openai-project"] == "proj-explicit"
    assert headers["x-account-note"] == "explicit"
    assert "openai-organization" not in headers


async def test_the_endpoint_the_environment_names_is_the_accounts_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``OPENAI_BASE_URL`` and the other ``OPENAI_*`` values describe one setup."""
    proxy = "https://proxy.example.com/v1"
    monkeypatch.setenv("OPENAI_BASE_URL", proxy)

    headers = await _chat_headers(OpenAIModel(api_key=KEY, max_retries=0), proxy)

    assert headers["openai-organization"] == ORGANIZATION
    assert headers["openai-project"] == PROJECT


async def test_embeddings_follow_the_same_rule() -> None:
    at_openai = await _embedding_headers(OpenAIEmbeddings(api_key=KEY), OPENAI)
    elsewhere = await _embedding_headers(OpenAIEmbeddings(api_key=KEY, base_url=GATEWAY), GATEWAY)

    assert at_openai["openai-organization"] == ORGANIZATION
    assert at_openai["openai-project"] == PROJECT
    _assert_nothing_from_the_environment(elsewhere)


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        (None, True),
        ("https://api.openai.com/v1", True),
        ("https://eu.api.openai.com/v1", True),
        ("https://gateway.example.com/v1", False),
        ("https://api.openai.com.example.com/v1", False),
        ("https://example.com/api.openai.com/v1", False),
        ("http://localhost:8000/v1", False),
        ("not a url", False),
    ],
)
def test_which_endpoint_is_the_accounts(base_url: str | None, expected: bool) -> None:
    from locus.models._openai_environment import is_account_endpoint

    assert is_account_endpoint(base_url) is expected


def test_the_endpoint_named_by_the_environment_counts_when_passed_explicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from locus.models._openai_environment import is_account_endpoint

    monkeypatch.setenv("OPENAI_BASE_URL", "https://proxy.example.com/v1/")

    assert is_account_endpoint("https://proxy.example.com/v1")
    assert not is_account_endpoint("https://other.example.com/v1")
