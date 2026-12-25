# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A checkpoint scope bounds every query and every sweep, not only the reads by thread id.

``search``, ``query_by_metadata``, ``list_with_metadata`` and ``vacuum``
answer for one scope: the one given, else the call's, else the unscoped
namespace. The file, object-store and key-value paths run for real (S3
against ``moto``, Object Storage against an in-memory client); the server
backends are checked by the statement and the bind values they send, and
the ``LIKE`` patterns themselves are run in SQLite against the Python rule
they stand for.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from locus.core.messages import Message
from locus.core.protocols import CheckpointerCapabilities
from locus.core.state import AgentState
from locus.memory.backends.adapters import StorageBackendAdapter
from locus.memory.backends.file import FileCheckpointer
from locus.memory.backends.mysql import MySQLBackend
from locus.memory.backends.oci_bucket import OCIBucketBackend
from locus.memory.backends.opensearch import OpenSearchBackend
from locus.memory.backends.oracle import OracleBackend
from locus.memory.backends.postgresql import PostgreSQLBackend
from locus.memory.retention import RetainedCheckpointer
from locus.memory.scope import CheckpointScope
from locus.memory.scoped import ScopedCheckpointer


ANN = CheckpointScope(app_id="billing", user_id="ann")
BOB = CheckpointScope(app_id="billing", user_id="bob")
APP = CheckpointScope(app_id="billing")
UNSCOPED = CheckpointScope()
#: Ids whose stored form holds both ``LIKE`` wildcards: ``_`` and (encoded ``@``) ``%``.
ODD = CheckpointScope(app_id="my_app", user_id="ann@example.com")

ANN_PREFIX = "app=billing/user=ann/"
ODD_PATTERN = "app=my!_app/user=ann!%40example.com/%"


def _state(text: str = "hello") -> AgentState:
    return AgentState(messages=(Message.user(text),))


async def _seed(checkpointer: Any) -> None:
    """One thread named ``case`` in each of four namespaces, tagged with its owner."""
    for scope, owner in ((ANN, "ann"), (BOB, "bob"), (APP, "app"), (UNSCOPED, "none")):
        await checkpointer.with_scope(scope).save(
            _state(f"needle of {owner}"),
            "case",
            checkpoint_id=f"cp-{owner}",
            metadata={"owner": owner},
        )


def _owners(entries: list[dict[str, Any]]) -> set[str]:
    return {entry["metadata"]["owner"] for entry in entries}


async def _present(checkpointer: Any) -> set[str]:
    """The owners whose ``case`` thread still loads."""
    found = set()
    for scope, owner in ((ANN, "ann"), (BOB, "bob"), (APP, "app"), (UNSCOPED, "none")):
        if await checkpointer.with_scope(scope).load("case") is not None:
            found.add(owner)
    return found


def _age_files(root: Path, days: int) -> None:
    """Make every checkpoint file under ``root`` look ``days`` old."""
    then = time.time() - days * 86400
    for path in root.rglob("*.json"):
        os.utime(path, (then, then))


# ── the scope rule itself ────────────────────────────────────────────────────


_KEYS = [
    "case:cp-1",
    "case:latest",
    "app%3Dbilling:cp-1",
    "app=billing/case:cp-1",
    "app=billing/case:_checkpoints",
    "app=billing/user=ann/case:cp-1",
    "app=billing/user=ann/case:latest",
    "app=billing/user=annabel/case:cp-1",
    "app=billing/user=bob/case:cp-1",
    "app=billing2/user=ann/case:cp-1",
    "user=ann/case:cp-1",
    "app=my_app/user=ann%40example.com/case:cp-1",
    "app=myXapp/user=ann%40example.com/case:cp-1",
    "app=my_app/user=annX40example.com/case:cp-1",
]


@pytest.mark.parametrize(
    "scope", [UNSCOPED, APP, ANN, BOB, ODD, CheckpointScope(user_id="ann")], ids=str
)
def test_the_sql_patterns_select_what_the_scope_owns(scope: CheckpointScope) -> None:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA case_sensitive_like = ON")
    db.execute("CREATE TABLE rows (thread_id TEXT)")
    db.executemany("INSERT INTO rows VALUES (?)", [(key,) for key in _KEYS])

    where, values = scope.sql_filter("thread_id", lambda _index: "?")
    # The condition holds placeholders only; the patterns travel as bind values.
    statement = f"SELECT thread_id FROM rows WHERE {where}"  # noqa: S608
    selected = {row[0] for row in db.execute(statement, values)}

    assert selected == {key for key in _KEYS if scope.owns_key(key)}
    assert selected, "every scope here owns at least one of the keys"


def test_a_scope_owns_its_own_keys_and_no_neighbours() -> None:
    assert ANN.owns_key("app=billing/user=ann/case:cp-1")
    assert not ANN.owns_key("app=billing/user=annabel/case:cp-1")
    assert not ANN.owns_key("app=billing/user=bob/case:cp-1")
    assert not APP.owns_key("app=billing/user=ann/case:cp-1")
    assert APP.owns_key("app=billing/case:cp-1")
    assert UNSCOPED.owns_key("case:cp-1")
    assert not UNSCOPED.owns_key("app=billing/case:cp-1")
    assert not UNSCOPED.owns_key("user=ann/case:cp-1")


# ── FileCheckpointer, for real ───────────────────────────────────────────────


async def test_file_listing_with_metadata_answers_for_one_scope(tmp_path: Path) -> None:
    checkpointer = FileCheckpointer(tmp_path)
    await _seed(checkpointer)

    assert _owners(await checkpointer.with_scope(ANN).list_with_metadata()) == {"ann"}
    assert _owners(await checkpointer.with_scope(APP).list_with_metadata()) == {"app"}
    # From no scope a scoped thread is a miss.
    assert _owners(await checkpointer.list_with_metadata()) == {"none"}


async def test_file_listing_takes_a_scope_and_follows_an_active_block(tmp_path: Path) -> None:
    checkpointer = FileCheckpointer(tmp_path)
    await _seed(checkpointer)

    assert _owners(await checkpointer.list_with_metadata(scope=BOB)) == {"bob"}
    with ANN.active():
        assert _owners(await checkpointer.list_with_metadata()) == {"ann"}
    entry = (await checkpointer.list_with_metadata(scope=BOB))[0]
    assert entry["thread_id"] == "case", "the id load() takes, not the stored one"


async def test_file_vacuum_removes_only_the_scope_it_runs_under(tmp_path: Path) -> None:
    checkpointer = FileCheckpointer(tmp_path)
    await _seed(checkpointer)
    _age_files(tmp_path, days=60)

    removed = await checkpointer.with_scope(ANN).vacuum(older_than_days=30)

    assert removed == 1
    assert await _present(checkpointer) == {"bob", "app", "none"}


async def test_file_vacuum_of_the_unscoped_namespace_leaves_scoped_threads(tmp_path: Path) -> None:
    checkpointer = FileCheckpointer(tmp_path)
    await _seed(checkpointer)
    _age_files(tmp_path, days=60)

    removed = await checkpointer.with_scope(UNSCOPED).vacuum(older_than_days=30)

    assert removed == 1
    assert await _present(checkpointer) == {"ann", "bob", "app"}


async def test_file_vacuum_on_a_checkpointer_with_no_scope_sweeps_the_store(
    tmp_path: Path,
) -> None:
    # The operator's sweep, as before: no scope on the instance, none given, none active.
    checkpointer = FileCheckpointer(tmp_path)
    await _seed(checkpointer)
    _age_files(tmp_path, days=60)

    assert await checkpointer.vacuum(older_than_days=30) == 4
    assert await _present(checkpointer) == set()


async def test_retained_checkpointer_hands_the_scope_on(tmp_path: Path) -> None:
    inner = FileCheckpointer(tmp_path)
    await _seed(inner)
    _age_files(tmp_path, days=60)
    retained = RetainedCheckpointer(inner)

    assert await retained.with_scope(ANN).vacuum(older_than_days=30) == 1
    assert await _present(inner) == {"bob", "app", "none"}


# ── key-value backends under the adapter ─────────────────────────────────────


class _KeyValueBackend:
    """Rows by storage key, with the extended methods and no idea of scopes."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.metadata: dict[str, dict[str, Any]] = {}

    async def save(
        self, thread_id: str, data: dict[str, Any], metadata: dict[str, Any] | None = None
    ) -> None:
        self.rows[thread_id] = data
        self.metadata[thread_id] = metadata or {}

    async def load(self, thread_id: str) -> dict[str, Any] | None:
        found = self.rows.get(thread_id)
        return json.loads(json.dumps(found)) if found is not None else None

    async def delete(self, thread_id: str) -> bool:
        return self.rows.pop(thread_id, None) is not None

    async def exists(self, thread_id: str) -> bool:
        return thread_id in self.rows

    async def list_threads(self) -> list[str]:
        return list(self.rows)

    async def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        hits = [
            {"thread_id": key, "data": data}
            for key, data in self.rows.items()
            if query in json.dumps(data)
        ]
        return hits[:limit]

    async def query_by_metadata(
        self, key: str, value: Any, limit: int = 100
    ) -> list[dict[str, Any]]:
        hits = [
            {"thread_id": row, "data": self.rows[row]}
            for row, metadata in self.metadata.items()
            if key in metadata
        ]
        return hits[:limit]

    async def list_with_metadata(self, limit: int = 100) -> list[dict[str, Any]]:
        return [
            {"thread_id": row, "metadata": metadata}
            for row, metadata in self.metadata.items()
            if metadata
        ][:limit]

    async def vacuum(self, older_than_days: int = 30) -> int:
        removed = len(self.rows)
        self.rows.clear()
        return removed


class _ScopeAwareBackend(_KeyValueBackend):
    """The same backend, taking the scope the way the shipped SQL backends do."""

    def __init__(self) -> None:
        super().__init__()
        self.scopes: list[tuple[str, CheckpointScope | None]] = []

    async def search(
        self, query: str, limit: int = 10, scope: CheckpointScope | None = None
    ) -> list[dict[str, Any]]:
        self.scopes.append(("search", scope))
        return await super().search(query, limit)

    async def vacuum(self, older_than_days: int = 30, scope: CheckpointScope | None = None) -> int:
        self.scopes.append(("vacuum", scope))
        if scope is None:
            return await super().vacuum(older_than_days)
        mine = [key for key in self.rows if scope.owns_key(key)]
        for key in mine:
            del self.rows[key]
        return len(mine)


async def test_adapter_search_answers_for_one_scope() -> None:
    checkpointer = StorageBackendAdapter(_KeyValueBackend())
    await _seed(checkpointer)

    hits = await checkpointer.with_scope(ANN).search("needle", limit=50)

    assert hits, "the scope's own checkpoints are found"
    assert [h["thread_id"] for h in hits if not h["thread_id"].startswith(ANN_PREFIX)] == []


async def test_adapter_search_from_no_scope_misses_scoped_threads() -> None:
    checkpointer = StorageBackendAdapter(_KeyValueBackend())
    await _seed(checkpointer)

    hits = await checkpointer.search("needle", limit=50)

    assert hits
    assert [h["thread_id"] for h in hits if h["thread_id"].startswith(("app=", "user="))] == []


async def test_adapter_metadata_query_and_listing_answer_for_one_scope() -> None:
    checkpointer = StorageBackendAdapter(_KeyValueBackend())
    await _seed(checkpointer)
    view = checkpointer.with_scope(ANN)

    by_metadata = await view.query_by_metadata("owner", "anything")
    listed = await view.list_with_metadata()

    assert by_metadata
    assert listed
    for row in (*by_metadata, *listed):
        assert row["thread_id"].startswith(ANN_PREFIX), row["thread_id"]


async def test_adapter_refuses_a_scoped_vacuum_the_backend_cannot_confine() -> None:
    backend = _KeyValueBackend()
    checkpointer = StorageBackendAdapter(backend)
    await _seed(checkpointer)
    before = dict(backend.rows)

    with pytest.raises(NotImplementedError, match="scope"):
        await checkpointer.with_scope(ANN).vacuum(older_than_days=0)

    assert backend.rows == before, "nothing was removed"


async def test_adapter_hands_the_scope_to_a_backend_that_takes_it() -> None:
    backend = _ScopeAwareBackend()
    checkpointer = StorageBackendAdapter(backend)
    await _seed(checkpointer)

    await checkpointer.with_scope(ANN).search("needle")
    removed = await checkpointer.with_scope(ANN).vacuum(older_than_days=0)

    assert backend.scopes == [("search", ANN), ("vacuum", ANN)]
    assert removed > 0
    assert await _present(checkpointer) == {"bob", "app", "none"}


async def test_adapter_vacuum_with_no_scope_is_the_backends_own_sweep() -> None:
    backend = _ScopeAwareBackend()
    checkpointer = StorageBackendAdapter(backend)
    await _seed(checkpointer)

    await checkpointer.vacuum(older_than_days=0)

    assert backend.scopes == [("vacuum", None)]
    assert backend.rows == {}


# ── a view over a checkpointer that is not ours ──────────────────────────────


class _DuckCheckpointer:
    """A duck-typed checkpointer: the extended methods, no ``scope`` parameter."""

    capabilities = CheckpointerCapabilities(
        search=True, metadata_query=True, vacuum=True, list_with_metadata=True
    )

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.vacuumed = False

    async def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        return list(self.rows)

    async def query_by_metadata(
        self, key: str, value: Any, limit: int = 100
    ) -> list[dict[str, Any]]:
        return list(self.rows)

    async def list_with_metadata(self, limit: int = 100) -> list[dict[str, Any]]:
        return list(self.rows)

    async def vacuum(self, older_than_days: int = 30) -> int:
        self.vacuumed = True
        return len(self.rows)


_MIXED_ROWS = [
    {"thread_id": "app=billing/user=ann/case", "text": "ann"},
    {"thread_id": "app=billing/user=bob/case", "text": "bob"},
    {"thread_id": "case", "text": "none"},
]


@pytest.mark.parametrize("method", ["search", "query_by_metadata", "list_with_metadata"])
async def test_a_view_filters_what_a_duck_typed_checkpointer_returns(method: str) -> None:
    view = ScopedCheckpointer(_DuckCheckpointer(_MIXED_ROWS), ANN)
    arguments = {"search": ("q",), "query_by_metadata": ("k", "v"), "list_with_metadata": ()}

    rows = await getattr(view, method)(*arguments[method])

    assert [row["text"] for row in rows] == ["ann"]


async def test_a_view_refuses_rows_it_cannot_place_in_a_scope() -> None:
    view = ScopedCheckpointer(_DuckCheckpointer([{"text": "whose is this?"}]), ANN)

    with pytest.raises(NotImplementedError, match="scope"):
        await view.search("q")


async def test_a_view_refuses_a_vacuum_it_cannot_confine() -> None:
    inner = _DuckCheckpointer(_MIXED_ROWS)

    with pytest.raises(NotImplementedError, match="scope"):
        await ScopedCheckpointer(inner, ANN).vacuum(older_than_days=0)

    assert inner.vacuumed is False


# ── S3, against moto ─────────────────────────────────────────────────────────


async def test_s3_listing_and_vacuum_stay_in_the_scope() -> None:
    pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    from locus.memory.backends.s3 import S3Backend  # noqa: PLC0415

    with moto.mock_aws():
        checkpointer = S3Backend(bucket="locus-test", region_name="us-east-1")
        await _seed(checkpointer)

        assert _owners(await checkpointer.with_scope(ANN).list_with_metadata()) == {"ann"}
        assert _owners(await checkpointer.with_scope(APP).list_with_metadata()) == {"app"}
        assert _owners(await checkpointer.list_with_metadata()) == {"none"}

        # A cut-off in the future: every object is older than it.
        removed = await checkpointer.with_scope(ANN).vacuum(older_than_days=-1)

        assert removed > 0
        assert await _present(checkpointer) == {"bob", "app", "none"}


# ── OCI Object Storage, against an in-memory client ──────────────────────────


class _ObjectStorage:
    """The few ``ObjectStorageClient`` calls the checkpointer makes, over a dict."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def get_bucket(self, **_kwargs: Any) -> None:
        return None

    def put_object(self, *, object_name: str, put_object_body: bytes, **_kwargs: Any) -> None:
        self.objects[object_name] = put_object_body

    def get_object(self, *, object_name: str, **_kwargs: Any) -> Any:
        if object_name not in self.objects:
            raise RuntimeError("ObjectNotFound (404)")
        return SimpleNamespace(data=SimpleNamespace(content=self.objects[object_name]))

    def delete_object(self, *, object_name: str, **_kwargs: Any) -> None:
        if object_name not in self.objects:
            raise RuntimeError("ObjectNotFound (404)")
        del self.objects[object_name]

    def list_objects(
        self,
        *,
        prefix: str,
        limit: int = 1000,
        delimiter: str | None = None,
        start: str | None = None,
        **_kwargs: Any,
    ) -> Any:
        objects: list[Any] = []
        prefixes: list[str] = []
        next_start: str | None = None
        for name in sorted(self.objects):
            if not name.startswith(prefix) or (start is not None and name < start):
                continue
            rest = name[len(prefix) :]
            folder = f"{prefix}{rest.split(delimiter, 1)[0]}{delimiter}" if delimiter else None
            if folder is not None and delimiter in rest:
                if folder in prefixes:
                    continue
                if len(objects) + len(prefixes) >= limit:
                    next_start = name
                    break
                prefixes.append(folder)
                continue
            if len(objects) + len(prefixes) >= limit:
                next_start = name
                break
            objects.append(SimpleNamespace(name=name, time_modified=datetime.now(UTC), size=1))
        return SimpleNamespace(
            data=SimpleNamespace(objects=objects, prefixes=prefixes, next_start_with=next_start)
        )


def _oci_checkpointer() -> OCIBucketBackend:
    checkpointer = OCIBucketBackend(bucket_name="bucket", namespace="ns", retry_strategy=object())
    checkpointer._client = _ObjectStorage()  # type: ignore[assignment]
    return checkpointer


async def test_oci_listing_with_metadata_answers_for_the_views_scope() -> None:
    checkpointer = _oci_checkpointer()
    await _seed(checkpointer)

    assert _owners(await checkpointer.with_scope(ANN).list_with_metadata()) == {"ann"}
    assert _owners(await checkpointer.with_scope(APP).list_with_metadata()) == {"app"}
    assert _owners(await checkpointer.list_with_metadata()) == {"none"}


async def test_oci_vacuum_removes_only_the_views_scope() -> None:
    checkpointer = _oci_checkpointer()
    await _seed(checkpointer)

    removed = await checkpointer.with_scope(ANN).vacuum(older_than_days=-1)

    assert removed == 1
    assert await _present(checkpointer) == {"bob", "app", "none"}


# ── server backends: the statement and the binds ─────────────────────────────


def _flat(sql: str) -> str:
    return " ".join(sql.split())


class _PgConn:
    """Records what ``asyncpg`` would be sent; ``rows`` is what a ``fetch`` returns."""

    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    @asynccontextmanager
    async def transaction(self) -> Any:
        yield

    async def execute(self, sql: str, *args: Any) -> str:
        self.calls.append((_flat(sql), args))
        return "DELETE 0"

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((_flat(sql), args))
        return list(self.rows)

    def last(self) -> tuple[str, tuple[Any, ...]]:
        return [call for call in self.calls if "set_config" not in call[0]][-1]


class _PgPool:
    def __init__(self, conn: _PgConn) -> None:
        self.conn = conn

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield self.conn


def _postgresql(conn: _PgConn) -> PostgreSQLBackend:
    backend = PostgreSQLBackend(dsn="postgresql://stub")
    backend._pool = _PgPool(conn)  # type: ignore[assignment]
    backend._initialized = True
    return backend


async def test_postgresql_metadata_query_is_confined_in_the_statement() -> None:
    conn = _PgConn()
    checkpointer = StorageBackendAdapter(_postgresql(conn), scope=ODD)

    await checkpointer.query_by_metadata("owner", "ann", limit=7)

    sql, args = conn.last()
    assert "AND thread_id LIKE $3 ESCAPE '!'" in sql
    assert args == (json.dumps({"owner": "ann"}), 7, ODD_PATTERN)


async def test_postgresql_vacuum_is_confined_in_the_statement() -> None:
    conn = _PgConn()
    checkpointer = StorageBackendAdapter(_postgresql(conn))

    await checkpointer.with_scope(APP).vacuum(older_than_days=30)

    sql, args = conn.last()
    assert sql.startswith("DELETE FROM")
    assert "AND thread_id LIKE $2 ESCAPE '!' AND thread_id NOT LIKE $3 ESCAPE '!'" in sql
    assert args == (30, "app=billing/%", "app=billing/user=%")


async def test_postgresql_unscoped_queries_exclude_every_scoped_row() -> None:
    conn = _PgConn()
    checkpointer = StorageBackendAdapter(_postgresql(conn))

    await checkpointer.query_by_metadata("owner", "ann")

    sql, args = conn.last()
    assert "thread_id NOT LIKE $3 ESCAPE '!' AND thread_id NOT LIKE $4 ESCAPE '!'" in sql
    assert args[2:] == ("app=%", "user=%")


async def test_postgresql_search_data_takes_a_scope() -> None:
    conn = _PgConn()

    await _postgresql(conn).search_data("agent_id", "a-1", scope=ANN)

    sql, args = conn.last()
    assert "AND thread_id LIKE $3 ESCAPE '!'" in sql
    assert args[2:] == (f"{ANN_PREFIX}%",)


async def test_a_row_of_another_scope_is_dropped_even_if_the_database_returns_it() -> None:
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    conn = _PgConn(
        rows=[
            {"thread_id": f"{ANN_PREFIX}case:cp-1", "data": "{}", "updated_at": stamp},
            {"thread_id": "app=billing/user=bob/case:cp-1", "data": "{}", "updated_at": stamp},
        ]
    )
    checkpointer = StorageBackendAdapter(_postgresql(conn), scope=ANN)

    rows = await checkpointer.query_by_metadata("owner", "ann")

    assert [row["thread_id"] for row in rows] == [f"{ANN_PREFIX}case:cp-1"]


class _Cursor:
    """A DB-API style cursor that records ``execute`` and returns nothing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.rowcount = 0

    async def __aenter__(self) -> _Cursor:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def execute(self, sql: str, params: Any = None) -> None:
        self.calls.append((_flat(sql), params))

    async def fetchall(self) -> list[Any]:
        return []

    async def fetchone(self) -> Any:
        return None


class _MySQLConn:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    async def cursor(self) -> _Cursor:
        return self._cursor

    async def commit(self) -> None:
        return None


class _OracleConn:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _Cursor:
        return self._cursor

    async def commit(self) -> None:
        return None

    async def __aenter__(self) -> _OracleConn:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _mysql(monkeypatch: pytest.MonkeyPatch, cursor: _Cursor) -> MySQLBackend:
    conn = _MySQLConn(cursor)

    class _Pool:
        @asynccontextmanager
        async def acquire(self) -> Any:
            yield conn

    async def get_pool(_self: MySQLBackend) -> Any:
        return _Pool()

    async def ensure_table(_self: MySQLBackend) -> None:
        return None

    monkeypatch.setattr(MySQLBackend, "_get_pool", get_pool)
    monkeypatch.setattr(MySQLBackend, "_ensure_table", ensure_table)
    return MySQLBackend(dsn="mysql://u:p@h:3306/db")


def _oracle(monkeypatch: pytest.MonkeyPatch, cursor: _Cursor) -> OracleBackend:
    conn = _OracleConn(cursor)

    class _Pool:
        def acquire(self) -> _OracleConn:
            return conn

    async def get_pool(_self: OracleBackend) -> Any:
        return _Pool()

    async def ensure_table(_self: OracleBackend) -> None:
        return None

    monkeypatch.setattr(OracleBackend, "_get_pool", get_pool)
    monkeypatch.setattr(OracleBackend, "_ensure_table", ensure_table)
    return OracleBackend(dsn="stub", user="u", password="p")  # noqa: S106


async def test_mysql_metadata_query_and_vacuum_are_confined_in_the_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _Cursor()
    checkpointer = StorageBackendAdapter(_mysql(monkeypatch, cursor), scope=ODD)

    await checkpointer.query_by_metadata("owner", "ann", limit=7)
    await checkpointer.vacuum(older_than_days=30)

    query_sql, query_params = cursor.calls[0]
    assert "AND thread_id LIKE %s ESCAPE '!'" in query_sql
    assert query_sql.index("ESCAPE '!'") < query_sql.index("LIMIT %s"), "binds stay in order"
    assert tuple(query_params) == (json.dumps({"owner": "ann"}), ODD_PATTERN, 7)

    vacuum_sql, vacuum_params = cursor.calls[1]
    assert vacuum_sql.startswith("DELETE FROM")
    assert "AND thread_id LIKE %s ESCAPE '!'" in vacuum_sql
    assert tuple(vacuum_params) == (30, ODD_PATTERN)


async def test_mysql_search_data_takes_a_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _Cursor()

    await _mysql(monkeypatch, cursor).search_data("agent_id", "a-1", scope=APP)

    sql, params = cursor.calls[0]
    assert "AND thread_id LIKE %s ESCAPE '!' AND thread_id NOT LIKE %s ESCAPE '!'" in sql
    assert tuple(params)[1:3] == ("app=billing/%", "app=billing/user=%")


async def test_oracle_search_query_and_vacuum_are_confined_in_the_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _Cursor()
    checkpointer = StorageBackendAdapter(_oracle(monkeypatch, cursor), scope=ODD)

    await checkpointer.search("needle")
    await checkpointer.query_by_metadata("owner", "ann")
    await checkpointer.vacuum(older_than_days=30)

    assert len(cursor.calls) == 3
    for sql, binds in cursor.calls:
        assert "AND thread_id LIKE :scope_0 ESCAPE '!'" in sql, sql
        assert binds["scope_0"] == ODD_PATTERN
    assert cursor.calls[2][0].startswith("DELETE FROM")


async def test_oracle_unscoped_statements_exclude_every_scoped_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _Cursor()
    checkpointer = StorageBackendAdapter(_oracle(monkeypatch, cursor))

    await checkpointer.search("needle")

    sql, binds = cursor.calls[0]
    assert (
        "thread_id NOT LIKE :scope_0 ESCAPE '!' AND thread_id NOT LIKE :scope_1 ESCAPE '!'" in sql
    )
    assert (binds["scope_0"], binds["scope_1"]) == ("app=%", "user=%")


async def test_oracle_vacuum_with_no_scope_keeps_its_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = _Cursor()
    checkpointer = StorageBackendAdapter(_oracle(monkeypatch, cursor))

    await checkpointer.vacuum(older_than_days=30)

    sql, binds = cursor.calls[0]
    assert "thread_id" not in sql
    assert binds == {"days": 30}


async def test_pg_checkpointer_query_and_vacuum_are_confined_in_the_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("asyncpg")
    from locus.memory.backends import PgCheckpointer  # noqa: PLC0415

    conn = _PgConn()

    async def get_pool(_self: Any) -> _PgPool:
        return _PgPool(conn)

    monkeypatch.setattr(PgCheckpointer, "_get_pool", get_pool)
    checkpointer = PgCheckpointer("postgresql://stub", scope=ODD)

    await checkpointer.query_by_metadata("owner", "ann", limit=7)
    query_sql, query_args = conn.last()
    await checkpointer.vacuum(older_than_days=30)
    vacuum_sql, vacuum_args = conn.last()

    assert "AND thread_id LIKE $4 ESCAPE '!'" in query_sql
    assert query_args == ("default", json.dumps({"owner": "ann"}), 7, ODD_PATTERN)
    # Both the rows deleted and the threads judged old are the scope's.
    assert vacuum_sql.count("thread_id LIKE $3 ESCAPE '!'") == 2
    assert vacuum_args == ("default", 30, ODD_PATTERN)


async def test_pg_checkpointer_view_scope_reaches_the_statement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("asyncpg")
    from locus.memory.backends import PgCheckpointer  # noqa: PLC0415

    conn = _PgConn()

    async def get_pool(_self: Any) -> _PgPool:
        return _PgPool(conn)

    monkeypatch.setattr(PgCheckpointer, "_get_pool", get_pool)
    checkpointer = PgCheckpointer("postgresql://stub")

    await checkpointer.with_scope(ANN).vacuum(older_than_days=30)
    scoped_sql, scoped_args = conn.last()
    await checkpointer.vacuum(older_than_days=30)
    plain_sql, plain_args = conn.last()

    assert scoped_args == ("default", 30, f"{ANN_PREFIX}%")
    assert "thread_id LIKE" in scoped_sql
    # No scope anywhere: the tenant's own sweep, as before.
    assert "LIKE" not in plain_sql
    assert plain_args == ("default", 30)


class _OpenSearchClient:
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []

    async def search(self, *, index: str, body: dict[str, Any]) -> dict[str, Any]:
        self.bodies.append(body)
        return {"hits": {"hits": []}}


def _opensearch(client: _OpenSearchClient) -> OpenSearchBackend:
    backend = OpenSearchBackend(hosts=["localhost:9200"])
    backend._client = client  # type: ignore[assignment]
    backend._initialized = True
    return backend


async def test_opensearch_queries_filter_on_the_scope_prefix() -> None:
    client = _OpenSearchClient()
    checkpointer = StorageBackendAdapter(_opensearch(client), scope=APP)

    await checkpointer.search("needle")
    await checkpointer.query_by_metadata("owner", "ann")

    assert len(client.bodies) == 2
    for body in client.bodies:
        query = body["query"]["bool"]
        assert query["filter"] == [{"prefix": {"thread_id": "app=billing/"}}]
        assert query["must_not"] == [{"prefix": {"thread_id": "app=billing/user="}}]
    assert client.bodies[0]["query"]["bool"]["must"] == [
        {"multi_match": {"query": "needle", "fields": ["data_json", "thread_id"]}}
    ]


async def test_opensearch_unscoped_queries_exclude_every_scoped_document() -> None:
    client = _OpenSearchClient()
    checkpointer = StorageBackendAdapter(_opensearch(client))

    await checkpointer.search("needle")

    query = client.bodies[0]["query"]["bool"]
    assert query["must_not"] == [
        {"prefix": {"thread_id": "app="}},
        {"prefix": {"thread_id": "user="}},
    ]
