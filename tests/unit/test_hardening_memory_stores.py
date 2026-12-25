# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Long-term memory stores keep each scope's rows to that scope.

What this file pins:

* ``OracleStore.search_by_embedding`` applies ``metadata_filter`` in the
  statement (keys checked, values bound), and so does the sync wrapper.
* ``OracleStore.list_namespaces`` matches a prefix literally: ``%``, ``_`` and
  ``\\`` in the prefix are not pattern characters.
* ``InMemoryStore`` keeps every ``(namespace, key)`` pair apart, whatever
  characters the parts contain.
* ``HolographicStore`` and ``PgMemory`` refuse a namespace that would be stored
  as the same string as a different namespace.
* ``repr`` and ``str`` of the stores and their configuration show no password.

No database is used. The Oracle and PostgreSQL stores talk to stand-ins that
record the statement and the bind values; the SQLite-backed store runs for
real on a file under ``tmp_path``.
"""

from __future__ import annotations

import sqlite3
import sys
import types
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from locus.memory.store import InMemoryStore
from locus.memory.store_backends.holographic import HolographicStore
from locus.memory.store_backends.oracle import OracleStore, OracleStoreConfig
from locus.memory.store_backends.oracle_sync import OracleSyncStore


# Stand-in values. None of them is a real credential.
_PASSWORD = "placeholder-password"  # noqa: S105
_WALLET_PASSWORD = "placeholder-wallet-password"  # noqa: S105
_DSN_PASSWORD = "placeholder-dsn-password"  # noqa: S105
_DSN_WITH_CREDENTIALS = f"app_user/{_DSN_PASSWORD}@dbhost.example:1521/service"


# ---------------------------------------------------------------------------
# A stand-in for the ``oracledb`` driver
# ---------------------------------------------------------------------------


class _Cursor:
    """Records every statement and its bind values; returns no rows."""

    def __init__(self) -> None:
        self.executed: list[tuple[str, dict[str, Any]]] = []
        self.rowcount = 0

    async def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        self.executed.append((sql, dict(params or {})))

    async def fetchone(self) -> Any:
        return None

    async def fetchall(self) -> list[Any]:
        return []

    def setinputsizes(self, **_: Any) -> None:
        return None

    async def __aenter__(self) -> _Cursor:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _Cursor:
        return self._cursor

    async def commit(self) -> None:
        return None


class _OraclePool:
    def __init__(self, cursor: _Cursor) -> None:
        self._connection = _Connection(cursor)

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self._connection

    async def close(self) -> None:
        return None


@pytest.fixture
def oracle(monkeypatch: pytest.MonkeyPatch) -> types.SimpleNamespace:
    """Install a fake ``oracledb``; expose the cursor and the pool arguments."""
    cursor = _Cursor()
    pool_kwargs: dict[str, Any] = {}

    def create_pool_async(**kwargs: Any) -> _OraclePool:
        pool_kwargs.update(kwargs)
        return _OraclePool(cursor)

    fake = types.ModuleType("oracledb")
    fake.create_pool_async = create_pool_async  # type: ignore[attr-defined]
    fake.DB_TYPE_CLOB = "clob"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "oracledb", fake)
    return types.SimpleNamespace(cursor=cursor, pool_kwargs=pool_kwargs)


def _oracle_store(**kwargs: Any) -> OracleStore:
    options: dict[str, Any] = {"dsn": "service_alias", "user": "app_user", "password": _PASSWORD}
    options.update(kwargs)
    store = OracleStore(**options)
    store._initialized = True  # the table is taken as provisioned
    return store


_QUERY_VECTOR = [0.1, 0.2, 0.3, 0.4]


# ---------------------------------------------------------------------------
# OracleStore.search_by_embedding: the metadata filter reaches the statement
# ---------------------------------------------------------------------------


async def test_oracle_embedding_search_applies_the_metadata_filter(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store(dimension=4)

    await store.search_by_embedding(
        ("shared", "notes"), _QUERY_VECTOR, limit=3, metadata_filter={"tenant": "tenant-a"}
    )

    sql, binds = oracle.cursor.executed[-1]
    # The filter reads the metadata the store folds into the JSON value.
    assert "JSON_VALUE(" in sql
    assert "'$.tenant'" in sql
    assert '"_meta"' in sql
    # The value is bound, never written into the statement.
    assert "tenant-a" not in sql
    assert "tenant-a" in binds.values()
    # The namespace and row limit still apply, and the filter narrows them.
    assert "namespace = :namespace AND embedding IS NOT NULL AND (" in sql
    assert binds["namespace"] == "shared/notes"
    assert binds["lim"] == 3
    # The filter is part of the WHERE clause, ahead of ORDER BY and the limit.
    assert sql.index("JSON_VALUE(") < sql.index("ORDER BY") < sql.index("FETCH FIRST")


async def test_oracle_embedding_search_binds_every_value_of_a_set_filter(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store(dimension=4)

    await store.search_by_embedding(
        ("shared",), _QUERY_VECTOR, metadata_filter={"tenant": {"$in": ["tenant-a", "tenant-b"]}}
    )

    sql, binds = oracle.cursor.executed[-1]
    assert " IN (" in sql
    assert {"tenant-a", "tenant-b"} <= set(binds.values())
    assert "tenant-a" not in sql
    assert "tenant-b" not in sql


@pytest.mark.parametrize(
    "bad_key",
    ["tenant' OR '1'='1", "tenant.other", "a b", "", "$where"],
)
async def test_oracle_embedding_search_refuses_a_filter_key_that_is_not_a_plain_name(
    oracle: types.SimpleNamespace, bad_key: str
) -> None:
    store = _oracle_store(dimension=4)

    with pytest.raises(ValueError, match=r"metadata field name|operator"):
        await store.search_by_embedding(
            ("shared",), _QUERY_VECTOR, metadata_filter={bad_key: "tenant-a"}
        )

    # Nothing was sent to the database.
    assert oracle.cursor.executed == []


async def test_oracle_embedding_search_without_a_filter_is_unchanged(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store(dimension=4)

    await store.search_by_embedding(("shared",), _QUERY_VECTOR, limit=5)

    sql, binds = oracle.cursor.executed[-1]
    assert "JSON_VALUE" not in sql
    assert "WHERE namespace = :namespace AND embedding IS NOT NULL ORDER BY" in sql
    assert set(binds) == {"namespace", "q", "lim"}


def test_oracle_sync_store_embedding_search_applies_the_metadata_filter(
    oracle: types.SimpleNamespace,
) -> None:
    store = OracleSyncStore(dsn="service_alias", user="app_user", password=_PASSWORD, dimension=4)
    store._async._initialized = True

    store.search_by_embedding(("shared",), _QUERY_VECTOR, metadata_filter={"tenant": "tenant-a"})

    sql, binds = oracle.cursor.executed[-1]
    assert "JSON_VALUE(" in sql
    assert "tenant-a" in binds.values()
    assert "tenant-a" not in sql


# ---------------------------------------------------------------------------
# OracleStore.list_namespaces: the prefix is matched literally
# ---------------------------------------------------------------------------


async def test_oracle_list_namespaces_escapes_pattern_characters_in_the_prefix(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store()

    await store.list_namespaces(prefix=("tenant_1", "50%"), limit=10)

    sql, binds = oracle.cursor.executed[-1]
    # ``_`` and ``%`` of the prefix are escaped; only the trailing ``%`` is a wildcard.
    assert binds["pfx_sep"] == "tenant\\_1/50\\%/%"
    # Oracle has no default escape character, so the statement names it.
    assert "LIKE :pfx_sep ESCAPE '\\'" in sql
    # The exact-match half compares the prefix as it is.
    assert binds["pfx"] == "tenant_1/50%"


async def test_oracle_list_namespaces_escapes_the_escape_character_itself(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store()

    await store.list_namespaces(prefix=("back\\slash",))

    _, binds = oracle.cursor.executed[-1]
    assert binds["pfx_sep"] == "back\\\\slash/%"


async def test_oracle_list_namespaces_plain_prefix_binds_as_before(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store()

    await store.list_namespaces(prefix=("memory", "u1"), limit=7)

    _, binds = oracle.cursor.executed[-1]
    assert binds == {"pfx": "memory/u1", "pfx_sep": "memory/u1/%", "lim": 7}


async def test_oracle_list_namespaces_pattern_selects_only_the_prefix_in_a_sql_engine(
    oracle: types.SimpleNamespace,
) -> None:
    """Evaluate the WHERE clause the store sends, with its binds, in SQLite.

    SQLite stands in for the database here: ``LIKE ... ESCAPE`` reads the
    pattern the same way, so this shows which namespaces the clause selects.
    """
    store = _oracle_store()
    await store.list_namespaces(prefix=("tenant_1",), limit=10)
    sql, binds = oracle.cursor.executed[-1]
    where = sql[sql.index("WHERE") : sql.index("FETCH FIRST")]

    stored = ["tenant_1", "tenant_1/notes", "tenantA1/notes", "tenant21/notes", "tenant_10/notes"]
    database = sqlite3.connect(":memory:")
    try:
        database.execute("CREATE TABLE locus_store (namespace TEXT)")
        database.executemany("INSERT INTO locus_store VALUES (?)", [(name,) for name in stored])
        rows = database.execute(
            f"SELECT namespace FROM locus_store {where} ORDER BY namespace",  # noqa: S608
            {"pfx": binds["pfx"], "pfx_sep": binds["pfx_sep"]},
        ).fetchall()
    finally:
        database.close()

    assert [row[0] for row in rows] == ["tenant_1", "tenant_1/notes"]


# ---------------------------------------------------------------------------
# InMemoryStore: every (namespace, key) pair is its own entry
# ---------------------------------------------------------------------------


async def test_in_memory_namespace_with_a_slash_does_not_share_entries() -> None:
    store = InMemoryStore()

    await store.put(("team", "alpha"), "plan", "two-part namespace")
    await store.put(("team/alpha",), "plan", "one-part namespace")

    assert await store.get(("team", "alpha"), "plan") == "two-part namespace"
    assert await store.get(("team/alpha",), "plan") == "one-part namespace"


async def test_in_memory_key_with_a_colon_does_not_reach_another_namespace() -> None:
    store = InMemoryStore()

    await store.put(("users",), "alice:notes", "stored under users")

    assert await store.get(("users:alice",), "notes") is None
    assert await store.get_item(("users:alice",), "notes") is None
    assert await store.exists(("users:alice",), "notes") is False
    assert await store.delete(("users:alice",), "notes") is False
    assert await store.get(("users",), "alice:notes") == "stored under users"


async def test_in_memory_listing_and_search_stay_inside_the_namespace() -> None:
    store = InMemoryStore()
    await store.put(("users:alice",), "notes", {"text": "private note"})
    await store.put(("users",), "profile", {"text": "public profile"})

    assert await store.list_keys(("users",)) == ["profile"]
    assert [item.key for item in await store.search(("users",))] == ["profile"]
    assert [item.key for item in await store.search(("users",), query="note")] == []
    assert await store.list_keys(("users:alice",)) == ["notes"]


async def test_in_memory_batch_put_keeps_the_pairs_apart() -> None:
    store = InMemoryStore()

    await store.put_batch(
        [
            (("team", "alpha"), "plan", "two-part namespace", None),
            (("team/alpha",), "plan", "one-part namespace", None),
        ]
    )

    assert await store.get(("team", "alpha"), "plan") == "two-part namespace"
    assert await store.get(("team/alpha",), "plan") == "one-part namespace"


async def test_in_memory_public_results_are_unchanged() -> None:
    store = InMemoryStore()
    namespace = ("users", "u-42")
    await store.put(namespace, "plan", {"tier": "pro"}, metadata={"source": "billing"})
    await store.put(namespace, "theme", {"mode": "dark"})
    await store.put(namespace, "plan", {"tier": "team"})

    assert await store.list_keys(namespace) == ["plan", "theme"]
    item = await store.get_item(namespace, "plan")
    assert item is not None
    assert (item.namespace, item.key, item.value, item.version) == (
        namespace,
        "plan",
        {"tier": "team"},
        2,
    )
    assert [hit.key for hit in await store.search(namespace, query="dark")] == ["theme"]
    assert await store.list_namespaces(prefix=("users",)) == [namespace]
    assert await store.clear_namespace(namespace) == 2
    assert await store.list_keys(namespace) == []


# ---------------------------------------------------------------------------
# HolographicStore (SQLite): a real database file under tmp_path
# ---------------------------------------------------------------------------

_UNIT_SEPARATOR = "\x1f"  # the character the SQL-backed stores join a namespace with


@pytest.fixture
async def sqlite_store(tmp_path: Path) -> Any:
    store = HolographicStore(str(tmp_path / "memory.db"), dim=64)
    yield store
    await store.close()


async def test_holographic_refuses_a_namespace_part_that_holds_the_separator(
    sqlite_store: HolographicStore,
) -> None:
    await sqlite_store.put(("users", "alice", "notes"), "plan", "three-part namespace")
    crafted = ("users", f"alice{_UNIT_SEPARATOR}notes")

    with pytest.raises(ValueError, match="separator"):
        await sqlite_store.get(crafted, "plan")
    with pytest.raises(ValueError, match="separator"):
        await sqlite_store.put(crafted, "plan", "overwrite")
    with pytest.raises(ValueError, match="separator"):
        await sqlite_store.delete(crafted, "plan")
    with pytest.raises(ValueError, match="separator"):
        await sqlite_store.list_keys(crafted)
    with pytest.raises(ValueError, match="separator"):
        await sqlite_store.search(crafted)

    # The row of the real namespace is untouched.
    assert await sqlite_store.get(("users", "alice", "notes"), "plan") == "three-part namespace"


async def test_holographic_empty_namespace_and_single_empty_part_do_not_share_rows(
    sqlite_store: HolographicStore,
) -> None:
    await sqlite_store.put((), "plan", "root namespace")

    with pytest.raises(ValueError, match="empty"):
        await sqlite_store.get(("",), "plan")

    assert await sqlite_store.get((), "plan") == "root namespace"


async def test_holographic_ordinary_namespaces_round_trip_on_disk(tmp_path: Path) -> None:
    path = str(tmp_path / "memory.db")
    first = HolographicStore(path, dim=64)
    await first.put(("users", "alice"), "plan", {"tier": "pro"})
    await first.put(("users", "alice", ""), "plan", {"tier": "empty last part"})
    await first.close()

    second = HolographicStore(path, dim=64)
    try:
        assert await second.get(("users", "alice"), "plan") == {"tier": "pro"}
        assert await second.get(("users", "alice", ""), "plan") == {"tier": "empty last part"}
        assert await second.list_keys(("users", "alice")) == ["plan"]
    finally:
        await second.close()


# ---------------------------------------------------------------------------
# PgMemory: the same rule, checked before anything is sent
# ---------------------------------------------------------------------------


class _PgConnection:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def transaction(self) -> Any:
        yield

    async def execute(self, sql: str, *args: Any) -> str:
        self.statements.append((sql, args))
        return "DELETE 0"

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        self.statements.append((sql, args))
        return []

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        self.statements.append((sql, args))
        return None


class _PgPool:
    def __init__(self, connection: _PgConnection) -> None:
        self._connection = connection

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self._connection


def _pg_memory() -> tuple[Any, _PgConnection]:
    pytest.importorskip("asyncpg")
    from locus.memory.store_backends.postgresql import PgMemory

    # Never connected to: the pool is replaced with a recorder.
    store = PgMemory(f"postgresql://app_user:{_PASSWORD}@127.0.0.1:5432/db", dim=8)
    connection = _PgConnection()
    store._pool = _PgPool(connection)  # type: ignore[assignment]
    return store, connection


async def test_pg_memory_refuses_a_namespace_part_that_holds_the_separator() -> None:
    store, connection = _pg_memory()
    crafted = ("acme", f"alice{_UNIT_SEPARATOR}notes")

    with pytest.raises(ValueError, match="separator"):
        await store.get(crafted, "plan")
    with pytest.raises(ValueError, match="separator"):
        await store.put(crafted, "plan", "overwrite")
    with pytest.raises(ValueError, match="separator"):
        await store.delete(crafted, "plan")
    with pytest.raises(ValueError, match="separator"):
        await store.list_keys(crafted)
    with pytest.raises(ValueError, match="separator"):
        await store.search(crafted)
    with pytest.raises(ValueError, match="separator"):
        await store.search_many([("acme", "notes"), crafted])

    # Nothing was sent to the database.
    assert connection.statements == []


async def test_pg_memory_ordinary_namespace_is_joined_as_before() -> None:
    store, connection = _pg_memory()

    await store.get(("acme", "alice", "notes"), "plan")

    _, args = connection.statements[-1]
    assert args == ("acme", _UNIT_SEPARATOR.join(("acme", "alice", "notes")), "plan")


# ---------------------------------------------------------------------------
# repr / str show no password
# ---------------------------------------------------------------------------


def _shown(obj: Any) -> str:
    return f"{obj!r}\n{obj!s}"


def test_oracle_store_does_not_show_a_password_written_into_the_dsn() -> None:
    store = OracleStore(dsn=_DSN_WITH_CREDENTIALS, password=_PASSWORD)

    for obj in (store, store.config):
        assert _DSN_PASSWORD not in _shown(obj)
    # What the address points at is still readable.
    assert "dbhost.example:1521/service" in _shown(store)
    assert "dbhost.example:1521/service" in _shown(store.config)


def test_oracle_sync_store_does_not_show_a_password_written_into_the_dsn() -> None:
    store = OracleSyncStore(dsn=_DSN_WITH_CREDENTIALS, password=_PASSWORD)

    for obj in (store, store.config):
        assert _DSN_PASSWORD not in _shown(obj)


def test_oracle_store_config_built_directly_does_not_show_the_dsn_password() -> None:
    config = OracleStoreConfig(dsn=_DSN_WITH_CREDENTIALS)

    assert _DSN_PASSWORD not in _shown(config)
    # The field itself keeps the value the driver needs.
    assert config.dsn == _DSN_WITH_CREDENTIALS


@pytest.mark.parametrize(
    "dsn",
    [
        "service_alias",
        "dbhost.example:1521/service",
        "tcps://dbhost.example:1522/service",
        "(DESCRIPTION=(ADDRESS=(HOST=dbhost.example)(PORT=1521))(CONNECT_DATA=(SERVICE_NAME=s)))",
    ],
)
def test_oracle_store_shows_a_dsn_without_credentials_as_it_is(dsn: str) -> None:
    store = OracleStore(dsn=dsn, password=_PASSWORD)

    assert repr(store) == f"OracleStore(dsn={dsn!r}, table='locus_store')"
    assert f"dsn={dsn!r}" in repr(store.config)


async def test_oracle_store_still_hands_the_driver_the_dsn_and_password_it_was_given(
    oracle: types.SimpleNamespace,
) -> None:
    store = _oracle_store(dsn=_DSN_WITH_CREDENTIALS, wallet_password=_WALLET_PASSWORD)

    await store.list_keys(("shared",))

    assert oracle.pool_kwargs["dsn"] == _DSN_WITH_CREDENTIALS
    assert oracle.pool_kwargs["password"] == _PASSWORD


def test_oracle_store_does_not_show_its_password_or_wallet_password() -> None:
    store = OracleStore(
        dsn="service_alias",
        user="app_user",
        password=_PASSWORD,
        wallet_location="/placeholder/wallet",
        wallet_password=_WALLET_PASSWORD,
    )
    sync_store = OracleSyncStore(
        dsn="service_alias", password=_PASSWORD, wallet_password=_WALLET_PASSWORD
    )

    for obj in (store, store.config, sync_store, sync_store.config):
        shown = _shown(obj)
        assert _PASSWORD not in shown
        assert _WALLET_PASSWORD not in shown


def test_pg_memory_does_not_show_the_password_of_its_connection_string() -> None:
    store, _ = _pg_memory()

    assert _PASSWORD not in _shown(store)


def test_mem0_manager_does_not_show_keys_from_its_configuration() -> None:
    from locus.memory.managers.mem0 import Mem0MemoryManager

    manager = Mem0MemoryManager(
        config={"llm": {"config": {"api_key": _PASSWORD}}},
        user_id="alice",
    )

    assert _PASSWORD not in _shown(manager)
