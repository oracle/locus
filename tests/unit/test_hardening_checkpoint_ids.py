# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A thread id or a checkpoint id names one thing in the store, and only that.

Where an id becomes a directory, an object key or a URL path, an empty id
and an id that reads as a path are refused before anything is touched; a
thread's objects are the ones directly under its own key, not those of a
thread whose id merely starts the same way; an Object Storage listing is
followed to its last page; and what the file checkpointer creates is
readable by its owner alone.
"""

from __future__ import annotations

import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from locus.core.messages import Message
from locus.core.state import AgentState
from locus.memory.backends.file import FileCheckpointer
from locus.memory.backends.http import HTTPCheckpointer
from locus.memory.backends.oci_bucket import OCIBucketBackend
from locus.memory.scope import CheckpointScope


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")


def _state(text: str = "hello") -> AgentState:
    return AgentState(messages=(Message.user(text),))


# ── FileCheckpointer ─────────────────────────────────────────────────────────


async def test_file_delete_with_an_empty_thread_id_removes_nothing(tmp_path: Path) -> None:
    store = tmp_path / "store"
    checkpointer = FileCheckpointer(store)
    await checkpointer.save(_state(), "kept", checkpoint_id="cp-1")

    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.delete("")

    assert store.is_dir()
    assert await checkpointer.load("kept") is not None


async def test_file_refuses_an_empty_id_on_every_call(tmp_path: Path) -> None:
    checkpointer = FileCheckpointer(tmp_path / "store")
    await checkpointer.save(_state(), "kept", checkpoint_id="cp-1")

    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.save(_state(), "")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.load("")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.list_checkpoints("")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.list("")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.with_scope(CheckpointScope(user_id="ann")).delete("")
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.delete("kept", "")
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.load("kept", "")

    assert await checkpointer.list_checkpoints("kept") == ["cp-1"]


async def test_file_ids_that_read_as_paths_stay_inside_the_store(tmp_path: Path) -> None:
    store = tmp_path / "store"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    checkpointer = FileCheckpointer(store)

    for thread_id in ("..", "../outside", "/etc", "a/../../outside", "."):
        await checkpointer.save(_state(), thread_id, checkpoint_id="../cp")
        assert await checkpointer.load(thread_id, "../cp") is not None
        assert await checkpointer.delete(thread_id) is True

    assert [p.name for p in outside.iterdir()] == ["keep.txt"]
    assert [p.name for p in tmp_path.iterdir() if p.name not in {"store", "outside"}] == []


@posix_only
async def test_file_store_is_readable_by_its_owner_alone(tmp_path: Path) -> None:
    store = tmp_path / "nested" / "store"
    previous = os.umask(0o022)
    try:
        checkpointer = FileCheckpointer(store)
        await checkpointer.save(_state(), "thread", checkpoint_id="cp-1")
        await checkpointer.save(_state("again"), "thread", checkpoint_id="cp-1")
    finally:
        os.umask(previous)

    thread_dir = next(p for p in store.iterdir() if p.is_dir())
    checkpoint = next(thread_dir.glob("*.json"))
    assert stat.S_IMODE(store.stat().st_mode) == 0o700
    assert stat.S_IMODE(thread_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(checkpoint.stat().st_mode) == 0o600


@posix_only
async def test_file_write_over_a_stale_temporary_file_is_still_private(tmp_path: Path) -> None:
    store = tmp_path / "store"
    checkpointer = FileCheckpointer(store)
    await checkpointer.save(_state(), "thread", checkpoint_id="cp-1")
    thread_dir = next(p for p in store.iterdir() if p.is_dir())
    # What a write interrupted under an earlier release leaves behind.
    stale = thread_dir / "cp-2.json.tmp"
    stale.write_text("{")
    stale.chmod(0o644)

    await checkpointer.save(_state(), "thread", checkpoint_id="cp-2")

    assert stat.S_IMODE((thread_dir / "cp-2.json").stat().st_mode) == 0o600


# ── HTTPCheckpointer ─────────────────────────────────────────────────────────


class _Response:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self._payload


class _HttpClient:
    """Records the path of every request ``HTTPCheckpointer`` makes."""

    def __init__(self) -> None:
        self.paths: list[tuple[str, str]] = []

    async def post(self, path: str, **_kwargs: Any) -> _Response:
        self.paths.append(("POST", path))
        return _Response({})

    async def get(self, path: str, **_kwargs: Any) -> _Response:
        self.paths.append(("GET", path))
        return _Response([])

    async def delete(self, path: str, **_kwargs: Any) -> _Response:
        self.paths.append(("DELETE", path))
        return _Response({})


def _http(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> tuple[HTTPCheckpointer, _HttpClient]:
    client = _HttpClient()

    async def get_client(_self: HTTPCheckpointer) -> _HttpClient:
        return client

    monkeypatch.setattr(HTTPCheckpointer, "_get_client", get_client)
    return HTTPCheckpointer(base_url="http://checkpoints.invalid", **kwargs), client


@pytest.mark.parametrize("thread_id", ["", ".", "..", "a/../b", "../x", "x/..", "a/./b", "..\\x"])
async def test_http_refuses_a_thread_id_that_reads_as_a_path(
    monkeypatch: pytest.MonkeyPatch, thread_id: str
) -> None:
    checkpointer, client = _http(monkeypatch)

    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.save(_state(), thread_id)
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.load(thread_id, "cp-1")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.list_checkpoints(thread_id)
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.delete(thread_id)

    assert client.paths == [], "nothing was sent"


@pytest.mark.parametrize("checkpoint_id", ["", ".", "..", "a/../b"])
async def test_http_refuses_a_checkpoint_id_that_reads_as_a_path(
    monkeypatch: pytest.MonkeyPatch, checkpoint_id: str
) -> None:
    checkpointer, client = _http(monkeypatch)

    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.delete("thread", checkpoint_id)
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.load("thread", checkpoint_id)

    assert client.paths == [], "nothing was sent"


async def test_http_refuses_a_dot_segment_under_a_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    checkpointer, client = _http(monkeypatch, scope=CheckpointScope(app_id="a", user_id="u"))

    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.delete("..")

    assert client.paths == []


async def test_http_keeps_an_ordinary_id_as_one_path_segment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checkpointer, client = _http(monkeypatch)

    assert await checkpointer.delete("team/a?x#y", "v1.2") is True
    assert await checkpointer.delete("notes.2026", "...") is True

    assert client.paths == [
        ("DELETE", "/threads/team%2Fa%3Fx%23y/checkpoints/v1.2"),
        ("DELETE", "/threads/notes.2026/checkpoints/..."),
    ]


# ── object stores: S3 against moto, Object Storage against a dict ────────────


class _ObjectStorage:
    """The ``ObjectStorageClient`` calls the checkpointer makes; listings come ``page_size`` at a time."""

    def __init__(self, page_size: int = 1000) -> None:
        self.objects: dict[str, bytes] = {}
        self.page_size = page_size
        self.list_calls = 0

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
        self.list_calls += 1
        page = min(limit, self.page_size)
        objects: list[Any] = []
        prefixes: list[str] = []
        next_start: str | None = None
        for name in sorted(self.objects):
            if not name.startswith(prefix) or (start is not None and name < start):
                continue
            rest = name[len(prefix) :]
            if delimiter and delimiter in rest:
                folder = f"{prefix}{rest.split(delimiter, 1)[0]}{delimiter}"
                if folder in prefixes:
                    continue
                if len(objects) + len(prefixes) >= page:
                    next_start = name
                    break
                prefixes.append(folder)
                continue
            if len(objects) + len(prefixes) >= page:
                next_start = name
                break
            objects.append(SimpleNamespace(name=name, time_modified=datetime.now(UTC), size=1))
        return SimpleNamespace(
            data=SimpleNamespace(objects=objects, prefixes=prefixes, next_start_with=next_start)
        )


def _oci(page_size: int = 1000, **kwargs: Any) -> tuple[OCIBucketBackend, _ObjectStorage]:
    client = _ObjectStorage(page_size)
    checkpointer = OCIBucketBackend(
        bucket_name="bucket", namespace="ns", retry_strategy=object(), **kwargs
    )
    checkpointer._client = client  # type: ignore[assignment]
    return checkpointer, client


async def _assert_threads_do_not_share_objects(checkpointer: Any) -> None:
    """Thread ``team`` and thread ``team/a`` keep their own checkpoints through a delete."""
    await checkpointer.save(_state("outer"), "team", checkpoint_id="outer-1")
    await checkpointer.save(_state("inner"), "team/a", checkpoint_id="inner-1")
    await checkpointer.save(_state("inner"), "team/a", checkpoint_id="inner-2")

    assert await checkpointer.list_checkpoints("team") == ["outer-1"]
    assert [info.checkpoint_id for info in await checkpointer.list("team")] == ["outer-1"]

    assert await checkpointer.delete("team") is True

    assert await checkpointer.load("team") is None
    assert sorted(await checkpointer.list_checkpoints("team/a")) == ["inner-1", "inner-2"]
    assert await checkpointer.load("team/a") is not None


async def _assert_ids_are_checked(checkpointer: Any) -> None:
    await checkpointer.save(_state(), "kept", checkpoint_id="cp-1")

    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.delete("")
    with pytest.raises(ValueError, match="thread id"):
        await checkpointer.save(_state(), "")
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.save(_state(), "kept", checkpoint_id="other/cp-9")
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.delete("kept", "other/cp-9")
    with pytest.raises(ValueError, match="checkpoint id"):
        await checkpointer.load("kept", "")

    assert await checkpointer.list_checkpoints("kept") == ["cp-1"]


async def test_oci_thread_delete_and_listing_leave_a_longer_thread_id_alone() -> None:
    checkpointer, _client = _oci()
    await _assert_threads_do_not_share_objects(checkpointer)


async def test_oci_refuses_empty_ids_and_a_separator_in_a_checkpoint_id() -> None:
    checkpointer, _client = _oci()
    await _assert_ids_are_checked(checkpointer)


async def test_s3_thread_delete_and_listing_leave_a_longer_thread_id_alone() -> None:
    pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    from locus.memory.backends.s3 import S3Backend  # noqa: PLC0415

    with moto.mock_aws():
        await _assert_threads_do_not_share_objects(
            S3Backend(bucket="locus-test", region_name="us-east-1")
        )


async def test_s3_refuses_empty_ids_and_a_separator_in_a_checkpoint_id() -> None:
    pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    from locus.memory.backends.s3 import S3Backend  # noqa: PLC0415

    with moto.mock_aws():
        await _assert_ids_are_checked(S3Backend(bucket="locus-test", region_name="us-east-1"))


async def test_s3_copy_thread_copies_the_thread_and_not_a_longer_id() -> None:
    pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    from locus.memory.backends.s3 import S3Backend  # noqa: PLC0415

    with moto.mock_aws():
        checkpointer = S3Backend(bucket="locus-test", region_name="us-east-1")
        await checkpointer.save(_state("outer"), "team", checkpoint_id="outer-1")
        await checkpointer.save(_state("inner"), "team/a", checkpoint_id="inner-1")

        assert await checkpointer.copy_thread("team", "copy") is True

        assert await checkpointer.list_checkpoints("copy") == ["outer-1"]
        assert await checkpointer.load("copy/a") is None


# ── Object Storage listings run to their last page ───────────────────────────


async def test_oci_thread_listing_and_delete_follow_every_page() -> None:
    checkpointer, client = _oci(page_size=2)
    ids = [f"cp-{n}" for n in range(5)]
    for checkpoint_id in ids:
        await checkpointer.save(_state(), "thread", checkpoint_id=checkpoint_id)

    assert sorted(await checkpointer.list_checkpoints("thread", limit=50)) == ids

    assert await checkpointer.delete("thread") is True
    assert client.objects == {}, "every object of the thread, on every page, is gone"


async def test_oci_thread_names_are_listed_past_the_first_page() -> None:
    checkpointer, _client = _oci(page_size=2)
    names = [f"thread-{n}" for n in range(7)]
    for name in names:
        await checkpointer.save(_state(), name, checkpoint_id="cp-1")

    assert sorted(await checkpointer.list_threads(limit=100)) == names
    assert len(await checkpointer.list_threads(limit=3)) == 3


async def test_oci_expire_reaches_checkpoints_past_the_first_page() -> None:
    checkpointer, client = _oci(page_size=2, ttl=0.001)
    for n in range(4):
        await checkpointer.save(_state(), f"thread-{n}", checkpoint_id="cp-1")
    import asyncio  # noqa: PLC0415

    await asyncio.sleep(0.01)

    assert await checkpointer.expire() == 4
    assert [name for name in client.objects if name.endswith(".json")] == []
