# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Redis vector store keeps one tenant's rows out of another's results.

Three rules are pinned here, each on a fake client that records the commands
it is sent:

* A ``TAG`` filter matches the whole stored value. Redis splits a tag field
  on a separator (a comma unless the schema says otherwise), so a stored
  value could match a filter for just one of its parts.
* An index belongs to one key prefix. An index that already exists under the
  same name but covers another prefix is refused instead of being searched.
* ``clear()`` removes this store's keys only, whatever characters the prefix
  contains.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from locus.rag.stores.base import Document
from locus.rag.stores.redis import RedisVectorStore, pack_vector


class _FakeRedis:
    """Answers ``FT.INFO`` and ``FT.SEARCH`` from canned replies and records the rest."""

    def __init__(self, info: Any = None) -> None:
        #: ``None`` means the index does not exist yet.
        self.info = info
        self.commands: list[tuple[Any, ...]] = []
        self.search_reply: list[Any] = [0]
        self.scan_patterns: list[str] = []
        self.written: list[dict[str, Any]] = []

    async def execute_command(self, *args: Any) -> Any:
        self.commands.append(args)
        if args[0] == "FT.INFO":
            if self.info is None:
                raise Exception("Unknown index name")  # noqa: TRY002 - the server's own text
            return self.info
        if args[0] == "FT.CREATE":
            self.info = _info_resp2(args[args.index("PREFIX") + 2])
            return b"OK"
        if args[0] == "FT.SEARCH":
            return self.search_reply
        raise AssertionError(f"unexpected command {args[0]}")

    def pipeline(self, transaction: bool = False) -> _FakeRedis:
        return self

    def delete(self, *keys: Any) -> None:
        return None

    def hset(self, key: str, mapping: dict[str, Any]) -> None:
        self.written.append(mapping)

    async def execute(self) -> None:
        return None

    async def scan(self, cursor: int = 0, match: str = "*", count: int = 10) -> tuple[int, list]:
        self.scan_patterns.append(match)
        return 0, []


def _info_resp2(prefix: str) -> list[Any]:
    """``FT.INFO`` the way the default protocol returns it: flat name/value lists."""
    return [
        b"index_name",
        b"t",
        b"index_options",
        [],
        b"index_definition",
        [b"key_type", b"HASH", b"prefixes", [prefix.encode()], b"default_score", b"1"],
        b"attributes",
        [],
    ]


def _info_resp3(prefix: str) -> dict[Any, Any]:
    """``FT.INFO`` the way protocol 3 returns it: maps."""
    return {
        b"index_name": b"t",
        b"index_definition": {b"key_type": b"HASH", b"prefixes": [prefix.encode()]},
        b"attributes": [],
    }


def _hit(doc_id: str, meta: dict[str, Any]) -> list[Any]:
    return [
        f"t:doc:{doc_id}".encode(),
        [
            b"doc_id",
            doc_id.encode(),
            b"content",
            b"text",
            b"metadata_json",
            json.dumps(meta).encode(),
            b"embedding",
            pack_vector([1.0, 0.0, 0.0]),
            b"vector_distance",
            b"0.1",
        ],
    ]


def _reply(*hits: list[Any]) -> list[Any]:
    reply: list[Any] = [len(hits)]
    for hit in hits:
        reply.extend(hit)
    return reply


def _store(fake: _FakeRedis, **kwargs: Any) -> RedisVectorStore:
    return RedisVectorStore(dimension=3, index_name="t", _client=fake, **kwargs)


# ------------------------------------------------------------- tag separator


def test_tag_fields_declare_a_separator_no_ordinary_value_contains() -> None:
    from locus.rag.stores.redis import TAG_SEPARATOR

    args = _store(_FakeRedis(), metadata_fields=["tenant"]).schema_args()
    at = args.index("meta_tenant")
    assert args[at + 1 : at + 5] == ["TAG", "SEPARATOR", TAG_SEPARATOR, "CASESENSITIVE"]
    # One byte, as the schema requires, and not the default comma.
    assert len(TAG_SEPARATOR.encode()) == 1
    assert TAG_SEPARATOR != ","


async def test_a_value_that_only_contains_the_filter_value_is_not_a_match() -> None:
    """An index made before the separator was declared still splits on commas."""
    fake = _FakeRedis(_info_resp2("t:doc:"))
    fake.search_reply = _reply(
        _hit("shared", {"tenant": "acme,globex"}), _hit("own", {"tenant": "acme"})
    )
    store = _store(fake, metadata_fields=["tenant"])

    results = await store.search([1.0, 0.0, 0.0], limit=5, metadata_filter={"tenant": "acme"})

    assert [r.document.id for r in results] == ["own"]


async def test_an_indexed_filter_still_compares_numbers_and_booleans_by_value() -> None:
    fake = _FakeRedis(_info_resp2("t:doc:"))
    fake.search_reply = _reply(_hit("a", {"year": 2026, "open": True}))
    store = _store(fake, metadata_fields=["year", "open"])

    results = await store.search(
        [1.0, 0.0, 0.0], limit=5, metadata_filter={"year": 2026, "open": True}
    )

    assert [r.document.id for r in results] == ["a"]


async def test_a_value_holding_the_separator_is_refused_on_write() -> None:
    from locus.rag.stores.redis import TAG_SEPARATOR

    fake = _FakeRedis()
    store = _store(fake, metadata_fields=["tenant"])
    document = Document(
        id="a",
        content="x",
        embedding=[1.0, 0.0, 0.0],
        metadata={"tenant": f"acme{TAG_SEPARATOR}globex"},
    )
    with pytest.raises(ValueError, match="tag separator"):
        await store.add(document)
    assert fake.written == []


# ------------------------------------------------------- one index, one prefix


@pytest.mark.parametrize("info", [_info_resp2("other:doc:"), _info_resp3("other:doc:")])
async def test_an_index_that_covers_another_prefix_is_refused(info: Any) -> None:
    fake = _FakeRedis(info)
    store = _store(fake, key_prefix="mine:doc:")

    with pytest.raises(ValueError, match="other:doc:"):
        await store.search([1.0, 0.0, 0.0])

    assert [command[0] for command in fake.commands] == ["FT.INFO"]


@pytest.mark.parametrize("info", [_info_resp2("mine:doc:"), _info_resp3("mine:doc:")])
async def test_an_index_over_the_same_prefix_is_used(info: Any) -> None:
    fake = _FakeRedis(info)
    store = _store(fake, key_prefix="mine:doc:")

    assert await store.search([1.0, 0.0, 0.0]) == []
    assert [command[0] for command in fake.commands] == ["FT.INFO", "FT.SEARCH"]


async def test_a_new_index_is_created_over_this_stores_prefix() -> None:
    fake = _FakeRedis()
    store = _store(fake, key_prefix="mine:doc:")

    await store.search([1.0, 0.0, 0.0])

    create = next(command for command in fake.commands if command[0] == "FT.CREATE")
    assert create[create.index("PREFIX") + 1 : create.index("PREFIX") + 3] == ("1", "mine:doc:")


# ------------------------------------------------------------------- clear()


async def test_clear_matches_the_prefix_literally() -> None:
    fake = _FakeRedis(_info_resp2("kb[1]*?:"))
    store = _store(fake, key_prefix="kb[1]*?:")

    await store.clear()

    assert fake.scan_patterns == ["kb\\[1\\]\\*\\?:*"]
