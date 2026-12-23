---
title: RAG agents on Oracle Database 26ai
description: "Build retrieval-augmented (RAG) agents on Oracle Database 26ai vector search: embeddings, HNSW indexes, hybrid search and in-database embeddings."
---

# RAG agents on Oracle Database 26ai

Oracle Database 26ai stores vectors next to your relational data and searches
them with SQL. The SDK's `OracleVectorStore` puts that behind a retriever an
agent calls as a tool, so an agent can answer from your documents without a
separate vector database.

{{ locus_diagram rag-pipeline }}

Ingest once: load, chunk, embed and store. At run time the agent makes one tool
call: the retriever embeds the question, searches the store (here Oracle
Database 26ai), optionally reranks the hits, and returns them with their scores
and metadata.

## A retrieval agent in one block

```python
import os

from locus.agent import Agent
from locus.rag import OCIEmbeddings, OracleVectorStore, RAGRetriever

db = dict(
    dsn=os.environ["ORACLE_DSN"],
    user=os.environ["ORACLE_USER"],
    password=os.environ["ORACLE_PASSWORD"],
    wallet_location=os.environ["ORACLE_WALLET"],  # mutual TLS; omit for a TLS-only database
    wallet_password=os.environ.get("ORACLE_WALLET_PASSWORD", ""),
)
retriever = RAGRetriever(
    embedder=OCIEmbeddings(model_id="cohere.embed-v4.0"),
    store=OracleVectorStore(table_name="runbooks", dimension=1536, **db),
)
agent = Agent(model="oci:openai.gpt-oss-120b", tools=[retriever.as_tool()])
```

The store creates the table and an HNSW vector index on first use. Install
`locus-sdk[oci,oracledb]` for the OCI embeddings and the database driver.
[Oracle Database 26ai](../concepts/oracle-26ai.md) covers connecting with or
without a wallet, and what happens on a database without a vector memory pool.

## Beyond plain vector search

- **Hybrid search.** Combine vector similarity with Oracle Text keyword search,
  so exact identifiers such as error codes still match:
  [hybrid search](../concepts/rag.md#hybrid-search-vector-plus-lexical).
- **Embeddings inside the database.** Load an ONNX embedding model into the
  database and embed without the text leaving it:
  [in-database embeddings example](../notebooks/notebook_41_oracle_indb_embeddings.md).
- **Reranking.** Over-fetch candidates and reorder them with a cross-encoder:
  [reranking](../concepts/rag.md#reranking-cross-encoder).
- **Grounding as a backstop.** A poisoned document can still be retrieved;
  GSAR grounding checks the answer against the evidence:
  [RAG poisoning](../concepts/rag.md#rag-poisoning-gsar-grounding-as-the-backstop).

## The same database for agent memory

The database that holds your vectors can also hold the agent's conversation
checkpoints and long-term memory, so one Oracle Database 26ai instance backs
the whole agent: see the
[26ai checkpointer example](../notebooks/notebook_42_oracle_26ai_checkpointer.md)
and [checkpointers](../concepts/checkpointers.md).

## Go further

- [RAG](../concepts/rag.md): embedders, stores, retrievers and multimodal
  ingestion
- Examples: [RAG on Oracle Database 26ai](../notebooks/notebook_38_oracle_26ai_rag.md),
  [Autonomous Database loader](../notebooks/notebook_39_oracle_adb_loader.md),
  [in-database chunker](../notebooks/notebook_40_oracle_indb_chunker.md)
