# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A store's index name is the name of one index.

OpenSearch and Elasticsearch read the ``index`` of a request as a target
expression: a wildcard, a comma-separated list or a reserved name reaches
other indices than the one the store was given. The stores take the name of
exactly one index and refuse anything else when they are built.
"""

from __future__ import annotations

import pytest

from locus.rag.stores.elasticsearch import ElasticsearchVectorStore
from locus.rag.stores.opensearch import OpenSearchVectorConfig, OpenSearchVectorStore


_ONE_INDEX = ["locus_vectors", "kb-2024", "team.docs", "kb1", ".hidden"]
_NOT_ONE_INDEX = [
    "locus_*",
    "*",
    "locus?",
    "first,second",
    "_all",
    "-excluded",
    "+included",
    "two words",
    "",
    ".",
    "..",
    "cluster:index",
    "folder/index",
    "back\\slash",
    "<dated-{now/d}>",
    "a|b",
    'quo"ted',
    "a#b",
]


@pytest.mark.parametrize("name", _ONE_INDEX)
def test_the_name_of_one_index_is_accepted(name: str) -> None:
    assert OpenSearchVectorConfig(index_name=name).index_name == name
    assert OpenSearchVectorStore(index_name=name).os_config.index_name == name
    assert name in repr(ElasticsearchVectorStore(index_name=name, _client=object()))


@pytest.mark.parametrize("name", _NOT_ONE_INDEX)
def test_opensearch_refuses_a_name_that_is_not_one_index(name: str) -> None:
    with pytest.raises(ValueError, match="one index"):
        OpenSearchVectorConfig(index_name=name)
    with pytest.raises(ValueError, match="one index"):
        OpenSearchVectorStore(index_name=name)


@pytest.mark.parametrize("name", _NOT_ONE_INDEX)
def test_elasticsearch_refuses_a_name_that_is_not_one_index(name: str) -> None:
    with pytest.raises(ValueError, match="one index"):
        ElasticsearchVectorStore(index_name=name, _client=object())


def test_elasticsearch_takes_a_string() -> None:
    with pytest.raises(TypeError, match="index_name"):
        ElasticsearchVectorStore(index_name=["first", "second"], _client=object())  # type: ignore[arg-type]
