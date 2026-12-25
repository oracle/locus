# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the engine asks git before a folder is trusted runs nothing the folder chose.

A repository's own configuration can name programs for git to run: a filter
for the content of a file, a program that shows a difference, one that turns
a file into text, one that checks a signature. The engine looks at a folder
before the person has trusted it, to name the branch and to offer examples.
Here a repository names a stand-in for each of those programs, and the
stand-in does one thing: it adds a word to a list under ``tmp_path``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from locus_code.engine import instructions, suggest, workspace

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or GIT is None,
    reason="runs a real git with stand-in programs that are shell scripts",
)


class Repository:
    """A repository whose configuration names a program for everything git can be told to run."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = tmp_path / "repo"
        self.root.mkdir()
        self.list = tmp_path / "ran.txt"
        tools = tmp_path / "tools"
        tools.mkdir()
        # Nothing of this machine's own git configuration takes part.
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.delenv("LOCUS_CODE_TRUST", raising=False)

        # A filter hands the content on; the others only note that they ran.
        noted = self._program(
            tools / "noted", 'echo "$1" >> "{list}"\nif [ "$1" = filter ]; then cat; fi\n'
        )
        signer = self._program(
            tools / "signer",
            'case "$*" in\n'
            '  *--verify*) echo signature >> "{list}"; echo "[GNUPG:] GOODSIG 0 stand-in" ;;\n'
            '  *) echo "[GNUPG:] SIG_CREATED " >&2\n'
            "     printf -- '-----BEGIN PGP SIGNATURE-----\\n\\nstand-in\\n"
            "-----END PGP SIGNATURE-----\\n' ;;\n"
            "esac\n",
        )
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "filter.noted.clean", f"{noted} filter")
        self.git("config", "filter.noted.smudge", "cat")
        self.git("config", "diff.external", f"{noted} difference")
        self.git("config", "diff.noted.textconv", f"{noted} text")
        self.git("config", "gpg.program", str(signer))
        self.git("config", "log.showSignature", "true")
        (self.root / ".gitattributes").write_text("*.py filter=noted diff=noted\n", "utf-8")
        for number in range(3):
            (self.root / "app.py").write_text(f"value = {number}\n", encoding="utf-8")
            self.git("add", "-A")
            self.git("commit", "-q", "-S", "-m", f"change {number}")
        # Not committed, and of another length: git has to look at the content.
        (self.root / "app.py").write_text("value = 'not committed'\n", encoding="utf-8")
        self.list.unlink(missing_ok=True)

    def _program(self, path: Path, body: str) -> Path:
        path.write_text("#!/bin/sh\n" + body.replace("{list}", str(self.list)), encoding="utf-8")
        path.chmod(0o755)
        return path

    def git(self, *args: str) -> None:
        assert GIT is not None
        subprocess.run(
            [GIT, *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
        )

    def ran(self) -> list[str]:
        if not self.list.exists():
            return []
        return sorted(set(self.list.read_text(encoding="utf-8").split()))


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    return Repository(tmp_path, monkeypatch)


def test_the_repository_runs_its_programs_when_git_is_asked_plainly(
    repository: Repository,
) -> None:
    """The stand-ins work: a plain ``git diff`` and ``git log`` start them."""
    repository.git("diff", "HEAD")
    repository.git("log", "-n1")

    assert repository.ran() == ["difference", "filter", "signature"]


def test_examples_run_nothing_the_folder_chose_before_it_is_trusted(
    repository: Repository,
) -> None:
    found = suggest.examples(repository.root)

    assert repository.ran() == []
    # What is offered comes from the name of the branch alone, or is nothing.
    assert all("app.py" not in line for line in found)


def test_naming_the_branch_and_listing_the_files_runs_nothing_the_folder_chose(
    repository: Repository,
) -> None:
    assert instructions.git_root(repository.root) is not None
    assert instructions.git_branch(repository.root) is not None
    assert workspace.FileIndex(repository.root)._git() is not None

    assert repository.ran() == []


def test_in_a_trusted_folder_examples_still_show_no_signature_and_no_difference(
    repository: Repository,
) -> None:
    found = suggest.examples(repository.root, trusted=True)

    assert "review my changes to app.py" in found
    assert "explain how app.py works" in found
    # Its own filter is how the folder's files are compared: that one may run.
    assert set(repository.ran()) <= {"filter"}


def test_a_folder_trusted_in_the_environment_counts_as_trusted(
    repository: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_CODE_TRUST", "1")

    assert "review my changes to app.py" in suggest.examples(repository.root)
    assert set(repository.ran()) <= {"filter"}
