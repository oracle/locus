"""The keys dropped results are kept under, and what the session's result store reads.

The result store looks up result keys only: a key is not a file name the model
may choose. A dropped result is therefore kept under a key of that layout, and
the one shape an earlier release used is still read, so a session opened again
loses nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from locus.tools.result_storage import parse_result_key

from locus_code.engine import dropped
from locus_code.engine.store import SessionStore

KEPT = "the whole result, as it was kept"


@pytest.fixture
def store(project: Path) -> SessionStore:
    return SessionStore(project.resolve(), "session-1")


@pytest.mark.parametrize("call_id", ["call-1", "call/1 x", "..", ".", "", "a" * 400])
def test_the_key_of_a_dropped_result_is_a_result_key(call_id: str) -> None:
    key = dropped.key_for(call_id)
    assert key.startswith(dropped.KEY_PREFIX)
    assert parse_result_key(key) is not None, key


def test_two_calls_are_kept_under_two_keys() -> None:
    assert dropped.key_for("call-1") != dropped.key_for("call-2")


def test_a_dropped_result_reads_back_under_its_key(store: SessionStore) -> None:
    key = dropped.key_for("call-1")
    store.keep_result(key, KEPT)
    assert store.results().load(key) == KEPT


def test_a_result_dropped_by_an_earlier_release_still_reads_back(store: SessionStore) -> None:
    store.keep_result("dropped-call-1", KEPT)
    assert store.results().load("dropped-call-1") == KEPT


@pytest.mark.parametrize(
    "key",
    ["notes.txt", "meta.json", "../meta.json", "dropped-call/1", "dropped-" + "a" * 121, ""],
)
def test_a_key_of_no_known_shape_is_not_looked_up(store: SessionStore, key: str) -> None:
    # Even kept under that very key, it is not what the store reads.
    store.keep_result(key, KEPT)
    assert store.results().load(key) is None
