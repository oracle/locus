# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``OracleInDBChunker.chunk_column(where=...)`` takes one self-contained condition.

``where`` is SQL text that becomes part of the statement. It runs inside
parentheses, and text that could end the statement, comment out the rest of
it or step outside those parentheses is refused before anything is sent.

The database is a recording stand-in: no connection is opened.
"""

from __future__ import annotations

from typing import Any

import pytest

from locus.rag.chunkers import OracleInDBChunker


class _Cursor:
    """Records the statement and yields no rows."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    async def __aenter__(self) -> _Cursor:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def execute(self, sql: str, _binds: dict[str, Any]) -> None:
        self.statements.append(sql)

    def __aiter__(self) -> _Cursor:
        return self

    async def __anext__(self) -> Any:
        raise StopAsyncIteration


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    async def __aenter__(self) -> _Connection:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def cursor(self) -> _Cursor:
        return self._cursor


class _Pool:
    def __init__(self) -> None:
        self.cursor = _Cursor()

    def acquire(self) -> _Connection:
        return _Connection(self.cursor)


def _chunker() -> tuple[OracleInDBChunker, _Pool]:
    chunker = OracleInDBChunker(dsn="placeholder", user="app", password="placeholder")  # noqa: S106
    pool = _Pool()
    chunker._pool = pool
    return chunker, pool


async def _statement(where: str) -> str:
    """The statement ``chunk_column`` runs for ``where``, with whitespace collapsed."""
    chunker, pool = _chunker()
    async for _row in chunker.chunk_column(table_name="docs", text_column="body", where=where):
        pass
    [statement] = pool.cursor.statements
    return " ".join(statement.split())


@pytest.mark.parametrize(
    "where",
    [
        "topic = 'billing'",
        "topic IN ('billing', 'support') AND archived = 0",
        "(topic = 'a' OR topic = 'b') AND LENGTH(body) > 10",
        "title = 'it''s'",
        "note = 'a ) b'",
        "note = 'not -- a comment'",
        'src."Mixed Case" = 1',
    ],
)
async def test_one_condition_is_run_inside_parentheses(where: str) -> None:
    statement = await _statement(where)

    assert f"WHERE ({where}) ORDER BY" in statement


@pytest.mark.parametrize(
    "where",
    [
        "topic = 'x' -- rest",
        "topic = 'x' /* rest */",
        "topic = 'x') OR (1 = 1",
        "topic = 'x'))",
        "((topic = 'x')",
        "topic = 'x",
        'src."open = 1',
        "topic = q'[x]'",
        "topic = Q'[x]'",
        "topic = 'x'; x",
        "topic = 'x' \\ x",
    ],
)
async def test_text_that_is_more_than_one_condition_is_refused(where: str) -> None:
    chunker, pool = _chunker()

    with pytest.raises(ValueError, match="where clause"):
        async for _row in chunker.chunk_column(table_name="docs", text_column="body", where=where):
            pass

    assert pool.cursor.statements == [], "nothing is sent to the database"


async def test_no_condition_means_no_where_clause() -> None:
    chunker, pool = _chunker()

    async for _row in chunker.chunk_column(table_name="docs", text_column="body"):
        pass

    [statement] = pool.cursor.statements
    assert "WHERE" not in statement
