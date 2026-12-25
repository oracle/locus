# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``repr()`` and ``str()`` of a model or a vector store show no credential.

A configuration object reaches logs, tracebacks and debugger output without
anyone deciding that it should. What it prints of itself therefore leaves
out every key, token, password, header value and the ``user:password@`` part
of an address, while the object itself still holds them for the client.

Every credential in this file is a made-up placeholder.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from locus.models import get_model
from locus.models.native.anthropic import AnthropicConfig, AnthropicModel
from locus.models.native.openai import OpenAIConfig, OpenAIModel
from locus.models.providers.oci.openai_compat import OCIChatCompletionsConfig
from locus.rag.embeddings.openai import OpenAIEmbeddingsConfig
from locus.rag.stores.heatwave import HeatWaveVectorConfig
from locus.rag.stores.milvus import MilvusVectorStore
from locus.rag.stores.opensearch import OpenSearchVectorConfig, OpenSearchVectorStore
from locus.rag.stores.pgvector import PgVectorConfig, PgVectorStore
from locus.rag.stores.weaviate import WeaviateVectorStore


PLACEHOLDER = "placeholder-not-a-credential"
ADDRESS = f"https://someone:{PLACEHOLDER}@db.example.com:9200/path?api_key={PLACEHOLDER}"

_BUILDERS: dict[str, Callable[[], Any]] = {
    "openai config, key": lambda: OpenAIConfig(api_key=PLACEHOLDER),
    "openai config, header value": lambda: OpenAIConfig(
        default_headers={"Authorization": f"Bearer {PLACEHOLDER}"}
    ),
    "openai config, address": lambda: OpenAIConfig(base_url=ADDRESS),
    "openai config, extra setting": lambda: OpenAIConfig(gateway_token=PLACEHOLDER),
    "openai model": lambda: OpenAIModel(api_key=PLACEHOLDER),
    "anthropic config, key": lambda: AnthropicConfig(api_key=PLACEHOLDER),
    "anthropic config, token": lambda: AnthropicConfig(auth_token=PLACEHOLDER),
    "anthropic config, header value": lambda: AnthropicConfig(
        default_headers={"x-api-key": PLACEHOLDER}
    ),
    "anthropic model": lambda: AnthropicModel(api_key=PLACEHOLDER),
    "compatible endpoint": lambda: get_model(
        "openai-compatible:some-model",
        base_url="https://gateway.example.com/v1",
        api_key=PLACEHOLDER,
    ),
    "named compatible provider": lambda: get_model("groq:some-model", api_key=PLACEHOLDER),
    "oci chat-completions config": lambda: OCIChatCompletionsConfig(
        api_key=PLACEHOLDER, default_headers={"x-extra": PLACEHOLDER}
    ),
    "openai embeddings config": lambda: OpenAIEmbeddingsConfig(api_key=PLACEHOLDER),
    "opensearch config, password": lambda: OpenSearchVectorConfig(http_auth=("admin", PLACEHOLDER)),
    "opensearch config, address": lambda: OpenSearchVectorConfig(hosts=[ADDRESS]),
    "opensearch store, password": lambda: OpenSearchVectorStore(
        hosts=["https://search.example.com:9200"], http_auth=("admin", PLACEHOLDER)
    ),
    "opensearch store, address": lambda: OpenSearchVectorStore(hosts=[ADDRESS]),
    "milvus store, address": lambda: MilvusVectorStore(uri=ADDRESS, _client=object()),
    "weaviate store, address": lambda: WeaviateVectorStore(cluster_url=ADDRESS, _client=object()),
    "pgvector config, address": lambda: PgVectorConfig(
        dsn=f"postgresql://app:{PLACEHOLDER}@db.example.com/kb"
    ),
    "pgvector store, address": lambda: PgVectorStore(
        dsn=f"postgresql://app:{PLACEHOLDER}@db.example.com/kb"
    ),
    "heatwave config, address": lambda: HeatWaveVectorConfig(
        dsn=f"mysql://app:{PLACEHOLDER}@db.example.com/kb"
    ),
    "heatwave config, driver arguments": lambda: HeatWaveVectorConfig(
        connect_args={"password": PLACEHOLDER}
    ),
}


@pytest.mark.parametrize("label", sorted(_BUILDERS))
def test_no_credential_is_printed(label: str) -> None:
    subject = _BUILDERS[label]()

    assert PLACEHOLDER not in repr(subject)
    assert PLACEHOLDER not in str(subject)
    assert PLACEHOLDER not in f"{subject}"


def test_the_object_still_holds_what_the_client_needs() -> None:
    config = OpenAIConfig(
        api_key=PLACEHOLDER, default_headers={"Authorization": f"Bearer {PLACEHOLDER}"}
    )
    anthropic = AnthropicConfig(api_key=PLACEHOLDER, auth_token=PLACEHOLDER)
    search = OpenSearchVectorConfig(http_auth=("admin", PLACEHOLDER))

    assert config.api_key == PLACEHOLDER
    assert config.default_headers == {"Authorization": f"Bearer {PLACEHOLDER}"}
    assert (anthropic.api_key, anthropic.auth_token) == (PLACEHOLDER, PLACEHOLDER)
    assert search.http_auth == ("admin", PLACEHOLDER)


def test_a_set_credential_shows_as_masked_and_an_unset_one_as_unset() -> None:
    assert "api_key='***'" in repr(OpenAIConfig(api_key=PLACEHOLDER))
    assert "api_key=None" in repr(OpenAIConfig())
    assert "auth_token='***'" in repr(AnthropicConfig(auth_token=PLACEHOLDER))
    assert "http_auth='***'" in repr(OpenSearchVectorConfig(http_auth=("admin", PLACEHOLDER)))


def test_ordinary_settings_stay_readable() -> None:
    shown = repr(
        OpenAIConfig(
            model="some-model",
            api_key=PLACEHOLDER,
            base_url="https://gateway.example.com/v1",
            default_headers={"X-Team": "search"},
        )
    )

    assert "model='some-model'" in shown
    assert "max_tokens=4096" in shown
    assert "base_url='https://gateway.example.com/v1'" in shown
    # A header is shown by name, so a reader sees that it is set.
    assert "default_headers={'X-Team': '***'}" in shown


def test_an_address_keeps_its_host_and_loses_its_credentials() -> None:
    shown = repr(OpenAIConfig(base_url=ADDRESS))
    store = repr(MilvusVectorStore(uri=ADDRESS, _client=object()))

    assert "https://***@db.example.com:9200/path?***" in shown
    assert "https://***@db.example.com:9200/path?***" in store


@pytest.mark.parametrize(
    ("address", "shown"),
    [
        ("https://db.example.com:9200", "https://db.example.com:9200"),
        ("localhost:9200", "localhost:9200"),
        ("./locus_milvus.db", "./locus_milvus.db"),
        ("https://someone:word@db.example.com/x", "https://***@db.example.com/x"),
        ("https://db.example.com/x?key=word", "https://db.example.com/x?***"),
        ("someone:word@db.example.com:9200", "***@db.example.com:9200"),
        ("someone/word@db.example.com/service", "***@db.example.com/service"),
        ("https://[not-an-address/x", "https://***"),
    ],
)
def test_redact_address(address: str, shown: str) -> None:
    from locus.models._masking import redact_address

    assert redact_address(address) == shown


@pytest.mark.parametrize(
    "name", ["api_key", "auth_token", "http_auth", "gateway_token", "client_secret", "password"]
)
def test_names_that_hold_a_credential(name: str) -> None:
    from locus.models._masking import is_credential_name

    assert is_credential_name(name)


@pytest.mark.parametrize(
    "name", ["max_tokens", "auth_type", "model", "key_file", "stop_sequences", "token_budget"]
)
def test_names_that_do_not(name: str) -> None:
    from locus.models._masking import is_credential_name

    assert not is_credential_name(name)
