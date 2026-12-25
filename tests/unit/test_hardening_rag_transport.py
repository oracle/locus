# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Vector stores encrypt the connection to another machine unless told not to.

OpenSearch, a self-hosted Weaviate and a Chroma server all used plain HTTP
when the caller said nothing. These tests pin the rule the three now share:
TLS by default, plain only for this machine (loopback) or on an explicit
opt-out, and one warning when a credential is configured on a plain
connection that leaves the machine.

No client library opens a connection here: OpenSearch is checked on its
resolved configuration, Chroma on a recorded ``HttpClient`` call, and
Weaviate on a stand-in module.
"""

from __future__ import annotations

import sys
import types
import warnings
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from locus.core.warnings import LocusWarning
from locus.rag.stores.opensearch import OpenSearchVectorStore


#: A made-up credential. It is never sent anywhere.
FAKE_SECRET = "not-a-real-secret"  # noqa: S105


@pytest.fixture(autouse=True)
def _forget_earlier_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no target warned about yet."""
    from locus.rag.stores import _transport

    monkeypatch.setattr(_transport, "_warned", set())


@pytest.fixture
def no_warnings() -> Iterator[None]:
    """Fail the test if anything warns."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


# ------------------------------------------------------------------ the rule


@pytest.mark.parametrize(
    ("targets", "expected"),
    [
        (["search.example.com:9200"], True),
        (["10.0.0.7"], True),
        (["localhost:9200"], False),
        (["127.0.0.1"], False),
        (["[::1]:9200"], False),
        (["http://search.example.com:9200"], False),
        (["https://localhost:9200"], True),
        (["localhost:9200", "search.example.com:9200"], True),
    ],
)
def test_tls_is_the_default_unless_every_target_is_this_machine(
    targets: list[str], expected: bool
) -> None:
    from locus.rag.stores._transport import tls_by_default

    assert tls_by_default(targets) is expected


# ---------------------------------------------------------------- OpenSearch


def test_opensearch_uses_tls_by_default_for_another_machine() -> None:
    store = OpenSearchVectorStore(hosts=["search.example.com:9200"])
    assert store.os_config.use_ssl is True


def test_opensearch_stays_plain_on_this_machine_and_on_explicit_opt_out() -> None:
    assert OpenSearchVectorStore().os_config.use_ssl is False
    assert OpenSearchVectorStore(hosts=["localhost:9200"]).os_config.use_ssl is False
    assert (
        OpenSearchVectorStore(hosts=["http://search.example.com:9200"]).os_config.use_ssl is False
    )
    opted_out = OpenSearchVectorStore(hosts=["search.example.com:9200"], use_ssl=False)
    assert opted_out.os_config.use_ssl is False
    local_tls = OpenSearchVectorStore(hosts=["localhost:9200"], use_ssl=True)
    assert local_tls.os_config.use_ssl is True


def _plain_opensearch_with_password() -> OpenSearchVectorStore:
    return OpenSearchVectorStore(
        hosts=["search.example.com:9200"], http_auth=("admin", FAKE_SECRET), use_ssl=False
    )


def test_opensearch_warns_once_when_a_password_would_travel_in_clear() -> None:
    with pytest.warns(LocusWarning, match="without TLS") as caught:
        _plain_opensearch_with_password()
    assert len(caught) == 1
    assert FAKE_SECRET not in str(caught[0].message)
    # The same store and host again: already said, not repeated.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _plain_opensearch_with_password()


@pytest.mark.usefixtures("no_warnings")
def test_opensearch_does_not_warn_on_tls_or_on_this_machine() -> None:
    OpenSearchVectorStore(hosts=["search.example.com:9200"], http_auth=("admin", FAKE_SECRET))
    OpenSearchVectorStore(hosts=["localhost:9200"], http_auth=("admin", FAKE_SECRET))
    OpenSearchVectorStore(hosts=["search.example.com:9200"], use_ssl=False)


# -------------------------------------------------------------------- Chroma


class _FakeChromaClient:
    def get_or_create_collection(self, **kwargs: Any) -> object:
        return object()


@pytest.fixture
def chroma_http_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Record the arguments ``chromadb.HttpClient`` is called with."""
    chromadb = pytest.importorskip("chromadb")
    calls: list[dict[str, Any]] = []

    def fake_http_client(**kwargs: Any) -> _FakeChromaClient:
        calls.append(kwargs)
        return _FakeChromaClient()

    monkeypatch.setattr(chromadb, "HttpClient", fake_http_client)
    return calls


def test_chroma_server_mode_uses_tls_for_another_machine(
    chroma_http_calls: list[dict[str, Any]],
) -> None:
    from locus.rag.stores.chroma import ChromaVectorStore

    ChromaVectorStore(host="chroma.example.com", port=443)._get_collection()
    assert chroma_http_calls == [{"host": "chroma.example.com", "port": 443, "ssl": True}]


def test_chroma_server_mode_stays_plain_on_this_machine_and_on_opt_out(
    chroma_http_calls: list[dict[str, Any]],
) -> None:
    from locus.rag.stores.chroma import ChromaVectorStore

    ChromaVectorStore(host="localhost")._get_collection()
    ChromaVectorStore(host="chroma.example.com", ssl=False)._get_collection()
    ChromaVectorStore(host="http://chroma.example.com:8000")._get_collection()
    assert [call["ssl"] for call in chroma_http_calls] == [False, False, False]


def test_chroma_explicit_tls_is_honoured_on_this_machine(
    chroma_http_calls: list[dict[str, Any]],
) -> None:
    from locus.rag.stores.chroma import ChromaVectorStore

    ChromaVectorStore(host="localhost", ssl=True)._get_collection()
    assert chroma_http_calls[0]["ssl"] is True


# ------------------------------------------------------------------ Weaviate


@pytest.fixture
def weaviate_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """Install a stand-in ``weaviate`` module that records how it is connected."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def connect_to_local(**kwargs: Any) -> object:
        calls.append(("local", kwargs))
        return object()

    def connect_to_custom(**kwargs: Any) -> object:
        calls.append(("custom", kwargs))
        return object()

    module = types.ModuleType("weaviate")
    module.connect_to_local = connect_to_local  # type: ignore[attr-defined]
    module.connect_to_custom = connect_to_custom  # type: ignore[attr-defined]
    auth = SimpleNamespace(api_key=lambda key: ("api-key", key))
    module.classes = SimpleNamespace(init=SimpleNamespace(Auth=auth))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "weaviate", module)
    return calls


def test_weaviate_self_hosted_uses_tls_for_another_machine(
    weaviate_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    from locus.rag.stores.weaviate import WeaviateVectorStore

    store = WeaviateVectorStore(host="weaviate.example.com", port=443, grpc_port=50051)
    store._get_client()

    assert weaviate_calls == [
        (
            "custom",
            {
                "http_host": "weaviate.example.com",
                "http_port": 443,
                "http_secure": True,
                "grpc_host": "weaviate.example.com",
                "grpc_port": 50051,
                "grpc_secure": True,
                "auth_credentials": None,
            },
        )
    ]


def test_weaviate_stays_plain_on_this_machine_and_on_explicit_opt_out(
    weaviate_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    from locus.rag.stores.weaviate import WeaviateVectorStore

    WeaviateVectorStore()._get_client()
    WeaviateVectorStore(host="127.0.0.1")._get_client()
    WeaviateVectorStore(host="weaviate.example.com", secure=False)._get_client()

    assert [kind for kind, _ in weaviate_calls] == ["local", "local", "local"]
    assert weaviate_calls[2][1]["host"] == "weaviate.example.com"


def test_weaviate_warns_once_when_an_api_key_would_travel_in_clear(
    weaviate_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    from locus.rag.stores.weaviate import WeaviateVectorStore

    with pytest.warns(LocusWarning, match="without TLS") as caught:
        WeaviateVectorStore(host="weaviate.example.com", api_key=FAKE_SECRET, secure=False)
    assert len(caught) == 1
    assert FAKE_SECRET not in str(caught[0].message)
    # The same store and host again: already said, not repeated.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        WeaviateVectorStore(host="weaviate.example.com", api_key=FAKE_SECRET, secure=False)


@pytest.mark.usefixtures("no_warnings")
def test_weaviate_does_not_warn_on_tls_on_this_machine_or_for_the_cloud(
    weaviate_calls: list[tuple[str, dict[str, Any]]],
) -> None:
    from locus.rag.stores.weaviate import WeaviateVectorStore

    WeaviateVectorStore(host="weaviate.example.com", api_key=FAKE_SECRET)
    WeaviateVectorStore(host="localhost", api_key=FAKE_SECRET)
    WeaviateVectorStore(cluster_url="https://example.weaviate.cloud", api_key=FAKE_SECRET)
    WeaviateVectorStore(embedded=True)
