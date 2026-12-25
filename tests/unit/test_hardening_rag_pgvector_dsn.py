# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``PgVectorStore`` hands its connection settings to the driver one by one.

The store used to paste host, user, password and database into a
``postgresql://`` URL. A password or user name holding a character the URL
syntax gives a meaning to (``@``, ``/``, ``:``, ``#``, ``?``) then changed how
the URL was read: the driver could be pointed at another host, or sent a
different password. Passing each setting as its own argument leaves nothing
to parse.

``asyncpg.create_pool`` is replaced by a recorder, so nothing connects.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.rag.stores.pgvector import PgVectorStore


#: A made-up password built from the characters a URL treats as syntax.
AWKWARD_PASSWORD = "p@ss/w:rd#1?x=y"  # noqa: S105


@pytest.fixture
def pool_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    """Record how ``asyncpg.create_pool`` is called and return a stand-in pool."""
    asyncpg = pytest.importorskip("asyncpg")
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def fake_create_pool(*args: Any, **kwargs: Any) -> object:
        calls.append((args, kwargs))
        return object()

    monkeypatch.setattr(asyncpg, "create_pool", fake_create_pool)
    return calls


async def test_settings_reach_the_driver_unchanged(
    pool_calls: list[tuple[tuple[Any, ...], dict[str, Any]]],
) -> None:
    store = PgVectorStore(
        host="db.internal",
        port=6432,
        database="kb/main",
        user="app@team",
        password=AWKWARD_PASSWORD,
    )

    await store._get_pool()

    ((args, kwargs),) = pool_calls
    assert args == (), "no URL is assembled from the separate settings"
    assert kwargs["host"] == "db.internal"
    assert kwargs["port"] == 6432
    assert kwargs["database"] == "kb/main"
    assert kwargs["user"] == "app@team"
    assert kwargs["password"] == AWKWARD_PASSWORD
    assert (kwargs["min_size"], kwargs["max_size"]) == (1, 10)


async def test_an_unset_password_leaves_the_drivers_own_lookup_in_place(
    pool_calls: list[tuple[tuple[Any, ...], dict[str, Any]]],
) -> None:
    """``None`` lets the driver read ``PGPASSWORD`` or the password file, as a URL did."""
    store = PgVectorStore(host="localhost", database="kb", user="app")

    await store._get_pool()

    ((_, kwargs),) = pool_calls
    assert kwargs["password"] is None


async def test_a_dsn_the_caller_wrote_is_passed_through(
    pool_calls: list[tuple[tuple[Any, ...], dict[str, Any]]],
) -> None:
    dsn = "postgresql://app:fake-password@db.internal:5432/kb"
    store = PgVectorStore(dsn=dsn)

    await store._get_pool()

    ((args, kwargs),) = pool_calls
    assert args == (dsn,)
    assert set(kwargs) == {"min_size", "max_size"}
