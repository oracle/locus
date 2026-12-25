# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``metadata_filter`` is an exact equality match, whatever the caller passes.

A filter is how an application keeps one tenant's documents apart from
another's, and its values often come from a request. These tests pin that a
filter value is compared, never interpreted: a mapping is refused instead of
being read as a query operator, and a string matches the whole stored value
instead of one of its words.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from locus.rag.stores.base import Document
from locus.rag.stores.elasticsearch import build_filter_clauses
from locus.rag.stores.mongodb import MongoDBAtlasVectorStore
from locus.rag.stores.opensearch import OpenSearchVectorStore


# --------------------------------------------------------------- shared rule


def test_equality_filter_items_accepts_scalars_in_order() -> None:
    from locus.rag.stores.base import equality_filter_items

    items = equality_filter_items({"tenant": "acme", "year": 2026, "open": True, "score": 0.5})
    assert items == [("tenant", "acme"), ("year", 2026), ("open", True), ("score", 0.5)]
    assert equality_filter_items(None) == []
    assert equality_filter_items({}) == []


@pytest.mark.parametrize(
    "value",
    [{"$ne": "acme"}, ["acme", "globex"], ("acme",), None, {"value": "acme", "boost": 2}],
)
def test_equality_filter_items_refuses_non_scalar_values(value: Any) -> None:
    from locus.rag.stores.base import equality_filter_items

    with pytest.raises(TypeError, match="metadata_filter\\['tenant'\\]"):
        equality_filter_items({"tenant": value})


def test_equality_filter_items_refuses_non_string_keys() -> None:
    from locus.rag.stores.base import equality_filter_items

    with pytest.raises(TypeError, match="keys must be strings"):
        equality_filter_items({1: "acme"})  # type: ignore[dict-item]


# -------------------------------------------------------------------- Chroma


class _RecordingCollection:
    """Stands in for a Chroma collection and records the ``where`` it is given."""

    def __init__(self) -> None:
        self.where: Any = "never queried"

    def query(self, **kwargs: Any) -> dict[str, Any]:
        self.where = kwargs["where"]
        return {"ids": [[]], "documents": [[]], "distances": [[]], "metadatas": [[]]}


class _RecordingClient:
    def __init__(self) -> None:
        self.collection = _RecordingCollection()

    def get_or_create_collection(self, **kwargs: Any) -> _RecordingCollection:
        return self.collection


def _recording_chroma() -> tuple[Any, _RecordingCollection]:
    from locus.rag.stores.chroma import ChromaVectorStore

    client = _RecordingClient()
    return ChromaVectorStore(dimension=3, _client=client), client.collection


async def test_chroma_wraps_each_value_in_an_equality_match() -> None:
    store, collection = _recording_chroma()
    await store.search([1.0, 0.0, 0.0], metadata_filter={"tenant": "acme"})
    assert collection.where == {"tenant": {"$eq": "acme"}}


async def test_chroma_joins_several_keys_with_and() -> None:
    store, collection = _recording_chroma()
    await store.search([1.0, 0.0, 0.0], metadata_filter={"tenant": "acme", "year": 2026})
    assert collection.where == {"$and": [{"tenant": {"$eq": "acme"}}, {"year": {"$eq": 2026}}]}


async def test_chroma_passes_no_where_without_a_filter() -> None:
    store, collection = _recording_chroma()
    await store.search([1.0, 0.0, 0.0])
    assert collection.where is None


async def test_chroma_refuses_an_operator_as_a_value() -> None:
    store, collection = _recording_chroma()
    with pytest.raises(TypeError, match="metadata_filter\\['tenant'\\]"):
        await store.search([1.0, 0.0, 0.0], metadata_filter={"tenant": {"$ne": "acme"}})
    assert collection.where == "never queried"


@pytest.mark.parametrize("key", ["$or", "$and", "$contains"])
async def test_chroma_refuses_an_operator_as_a_key(key: str) -> None:
    store, collection = _recording_chroma()
    with pytest.raises(ValueError, match="operator"):
        await store.search([1.0, 0.0, 0.0], metadata_filter={key: "acme"})
    assert collection.where == "never queried"


async def test_chroma_filter_stays_inside_the_tenant_on_a_real_collection() -> None:
    """End to end on the in-memory client: the other tenant's row never comes back."""
    pytest.importorskip("chromadb")
    from locus.rag.stores.chroma import ChromaVectorStore

    store = ChromaVectorStore(dimension=3, collection_name=f"t_{uuid.uuid4().hex}")
    await store.add_batch(
        [
            Document(
                id="a",
                content="acme note",
                embedding=[1.0, 0.0, 0.0],
                metadata={"tenant": "acme", "topic": "x"},
            ),
            Document(
                id="b",
                content="globex note",
                embedding=[0.9, 0.1, 0.0],
                metadata={"tenant": "globex", "topic": "x"},
            ),
        ]
    )

    with pytest.raises(TypeError):
        await store.search([1.0, 0.0, 0.0], metadata_filter={"tenant": {"$ne": "acme"}})

    one_key = await store.search([1.0, 0.0, 0.0], metadata_filter={"tenant": "acme"})
    assert [r.document.id for r in one_key] == ["a"]
    two_keys = await store.search(
        [1.0, 0.0, 0.0], metadata_filter={"tenant": "globex", "topic": "x"}
    )
    assert [r.document.id for r in two_keys] == ["b"]


# ---------------------------------------------------------------- OpenSearch

#: What OpenSearch's default dynamic mapping makes of a string: an analysed
#: ``text`` field with an exact ``keyword`` sub-field. An index created by an
#: earlier release has this shape for every string metadata key.
_ANALYSED_STRING = {"type": "text", "fields": {"keyword": {"type": "keyword"}}}


class _Indices:
    def __init__(self, metadata_properties: dict[str, Any] | None) -> None:
        self.metadata_properties = metadata_properties
        self.created: dict[str, Any] | None = None
        self.mapping_calls = 0

    async def exists(self, *, index: str) -> bool:
        return self.metadata_properties is not None

    async def create(self, *, index: str, body: dict[str, Any]) -> None:
        self.created = body
        self.metadata_properties = {}

    async def get_mapping(self, *, index: str) -> dict[str, Any]:
        self.mapping_calls += 1
        metadata: dict[str, Any] = {"type": "object"}
        if self.metadata_properties:
            metadata["properties"] = self.metadata_properties
        return {index: {"mappings": {"properties": {"metadata": metadata}}}}


class _FakeOpenSearch:
    def __init__(self, metadata_properties: dict[str, Any] | None) -> None:
        self.indices = _Indices(metadata_properties)
        self.bodies: list[dict[str, Any]] = []

    async def search(self, *, index: str, body: dict[str, Any]) -> dict[str, Any]:
        self.bodies.append(body)
        return {"hits": {"hits": []}}


def _opensearch(
    metadata_properties: dict[str, Any] | None,
) -> tuple[OpenSearchVectorStore, _FakeOpenSearch]:
    fake = _FakeOpenSearch(metadata_properties)
    store = OpenSearchVectorStore(dimension=2, index_name="t", use_ssl=False)
    store._client = fake  # externally assigned: loop_bound leaves it alone
    return store, fake


def _term_clauses(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The ``term`` clauses of a search body, wherever the store put them."""
    boolean = body["query"]["bool"]
    clauses = list(boolean.get("filter", [])) + list(boolean.get("must", []))
    return [clause for clause in clauses if "term" in clause]


async def test_opensearch_new_index_maps_metadata_strings_as_keywords() -> None:
    store, fake = _opensearch(None)
    await store.search([1.0, 0.0])
    assert fake.indices.created is not None
    templates = fake.indices.created["mappings"]["dynamic_templates"]
    (template,) = [next(iter(entry.values())) for entry in templates]
    assert template["path_match"] == "metadata.*"
    assert template["match_mapping_type"] == "string"
    assert template["mapping"]["type"] == "keyword"


async def test_opensearch_filters_on_the_keyword_field_of_a_new_index() -> None:
    store, fake = _opensearch({"tenant": {"type": "keyword"}})
    await store.search([1.0, 0.0], metadata_filter={"tenant": "acme"})
    assert _term_clauses(fake.bodies[-1]) == [{"term": {"metadata.tenant": "acme"}}]


async def test_opensearch_filters_on_the_keyword_sub_field_of_an_earlier_index() -> None:
    """An analysed ``text`` field matches single words; its ``.keyword`` twin is exact."""
    store, fake = _opensearch({"tenant": _ANALYSED_STRING})
    await store.search([1.0, 0.0], metadata_filter={"tenant": "acme"})
    assert _term_clauses(fake.bodies[-1]) == [{"term": {"metadata.tenant.keyword": "acme"}}]


async def test_opensearch_hybrid_lexical_leg_uses_the_same_exact_field() -> None:
    store, fake = _opensearch({"tenant": _ANALYSED_STRING})
    await store.hybrid_search("refund", [1.0, 0.0], metadata_filter={"tenant": "acme"})
    expected = [{"term": {"metadata.tenant.keyword": "acme"}}]
    assert [_term_clauses(body) for body in fake.bodies] == [expected, expected]
    # The mapping is read once per key, not once per request.
    assert fake.indices.mapping_calls == 1


async def test_opensearch_refuses_a_text_field_with_no_exact_twin() -> None:
    store, fake = _opensearch({"tenant": {"type": "text"}})
    with pytest.raises(ValueError, match="analysed text"):
        await store.search([1.0, 0.0], metadata_filter={"tenant": "acme"})
    assert fake.bodies == []


async def test_opensearch_numeric_and_nested_keys_resolve_through_the_mapping() -> None:
    store, fake = _opensearch(
        {"year": {"type": "long"}, "owner": {"properties": {"team": _ANALYSED_STRING}}}
    )
    await store.search([1.0, 0.0], metadata_filter={"year": 2026, "owner.team": "ops"})
    assert _term_clauses(fake.bodies[-1]) == [
        {"term": {"metadata.year": 2026}},
        {"term": {"metadata.owner.team.keyword": "ops"}},
    ]


async def test_opensearch_refuses_a_mapping_as_a_value() -> None:
    store, fake = _opensearch({"tenant": {"type": "keyword"}})
    with pytest.raises(TypeError, match="metadata_filter\\['tenant'\\]"):
        await store.search([1.0, 0.0], metadata_filter={"tenant": {"value": "x", "boost": 9}})
    assert fake.bodies == []


# ------------------------------------------------------------- Elasticsearch


def test_elasticsearch_refuses_a_mapping_as_a_value() -> None:
    with pytest.raises(TypeError, match="metadata_filter\\['tenant'\\]"):
        build_filter_clauses({"tenant": {"value": "x", "boost": 9}})
    assert build_filter_clauses({"tenant": "acme"}) == [{"term": {"metadata.tenant": "acme"}}]


# ------------------------------------------------------------------- MongoDB


class _FakeMongoCollection:
    """Records the query documents the store sends."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, Any]] = []

    async def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        self.queries.append(("find_one", query))
        return None

    async def delete_one(self, query: dict[str, Any]) -> Any:
        self.queries.append(("delete_one", query))
        return type("Result", (), {"deleted_count": 0})()

    async def replace_one(self, query: dict[str, Any], body: dict[str, Any], upsert: bool) -> None:
        self.queries.append(("replace_one", query))


def _mongo() -> tuple[MongoDBAtlasVectorStore, _FakeMongoCollection]:
    fake = _FakeMongoCollection()
    return MongoDBAtlasVectorStore(dimension=3, _collection=fake), fake


@pytest.mark.parametrize("doc_id", [{"$ne": None}, {"$gt": ""}, ["a"], 7, None])
async def test_mongodb_get_and_delete_take_a_string_id_only(doc_id: Any) -> None:
    store, fake = _mongo()
    with pytest.raises(TypeError, match="doc_id must be a string"):
        await store.get(doc_id)
    with pytest.raises(TypeError, match="doc_id must be a string"):
        await store.delete(doc_id)
    assert fake.queries == []


async def test_mongodb_add_takes_a_string_id_only() -> None:
    store, fake = _mongo()
    document = Document(id="a", content="x", embedding=[1.0, 0.0, 0.0])
    document.id = {"$ne": None}  # type: ignore[assignment]
    with pytest.raises(TypeError, match="doc_id must be a string"):
        await store.add(document)
    assert fake.queries == []


async def test_mongodb_string_ids_still_reach_the_collection() -> None:
    store, fake = _mongo()
    assert await store.get("a") is None
    assert await store.delete("a") is False
    assert fake.queries == [("find_one", {"_id": "a"}), ("delete_one", {"_id": "a"})]
