# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Chroma vector store.

Backed by ``chromadb``. Defaults to an **ephemeral in-memory** client
(no server, no disk) which makes it a free, offline test target; pass
``persist_directory`` for an on-disk embedded store, or ``host``/``port``
to talk to a Chroma server. The connection to a server on another machine
uses TLS unless ``ssl=False`` is passed.

Chroma's embedded client is synchronous, so each call is dispatched to a
threadpool via :func:`asyncio.to_thread` to keep the store awaitable
alongside the async embedder / retriever.

.. warning::
    If you point ``host``/``port`` at a **self-hosted Chroma server**, be
    aware of CVE-2026-45829 (GHSA-f4j7-r4q5-qw2c): a pre-authentication
    code-injection in the Chroma server's collections endpoint, with no
    patched release at the time of writing. This store only ever acts as a
    client — the embedded/ephemeral modes never run that server code — but a
    server you operate must not be reachable by untrusted callers.

Usage::

    from locus.rag.stores import ChromaVectorStore

    store = ChromaVectorStore()  # in-memory
    store = ChromaVectorStore(persist_directory="./chroma")  # on-disk
"""

from __future__ import annotations

import asyncio
from typing import Any

from locus.rag.stores._transport import tls_by_default
from locus.rag.stores.base import (
    BaseVectorStore,
    Document,
    SearchResult,
    VectorStoreConfig,
    equality_filter_items,
)


# Chroma metadata values must be scalars.
_SCALAR = (str, int, float, bool)


def build_where(metadata_filter: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compile an equality metadata filter into a Chroma ``where`` document.

    ``{"tenant": "acme"}`` becomes ``{"tenant": {"$eq": "acme"}}``; several
    keys are joined with ``$and``, the one form Chroma accepts for more than
    one condition. Chroma reads a key that starts with ``$`` and a mapping in
    a value position as operators, so both are refused: a filter value is
    compared, never interpreted.

    Raises:
        TypeError: A value is not a ``str``, ``int``, ``float`` or ``bool``.
        ValueError: A key starts with ``$``.
    """
    clauses: list[dict[str, Any]] = []
    for key, value in equality_filter_items(metadata_filter):
        if key.startswith("$"):
            raise ValueError(
                f"metadata_filter key {key!r} is a Chroma operator; "
                "a filter names metadata keys only"
            )
        clauses.append({key: {"$eq": value}})
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class ChromaVectorStore(BaseVectorStore):
    """Vector store backed by Chroma.

    Args:
        dimension: Embedding dimension (advertised in ``config``; Chroma
            itself infers it from the first vector added).
        collection_name: Chroma collection. Defaults to ``"locus"``.
        distance_metric: ``cosine`` (default), ``l2``, or ``dot_product``
            — mapped to Chroma's ``hnsw:space``.
        persist_directory: On-disk path for a ``PersistentClient``. When
            ``None`` (default) an in-memory ``EphemeralClient`` is used.
        host: Chroma server host (uses ``HttpClient`` when set).
        port: Chroma server port.
        ssl: Use TLS for the connection to ``host``. ``None`` (default)
            uses TLS unless ``host`` is this machine (``localhost`` or a
            loopback address) or is written as an ``http://`` URL. Pass
            ``False`` to reach another machine over plain HTTP.
        _client: Injection seam for tests — a pre-built Chroma client
            bypasses the lazy import.
    """

    _SPACE_MAP = {
        "cosine": "cosine",
        "l2": "l2",
        "euclidean": "l2",
        "dot_product": "ip",
        "dot": "ip",
    }

    def __init__(
        self,
        dimension: int = 1024,
        collection_name: str = "locus",
        distance_metric: str = "cosine",
        *,
        persist_directory: str | None = None,
        host: str | None = None,
        port: int = 8000,
        ssl: bool | None = None,
        _client: Any = None,
    ) -> None:
        self._dimension = dimension
        self._collection_name = collection_name
        self._distance_metric = distance_metric
        self._persist_directory = persist_directory
        self._host = host
        self._port = port
        if ssl is None:
            ssl = host is not None and tls_by_default([host])
        self._ssl = ssl
        self._client_override = _client
        self._client: Any = None
        self._collection: Any = None

    @property
    def config(self) -> VectorStoreConfig:
        return VectorStoreConfig(
            dimension=self._dimension,
            distance_metric=self._distance_metric,
            index_type="hnsw",
        )

    def _get_collection(self) -> Any:
        if self._collection is not None:
            return self._collection
        if self._client_override is not None:
            client = self._client_override
        elif self._client is not None:
            client = self._client
        else:
            try:
                import chromadb  # noqa: PLC0415
            except ImportError as e:
                raise ImportError(
                    'chromadb is not installed. Install with: pip install "locus-sdk[chroma]"'
                ) from e
            if self._host is not None:
                client = chromadb.HttpClient(host=self._host, port=self._port, ssl=self._ssl)
            elif self._persist_directory is not None:
                client = chromadb.PersistentClient(path=self._persist_directory)
            else:
                client = chromadb.EphemeralClient()
            self._client = client
        space = self._SPACE_MAP.get(self._distance_metric, "cosine")
        self._collection = client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": space},
        )
        return self._collection

    @staticmethod
    def _clean_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in metadata.items() if isinstance(v, _SCALAR)}

    def _add_sync(self, documents: list[Document]) -> list[str]:
        collection = self._get_collection()
        ids, embeddings, contents, metadatas = [], [], [], []
        for doc in documents:
            if doc.embedding is None:
                raise ValueError("Document must have an embedding")
            ids.append(doc.id)
            embeddings.append(doc.embedding)
            contents.append(doc.content)
            meta = self._clean_metadata(doc.metadata)
            meta["_content_type"] = doc.content_type
            metadatas.append(meta)
        collection.upsert(ids=ids, embeddings=embeddings, documents=contents, metadatas=metadatas)
        return ids

    async def add(self, document: Document) -> str:
        ids = await self.add_batch([document])
        return ids[0]

    async def add_batch(self, documents: list[Document]) -> list[str]:
        if not documents:
            return []
        return await asyncio.to_thread(self._add_sync, documents)

    def _to_document(self, doc_id: str, content: str, embedding: Any, meta: dict) -> Document:
        meta = dict(meta or {})
        content_type = meta.pop("_content_type", "text")
        return Document(
            id=doc_id,
            content=content,
            embedding=list(embedding) if embedding is not None else None,
            metadata=meta,
            content_type=content_type,
        )

    def _get_sync(self, doc_id: str) -> Document | None:
        collection = self._get_collection()
        result = collection.get(ids=[doc_id], include=["embeddings", "documents", "metadatas"])
        if not result["ids"]:
            return None
        embeddings = result.get("embeddings")
        embedding = embeddings[0] if embeddings is not None and len(embeddings) else None
        metadatas = result.get("metadatas") or [{}]
        return self._to_document(
            result["ids"][0], result["documents"][0], embedding, metadatas[0] or {}
        )

    async def get(self, doc_id: str) -> Document | None:
        return await asyncio.to_thread(self._get_sync, doc_id)

    def _delete_sync(self, doc_id: str) -> bool:
        collection = self._get_collection()
        existing = collection.get(ids=[doc_id])
        if not existing["ids"]:
            return False
        collection.delete(ids=[doc_id])
        return True

    async def delete(self, doc_id: str) -> bool:
        return await asyncio.to_thread(self._delete_sync, doc_id)

    def _search_sync(
        self,
        query_embedding: list[float],
        limit: int,
        threshold: float | None,
        metadata_filter: dict[str, Any] | None,
    ) -> list[SearchResult]:
        # Compile the filter before touching the collection: a refused filter
        # must not reach the server in any form.
        where = build_where(metadata_filter)
        collection = self._get_collection()
        result = collection.query(
            query_embeddings=[query_embedding],
            n_results=limit,
            where=where,
            include=["documents", "metadatas", "distances", "embeddings"],
        )
        ids = result["ids"][0]
        documents = result["documents"][0]
        distances = result["distances"][0]
        metadatas = result.get("metadatas", [[{}] * len(ids)])[0]
        embeddings = result.get("embeddings")
        emb_row = embeddings[0] if embeddings is not None and len(embeddings) else None

        results: list[SearchResult] = []
        for i, doc_id in enumerate(ids):
            distance = float(distances[i])
            # Chroma cosine/l2 are distances (lower = closer). Map to a
            # similarity-ish score in [0,1] for cosine.
            score = 1.0 - distance if self._distance_metric == "cosine" else 1.0 / (1.0 + distance)
            if threshold is not None and score < threshold:
                continue
            emb = emb_row[i] if emb_row is not None else None
            results.append(
                SearchResult(
                    document=self._to_document(
                        doc_id, documents[i], emb, (metadatas[i] if metadatas else {}) or {}
                    ),
                    score=score,
                    distance=distance,
                )
            )
        return results

    async def search(
        self,
        query_embedding: list[float],
        limit: int = 10,
        threshold: float | None = None,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        return await asyncio.to_thread(
            self._search_sync, query_embedding, limit, threshold, metadata_filter
        )

    async def count(self) -> int:
        return await asyncio.to_thread(lambda: int(self._get_collection().count()))

    def _clear_sync(self) -> int:
        collection = self._get_collection()
        n = int(collection.count())
        client = self._client_override or self._client
        client.delete_collection(name=self._collection_name)
        self._collection = None
        return n

    async def clear(self) -> int:
        return await asyncio.to_thread(self._clear_sync)
