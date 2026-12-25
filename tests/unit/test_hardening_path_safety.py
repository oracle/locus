# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hardening: ``safe_resolve`` refuses a path that starts with ``~``.

A leading ``~`` has two readings. A caller that expands it sees a home
folder; ``safe_resolve`` saw a folder named ``~`` under the base. A host that
weighs a rule on the expanded path and then hands the same text to a tool
would decide about one location while the tool opens another. The path is
refused, so both sides see the same thing: no path at all.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from locus.core.errors import ValidationError
from locus.harness import BackendError
from locus.harness.local import LocalBackend
from locus.tools.path_safety import safe_resolve


class TestAHomePrefixIsRefused:
    @pytest.mark.parametrize(
        "path",
        [
            "~",
            "~/notes.txt",
            "~someone/notes.txt",
            "~/../notes.txt",
            "~/sub/../../notes.txt",
            # A leading "./" is dropped by anything that reads the path as a
            # path, so these are the same paths as the ones above.
            "./~/notes.txt",
            "./~/../notes.txt",
            ".//~",
        ],
    )
    def test_a_path_whose_first_part_starts_with_a_tilde_is_refused(
        self, tmp_path: Path, path: str
    ) -> None:
        with pytest.raises(ValidationError, match="home folder"):
            safe_resolve(tmp_path, path)

    def test_the_refusal_comes_before_containment(self, tmp_path: Path) -> None:
        # Read as a folder name this path lands inside the base, so containment
        # alone lets it through; read as a home folder it lands elsewhere.
        assert (tmp_path / "~/../notes.txt").resolve().is_relative_to(tmp_path.resolve())

        with pytest.raises(ValidationError, match="home folder"):
            safe_resolve(tmp_path, "~/../notes.txt")

    def test_the_message_names_the_path_and_what_to_write(self, tmp_path: Path) -> None:
        with pytest.raises(ValidationError) as refused:
            safe_resolve(tmp_path, "~/notes.txt")

        message = str(refused.value)
        assert "'~/notes.txt'" in message
        assert "relative to the base directory" in message

    @pytest.mark.parametrize(
        "path", ["notes~", "sub/~draft.txt", "sub/~/notes.txt", "a~b/c", ".~hidden"]
    )
    def test_a_tilde_anywhere_else_is_part_of_a_name(self, tmp_path: Path, path: str) -> None:
        assert safe_resolve(tmp_path, path) == (tmp_path / path).resolve()

    def test_a_file_named_with_a_tilde_is_reached_by_its_full_path(self, tmp_path: Path) -> None:
        full = tmp_path.resolve() / "~draft.txt"

        assert safe_resolve(tmp_path, str(full)) == full


class TestTheLocalWorkspaceRefusesItToo:
    @pytest.mark.parametrize("path", ["~/notes.txt", "~/../notes.txt", "./~/../notes.txt"])
    def test_the_backend_reports_an_invalid_path(self, tmp_path: Path, path: str) -> None:
        backend = LocalBackend(tmp_path)

        with pytest.raises(BackendError) as refused:
            backend.resolve(path)

        assert refused.value.code == "invalid_path"

    def test_nothing_is_written_for_a_refused_path(self, tmp_path: Path) -> None:
        backend = LocalBackend(tmp_path)

        with pytest.raises(BackendError):
            backend.write_bytes("~/../notes.txt", b"text")

        assert not (tmp_path / "notes.txt").exists()
        assert not (tmp_path / "~").exists()
