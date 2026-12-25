# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a checkpoint backend prints of itself holds no credential.

``repr`` and ``str`` end up in logs, tracebacks and debug output. A
password given on its own, and one written into a connection URL or DSN,
is left out of both, on the backend, on its config and on the adapter
around it, while the value the driver is handed stays whole. A name the
backend is configured with stands for itself: the OpenSearch index name
is one index, never a pattern or a list, and the Redis key prefix is
matched as written.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.memory.backends.adapters import StorageBackendAdapter
from locus.memory.backends.http import HTTPCheckpointer
from locus.memory.backends.mysql import MySQLBackend
from locus.memory.backends.opensearch import OpenSearchBackend, OpenSearchConfig
from locus.memory.backends.oracle import OracleBackend
from locus.memory.backends.oracle_sync import OracleSyncBackend
from locus.memory.backends.oracle_versioned import OracleCheckpointSaver
from locus.memory.backends.postgresql import PostgreSQLBackend
from locus.memory.backends.redis import RedisBackend


#: A stand-in, not a credential of anything.
SECRET = "placeholder-not-a-real-password"  # noqa: S105


def _shown(value: Any) -> str:
    """Everything ``value`` prints of itself, one way or another."""
    parts = [repr(value), str(value)]
    config = getattr(value, "config", None)
    if config is not None:
        parts += [repr(config), str(config)]
    return "\n".join(parts)


# ── OpenSearch ───────────────────────────────────────────────────────────────


def test_opensearch_does_not_print_its_password() -> None:
    backend = OpenSearchBackend(hosts=["search.invalid:9200"], username="svc", password=SECRET)

    assert SECRET not in _shown(backend)
    assert SECRET not in repr(StorageBackendAdapter(backend))
    assert "search.invalid:9200" in repr(backend), "what is not secret is still shown"


def test_opensearch_does_not_print_credentials_written_into_a_host() -> None:
    backend = OpenSearchBackend(hosts=[f"https://svc:{SECRET}@search.invalid:9200"])

    assert SECRET not in _shown(backend)
    assert "search.invalid:9200" in repr(backend)
    assert backend.config.hosts == [f"https://svc:{SECRET}@search.invalid:9200"]


async def test_opensearch_still_hands_the_password_to_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_module = pytest.importorskip("opensearchpy._async.client")
    seen: dict[str, Any] = {}

    class _Client:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

    monkeypatch.setattr(client_module, "AsyncOpenSearch", _Client)
    backend = OpenSearchBackend(hosts=["search.invalid:9200"], username="svc", password=SECRET)

    await backend._get_client()

    assert seen["http_auth"] == ("svc", SECRET)


@pytest.mark.parametrize(
    "index_name",
    [
        "locus-*",
        "locus-?",
        "one,two",
        "_all",
        "-skipped",
        "<locus-{now/d}>",
        "a b",
        "",
        "..",
        "x:y",
    ],
)
def test_opensearch_index_name_must_name_one_index(index_name: str) -> None:
    with pytest.raises(ValueError, match="index_name"):
        OpenSearchBackend(index_name=index_name)
    with pytest.raises(ValueError, match="index_name"):
        OpenSearchConfig(index_name=index_name)


@pytest.mark.parametrize("index_name", ["locus-checkpoints", "team.a_checkpoints-2", ".hidden"])
def test_opensearch_accepts_an_ordinary_index_name(index_name: str) -> None:
    assert OpenSearchBackend(index_name=index_name).config.index_name == index_name


# ── Redis key prefix ─────────────────────────────────────────────────────────


class _RecordingRedis:
    """Stands in for the Redis client: remembers the pattern, answers with stored keys."""

    def __init__(self, stored: list[str]) -> None:
        self.stored = stored
        self.patterns: list[str] = []

    async def keys(self, pattern: str) -> list[str]:
        self.patterns.append(pattern)
        return list(self.stored)


@pytest.mark.asyncio
async def test_redis_key_prefix_is_matched_as_written() -> None:
    backend = RedisBackend(url="redis://cache.invalid:6379", prefix="team[a]*?:")
    client = _RecordingRedis(["team[a]*?:thread-1"])
    backend._client = client  # type: ignore[assignment]

    threads = await backend.list_threads(pattern="thread-*")

    # The prefix is a name: its characters stand for themselves. Only the
    # caller's pattern, after it, is a pattern.
    assert client.patterns == ["team\\[a\\]\\*\\?:thread-*"]
    assert threads == ["thread-1"]


@pytest.mark.asyncio
async def test_redis_default_prefix_is_sent_unchanged() -> None:
    backend = RedisBackend(url="redis://cache.invalid:6379")
    client = _RecordingRedis([])
    backend._client = client  # type: ignore[assignment]

    await backend.list_threads()

    assert client.patterns == ["locus:checkpoint:*"]


# ── the URL and DSN backends ─────────────────────────────────────────────────


def test_redis_does_not_print_the_password_in_its_url() -> None:
    url = f"redis://default:{SECRET}@cache.invalid:6379/0"
    backend = RedisBackend(url=url)

    assert SECRET not in _shown(backend)
    assert SECRET not in repr(StorageBackendAdapter(backend))
    assert "cache.invalid:6379" in repr(backend)
    assert backend.config.url == url, "the client is still given the whole URL"


def test_postgresql_does_not_print_the_password_in_its_dsn() -> None:
    dsn = f"postgresql://app:{SECRET}@db.invalid:5432/locus"
    backend = PostgreSQLBackend(dsn=dsn)

    assert SECRET not in _shown(backend)
    assert "db.invalid:5432" in repr(backend.config)
    assert backend.config.dsn == dsn


def test_postgresql_does_not_print_a_password_parameter() -> None:
    backend = PostgreSQLBackend(dsn=f"postgresql://db.invalid/locus?user=app&password={SECRET}")

    assert SECRET not in _shown(backend)


def test_mysql_does_not_print_the_password_in_its_dsn() -> None:
    dsn = f"mysql://app:{SECRET}@db.invalid:3306/locus"
    backend = MySQLBackend(dsn=dsn)

    assert SECRET not in _shown(backend)
    assert "db.invalid:3306" in repr(backend.config)
    assert backend.config.dsn == dsn


def test_http_does_not_print_credentials_written_into_its_url() -> None:
    checkpointer = HTTPCheckpointer(
        base_url=f"https://svc:{SECRET}@checkpoints.invalid/v1",
        headers={"Authorization": f"Bearer {SECRET}"},
        auth=("svc", SECRET),
    )

    assert SECRET not in repr(checkpointer)
    assert SECRET not in str(checkpointer)
    assert "checkpoints.invalid/v1" in repr(checkpointer)


# ── Oracle ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("backend_class", [OracleBackend, OracleCheckpointSaver, OracleSyncBackend])
def test_oracle_does_not_print_credentials_written_into_the_dsn(backend_class: Any) -> None:
    dsn = f"app/{SECRET}@db.invalid:1521/service"
    backend = backend_class(dsn=dsn, user="app", password=SECRET)

    assert SECRET not in repr(backend)
    assert SECRET not in str(backend)
    assert "db.invalid:1521/service" in repr(backend)
    config = getattr(backend, "config", None) or backend._async.config
    assert SECRET not in repr(config)
    assert config.dsn == dsn


def test_oracle_prints_a_connect_descriptor_as_it_is() -> None:
    descriptor = "(description=(address=(protocol=tcps)(host=db.invalid)(port=1522)))"
    backend = OracleBackend(dsn=descriptor, user="app", password=SECRET)

    assert descriptor in repr(backend)
    assert SECRET not in _shown(backend)
