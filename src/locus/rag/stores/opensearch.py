# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""OpenSearch vector store with k-NN plugin.

Uses OpenSearch's k-NN plugin for efficient vector similarity search.
:meth:`OpenSearchVectorStore.hybrid_search` blends it with BM25 relevance
on ``content``: the two legs run as separate requests and the normalised
scores are combined client-side (see :mod:`locus.rag.stores._hybrid`), so
no search pipeline has to be configured on the cluster.

``metadata_filter`` is an exact match on the whole stored value. An index
this store creates maps every string under ``metadata`` as a ``keyword``.
An index created by an earlier release let OpenSearch analyse those strings
into words and keep the whole value in a ``.keyword`` sub-field; the store
reads the index mapping and filters on that sub-field, so such an index
keeps working without a reindex.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import BaseModel, Field, PrivateAttr, field_validator

from locus.core.loop_bound import loop_bound
from locus.models._masking import MaskedReprModel
from locus.rag.stores._hybrid import blend_hybrid
from locus.rag.stores._index_names import checked_index_name
from locus.rag.stores._transport import tls_by_default, warn_cleartext_credentials
from locus.rag.stores.base import (
    BaseVectorStore,
    Document,
    FilterValue,
    SearchResult,
    VectorStoreConfig,
    equality_filter_items,
)


if TYPE_CHECKING:
    from opensearchpy._async.client import AsyncOpenSearch


#: Longest metadata string indexed for exact matching. Lucene refuses a single
#: term over 32766 bytes; 8191 characters stay under that in any encoding. A
#: longer value is kept in the document but cannot be filtered on.
_KEYWORD_IGNORE_ABOVE = 8191


def _metadata_field_mapping(properties: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Mapping of ``metadata.<key>`` inside an index's ``properties``, if it has one.

    A dotted key names a nested object, the way OpenSearch stores it.
    """
    node: Any = properties.get("metadata")
    for part in key.split("."):
        children = node.get("properties") if isinstance(node, dict) else None
        if not isinstance(children, dict):
            return None
        node = children.get(part)
    return node if isinstance(node, dict) else None


def _exact_field(path: str, field: dict[str, Any]) -> str:
    """Name of the field that holds ``path`` whole, for an exact ``term`` match.

    Every type but ``text`` is stored whole already. A ``text`` field is
    split into words, so a ``term`` query on it would match any document
    sharing one word with the filter value; its ``keyword`` sub-field (the
    one dynamic mapping adds) is used instead.

    Raises:
        ValueError: The field is analysed text with no ``keyword`` sub-field.
    """
    if field.get("type") != "text":
        return path
    for name, sub_field in (field.get("fields") or {}).items():
        if isinstance(sub_field, dict) and sub_field.get("type") == "keyword":
            return f"{path}.{name}"
    raise ValueError(
        f"{path!r} is mapped as analysed text with no keyword sub-field, so it cannot be "
        "matched exactly. Reindex into an index that maps it as a keyword (an index "
        "created by OpenSearchVectorStore does) before filtering on it."
    )


class OpenSearchVectorConfig(MaskedReprModel):
    """Configuration for OpenSearch Vector Store.

    ``repr()`` and ``str()`` print ``http_auth`` masked and each host without
    a ``user:password@`` part.
    """

    hosts: list[str] = Field(
        default=["localhost:9200"],
        description="OpenSearch hosts",
    )
    http_auth: tuple[str, str] | None = Field(
        default=None,
        description="HTTP auth credentials (username, password)",
    )
    # Secure by default: assume the deployment terminates TLS. Flip to False
    # only for explicit local-dev / docker-compose setups (see
    # examples/docker-compose.yaml). ``OpenSearchVectorStore`` resolves an
    # unset ``use_ssl`` from the hosts before it builds this config.
    use_ssl: bool = Field(default=True, description="Use SSL/TLS")
    verify_certs: bool = Field(default=True, description="Verify SSL certificates")

    index_name: str = Field(default="locus_vectors", description="Index name")
    dimension: int = Field(default=1024, description="Vector dimension")
    distance_metric: str = Field(
        default="cosinesimil",
        description="Distance metric: cosinesimil, l2, innerproduct",
    )

    # k-NN settings
    ef_construction: int = Field(default=256, description="HNSW ef_construction")
    m: int = Field(default=16, description="HNSW M parameter")

    @field_validator("index_name")
    @classmethod
    def _names_one_index(cls, value: str) -> str:
        """The store works on one index: no wildcard, list or reserved name."""
        return checked_index_name(value)


class OpenSearchVectorStore(BaseModel, BaseVectorStore):
    """
    OpenSearch vector store with k-NN plugin.

    Uses OpenSearch's k-NN plugin for efficient approximate nearest
    neighbor search. Supports hybrid search combining vectors with
    full-text search.

    Transport: with ``use_ssl`` unset the connection uses TLS, except when
    every host is this machine (``localhost`` or a loopback address) or
    every host is written as an ``http://`` URL. Pass ``use_ssl=False`` to
    reach another machine over plain HTTP; with ``http_auth`` set that sends
    the password in clear, and the store warns once.

    Example:
        >>> store = OpenSearchVectorStore(
        ...     hosts=["localhost:9200"],
        ...     index_name="my_vectors",
        ...     dimension=1024,
        ... )
        >>> await store.add(document)
        >>> results = await store.search(query_embedding, limit=5)

    Example with authentication:
        >>> store = OpenSearchVectorStore(
        ...     hosts=["search.example.com:443"],
        ...     http_auth=("admin", "password"),
        ... )
    """

    os_config: OpenSearchVectorConfig = Field(default_factory=OpenSearchVectorConfig)
    _client: AsyncOpenSearch | None = None
    _initialized: bool = False
    # Metadata key -> the field that holds it whole (see ``_exact_metadata_field``).
    _exact_fields: dict[str, str] = PrivateAttr(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}

    def __init__(
        self,
        hosts: list[str] | None = None,
        http_auth: tuple[str, str] | None = None,
        use_ssl: bool | None = None,
        index_name: str = "locus_vectors",
        dimension: int = 1024,
        distance_metric: str = "cosinesimil",
        **kwargs: Any,
    ) -> None:
        hosts = hosts or ["localhost:9200"]
        if use_ssl is None:
            use_ssl = tls_by_default(hosts)
        if http_auth is not None and not use_ssl:
            warn_cleartext_credentials("OpenSearchVectorStore", hosts)
        os_config = OpenSearchVectorConfig(
            hosts=hosts,
            http_auth=http_auth,
            use_ssl=use_ssl,
            index_name=index_name,
            dimension=dimension,
            distance_metric=distance_metric,
            **kwargs,
        )
        super().__init__(os_config=os_config)

    @property
    def config(self) -> VectorStoreConfig:
        """Get store configuration."""
        return VectorStoreConfig(
            dimension=self.os_config.dimension,
            distance_metric=self.os_config.distance_metric,
            index_type="hnsw",
        )

    async def _get_client(self) -> AsyncOpenSearch:
        """Get or create OpenSearch client."""

        def build() -> AsyncOpenSearch:
            try:
                from opensearchpy._async.client import AsyncOpenSearch  # noqa: PLC0415
            except ImportError as e:
                raise ImportError(
                    "OpenSearchVectorStore requires 'opensearch-py[async]'. "
                    "Install with: pip install opensearch-py aiohttp"
                ) from e

            return AsyncOpenSearch(
                hosts=self.os_config.hosts,
                http_auth=self.os_config.http_auth,
                use_ssl=self.os_config.use_ssl,
                verify_certs=self.os_config.verify_certs,
            )

        # Bound to the loop that built it — see locus.core.loop_bound.
        return loop_bound(self, "_client", build)

    async def _ensure_index(self) -> None:
        """Create index if not exists."""
        if self._initialized:
            return

        client = await self._get_client()

        exists = await client.indices.exists(index=self.os_config.index_name)
        if not exists:
            # Create index with k-NN settings
            mappings = {
                "settings": {
                    "index": {
                        "knn": True,
                        "knn.algo_param.ef_search": 100,
                    }
                },
                "mappings": {
                    # Strings under ``metadata`` are indexed whole, so a
                    # ``metadata_filter`` matches the entire value. Dynamic
                    # mapping would otherwise analyse them into words.
                    "dynamic_templates": [
                        {
                            "locus_metadata_strings": {
                                "path_match": "metadata.*",
                                "match_mapping_type": "string",
                                "mapping": {
                                    "type": "keyword",
                                    "ignore_above": _KEYWORD_IGNORE_ABOVE,
                                },
                            }
                        }
                    ],
                    "properties": {
                        "id": {"type": "keyword"},
                        "content": {"type": "text"},
                        "embedding": {
                            "type": "knn_vector",
                            "dimension": self.os_config.dimension,
                            "method": {
                                "name": "hnsw",
                                "space_type": self.os_config.distance_metric,
                                "engine": "lucene",
                                "parameters": {
                                    "ef_construction": self.os_config.ef_construction,
                                    "m": self.os_config.m,
                                },
                            },
                        },
                        "metadata": {"type": "object", "enabled": True},
                        "created_at": {"type": "date"},
                    },
                },
            }

            await client.indices.create(
                index=self.os_config.index_name,
                body=mappings,
            )

        self._initialized = True

    async def _exact_metadata_field(self, client: AsyncOpenSearch, key: str) -> str:
        """Field to run an exact ``term`` match on for ``metadata.<key>``.

        Read from the index mapping the first time a key is filtered on and
        remembered afterwards. A key no document carries yet has no mapping:
        nothing can match it, and it is looked up again next time.

        Raises:
            ValueError: The key cannot be matched exactly (see
                :func:`_exact_field`), or the indices behind an alias map it
                in different ways.
        """
        known = self._exact_fields.get(key)
        if known is not None:
            return known
        path = f"metadata.{key}"
        mappings = await client.indices.get_mapping(index=self.os_config.index_name)
        fields: set[str] = set()
        for index_mapping in mappings.values():
            properties = (index_mapping.get("mappings") or {}).get("properties") or {}
            field = _metadata_field_mapping(properties, key)
            if field is not None:
                fields.add(_exact_field(path, field))
        if not fields:
            return path
        if len(fields) > 1:
            raise ValueError(
                f"{path!r} is mapped differently across the indices behind "
                f"{self.os_config.index_name!r}; it cannot be filtered on exactly."
            )
        self._exact_fields[key] = fields.pop()
        return self._exact_fields[key]

    async def _filter_clauses(
        self, client: AsyncOpenSearch, items: list[tuple[str, FilterValue]]
    ) -> list[dict[str, Any]]:
        """One exact ``term`` clause per ``(key, value)`` of a metadata filter."""
        return [
            {"term": {await self._exact_metadata_field(client, key): value}} for key, value in items
        ]

    async def add(self, document: Document) -> str:
        """Add a document."""
        await self._ensure_index()
        client = await self._get_client()

        doc_id = document.id or uuid4().hex

        if document.embedding is None:
            raise ValueError("Document must have an embedding")

        body = {
            "id": doc_id,
            "content": document.content,
            "embedding": document.embedding,
            "metadata": document.metadata,
            "created_at": document.created_at.isoformat(),
        }

        await client.index(
            index=self.os_config.index_name,
            id=doc_id,
            body=body,
            refresh=True,
        )

        return doc_id

    async def add_batch(self, documents: list[Document]) -> list[str]:
        """Add multiple documents using bulk API."""
        await self._ensure_index()
        client = await self._get_client()

        # The OpenSearch bulk API alternates control headers and source bodies;
        # both shapes are dicts with disparate value types, so widen to ``Any``.
        actions: list[dict[str, Any]] = []
        ids = []

        for doc in documents:
            doc_id = doc.id or uuid4().hex
            ids.append(doc_id)

            if doc.embedding is None:
                raise ValueError(f"Document {doc_id} must have an embedding")

            actions.append({"index": {"_index": self.os_config.index_name, "_id": doc_id}})
            actions.append(
                {
                    "id": doc_id,
                    "content": doc.content,
                    "embedding": doc.embedding,
                    "metadata": doc.metadata,
                    "created_at": doc.created_at.isoformat(),
                }
            )

        if actions:
            await client.bulk(body=actions, refresh=True)

        return ids

    async def get(self, doc_id: str) -> Document | None:
        """Get a document by ID."""
        await self._ensure_index()
        client = await self._get_client()

        try:
            result = await client.get(
                index=self.os_config.index_name,
                id=doc_id,
            )
        except Exception:  # noqa: BLE001 — vector store lookup/delete; return falsy on any failure
            return None

        source = result["_source"]
        return Document(
            id=source["id"],
            content=source["content"],
            embedding=source.get("embedding"),
            metadata=source.get("metadata", {}),
            created_at=datetime.fromisoformat(source["created_at"])
            if source.get("created_at")
            else datetime.now(UTC),
        )

    async def delete(self, doc_id: str) -> bool:
        """Delete a document."""
        await self._ensure_index()
        client = await self._get_client()

        try:
            result: dict[str, Any] = await client.delete(
                index=self.os_config.index_name,
                id=doc_id,
                refresh=True,
            )
            return result.get("result") == "deleted"
        except Exception:  # noqa: BLE001 — vector store lookup/delete; return falsy on any failure
            return False

    async def search(
        self,
        query_embedding: list[float],
        limit: int = 10,
        threshold: float | None = None,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        """Search for similar documents using k-NN."""
        filter_items = equality_filter_items(metadata_filter)
        await self._ensure_index()
        client = await self._get_client()

        # Build k-NN query
        knn_query = {
            "knn": {
                "embedding": {
                    "vector": query_embedding,
                    "k": limit,
                }
            }
        }

        # Add metadata filter if provided
        query: dict[str, Any]
        if filter_items:
            filter_clauses = await self._filter_clauses(client, filter_items)
            query = {"bool": {"must": [knn_query, *filter_clauses]}}
        else:
            query = knn_query

        result = await client.search(
            index=self.os_config.index_name,
            body={
                "size": limit,
                "query": query,
                "_source": ["id", "content", "embedding", "metadata", "created_at"],
            },
        )

        results = []
        for hit in result["hits"]["hits"]:
            source = hit["_source"]
            score = hit["_score"]

            # Normalize score to 0-1 range
            # OpenSearch k-NN scores depend on distance metric
            if self.os_config.distance_metric == "cosinesimil":
                # Cosine similarity already in 0-1 range (approximately)
                normalized_score = min(1.0, max(0.0, score))
            else:
                # For L2/innerproduct, scores can vary
                normalized_score = 1.0 / (1.0 + (1.0 / max(score, 0.001)))

            if threshold is not None and normalized_score < threshold:
                continue

            doc = Document(
                id=source["id"],
                content=source["content"],
                embedding=source.get("embedding"),
                metadata=source.get("metadata", {}),
                created_at=datetime.fromisoformat(source["created_at"])
                if source.get("created_at")
                else datetime.now(UTC),
            )

            results.append(
                SearchResult(
                    document=doc,
                    score=normalized_score,
                    distance=1.0 / max(score, 0.001) if score > 0 else float("inf"),
                )
            )

        return results

    async def hybrid_search(
        self,
        query_text: str,
        query_embedding: list[float],
        *,
        limit: int = 10,
        alpha: float = 0.5,
        threshold: float | None = None,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        """Blend k-NN similarity with BM25 ``match`` relevance on ``content``.

        Both legs fetch ``max(limit * 3, 20)`` candidates with the same
        metadata filter; scores are normalised to ``[0, 1]`` and combined as
        ``alpha * vector + (1 - alpha) * lexical``. ``alpha=1.0`` is pure
        vector search, ``alpha=0.0`` pure BM25. An empty ``query_text`` is
        answered by :meth:`search`.

        ``threshold`` applies to the blended score. When only one leg returns
        hits, that leg's scores are returned unblended, so a threshold chosen
        for vector search still keeps an exact match.
        """
        if not 0.0 <= alpha <= 1.0:
            raise ValueError(f"alpha must be in [0.0, 1.0], got {alpha}")
        filter_items = equality_filter_items(metadata_filter)
        if not query_text.strip():
            return await self.search(
                query_embedding, limit=limit, threshold=threshold, metadata_filter=metadata_filter
            )
        pool = max(limit * 3, 20)
        vector_hits = await self.search(
            query_embedding, limit=pool, metadata_filter=metadata_filter
        )

        await self._ensure_index()
        client = await self._get_client()
        must: list[dict[str, Any]] = [{"match": {"content": query_text}}]
        query: dict[str, Any] = {"bool": {"must": must}}
        if filter_items:
            query["bool"]["filter"] = await self._filter_clauses(client, filter_items)
        result = await client.search(
            index=self.os_config.index_name,
            body={
                "size": pool,
                "query": query,
                "_source": ["id", "content", "embedding", "metadata", "created_at"],
            },
        )
        lexical_hits: list[tuple[Document, float]] = []
        for hit in result["hits"]["hits"]:
            source = hit["_source"]
            doc = Document(
                id=source["id"],
                content=source["content"],
                embedding=source.get("embedding"),
                metadata=source.get("metadata", {}),
                created_at=datetime.fromisoformat(source["created_at"])
                if source.get("created_at")
                else datetime.now(UTC),
            )
            lexical_hits.append((doc, float(hit.get("_score") or 0.0)))
        return blend_hybrid(
            vector_hits, lexical_hits, alpha=alpha, limit=limit, threshold=threshold
        )

    async def count(self) -> int:
        """Count documents."""
        await self._ensure_index()
        client = await self._get_client()

        result = await client.count(index=self.os_config.index_name)
        n: int = result["count"]
        return n

    async def clear(self) -> int:
        """Delete all documents."""
        await self._ensure_index()
        client = await self._get_client()

        count = await self.count()

        # Delete by query (all documents)
        await client.delete_by_query(
            index=self.os_config.index_name,
            body={"query": {"match_all": {}}},
            refresh=True,
        )

        return count

    async def close(self) -> None:
        """Close the client."""
        if self._client:
            await self._client.close()
            self._client = None

    def __repr__(self) -> str:
        return f"OpenSearchVectorStore(index={self.os_config.index_name!r})"
