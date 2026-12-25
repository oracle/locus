# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A search stays inside the root it is confined to.

Reading a file by name refuses a symlink that leaves the root. A walk that
searches or lists every file has to hold the same line: an entry that
resolves outside the root is skipped, so its contents never come back as a
match and its size and date never come back in a listing.

Everything lives under ``tmp_path``. The tests are skipped where the
platform cannot make a symlink.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus.deepagent.backends.filesystem import FilesystemBackend
from locus.harness.local import LocalBackend


INSIDE = "needle kept inside the root"
OUTSIDE = "needle kept outside the root"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A root with ordinary files, links that stay inside it and links that leave it."""
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    (root / "sub").mkdir(parents=True)
    (outside / "deep").mkdir(parents=True)
    (root / "notes.txt").write_text(INSIDE + "\n")
    (root / "sub" / "more.txt").write_text(INSIDE + "\n")
    (outside / "secret.txt").write_text(OUTSIDE + "\n")
    (outside / "deep" / "buried.txt").write_text(OUTSIDE + "\n")
    try:
        (root / "leaves.txt").symlink_to(outside / "secret.txt")
        (root / "leaves-dir").symlink_to(outside, target_is_directory=True)
        (root / "sub" / "leaves-too.txt").symlink_to(outside / "deep" / "buried.txt")
        (root / "stays.txt").symlink_to(root / "notes.txt")
        (root / "stays-dir").symlink_to(root / "sub", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available here")
    return root


def _names(paths: list[str]) -> set[str]:
    return {Path(path).name for path in paths}


LEAVING = {"leaves.txt", "leaves-dir", "leaves-too.txt", "secret.txt", "buried.txt", "deep"}


# ------------------------------------------------------- the harness backend --


def test_a_harness_grep_does_not_read_through_a_link_that_leaves_the_root(root: Path) -> None:
    hits = LocalBackend(root).grep("needle")
    assert hits
    assert all(hit.text == INSIDE for hit in hits)
    assert not _names([hit.path for hit in hits]) & LEAVING


def test_a_harness_grep_of_one_folder_holds_the_same_line(root: Path) -> None:
    backend = LocalBackend(root)
    assert all(hit.text == INSIDE for hit in backend.grep("needle", path="sub"))
    assert all(hit.text == INSIDE for hit in backend.grep("needle", recursive=False))


def test_a_harness_grep_still_reads_a_link_that_stays_inside(root: Path) -> None:
    names = _names([hit.path for hit in LocalBackend(root).grep("needle")])
    assert {"notes.txt", "more.txt", "stays.txt"} <= names


def test_a_harness_glob_leaves_out_what_resolves_outside(root: Path) -> None:
    names = _names([info.path for info in LocalBackend(root).glob("**/*.txt")])
    assert {"notes.txt", "more.txt", "stays.txt"} <= names
    assert not names & LEAVING


@pytest.mark.parametrize("recursive", [False, True])
def test_a_harness_listing_leaves_out_what_resolves_outside(root: Path, recursive: bool) -> None:
    names = _names([info.path for info in LocalBackend(root).ls(".", recursive=recursive)])
    assert {"notes.txt", "sub", "stays.txt", "stays-dir"} <= names
    assert not names & LEAVING


# ----------------------------------------------------- the deepagent backend --


def test_a_deepagent_grep_does_not_read_through_a_link_that_leaves_the_root(root: Path) -> None:
    hits = FilesystemBackend(root).grep("needle")
    assert hits
    assert all(hit.text == INSIDE for hit in hits)
    assert not _names([hit.path for hit in hits]) & LEAVING


def test_a_deepagent_grep_of_one_folder_holds_the_same_line(root: Path) -> None:
    backend = FilesystemBackend(root)
    assert all(hit.text == INSIDE for hit in backend.grep("needle", path="/sub"))
    assert all(hit.text == INSIDE for hit in backend.grep("needle", recursive=False))


def test_a_deepagent_grep_still_reads_a_link_that_stays_inside(root: Path) -> None:
    names = _names([hit.path for hit in FilesystemBackend(root).grep("needle")])
    assert {"notes.txt", "more.txt", "stays.txt"} <= names


def test_a_deepagent_glob_leaves_out_what_resolves_outside(root: Path) -> None:
    names = _names([info.path for info in FilesystemBackend(root).glob("*.txt")])
    assert {"notes.txt", "stays.txt"} <= names
    assert not names & LEAVING


@pytest.mark.parametrize("recursive", [False, True])
def test_a_deepagent_listing_leaves_out_what_resolves_outside(root: Path, recursive: bool) -> None:
    names = _names([info.path for info in FilesystemBackend(root).ls("/", recursive=recursive)])
    assert {"notes.txt", "sub", "stays.txt", "stays-dir"} <= names
    assert not names & LEAVING
