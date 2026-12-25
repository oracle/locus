# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The examples the empty prompt offers before any turn, read from the project's git.

They name what the person has been working on: the uncommitted changes to
review, the branch to summarize, a file changed often lately to explain or to
test. No model is asked and nothing is spent, which is what sets them apart
from the guesses of :mod:`locus_code.engine.suggest`, shown in the same place
once a turn has ended.

Before the folder is trusted only the name of the branch is read. In a trusted
folder the changes and the history are read as well, and git starts no program
the repository names to show a difference or to turn a file into text.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from locus_code.engine.instructions import git_command
from locus_code.engine.settings import is_trusted

# The examples are part of the suggestions a person sees, and are logged with them.
log = logging.getLogger("locus_code.suggest")

#: Examples the empty prompt offers at most, and how far back the history is read.
EXAMPLES = 4
RECENT_COMMITS = 30
#: Files that tell nothing about the work: lock files, generated and vendored ones.
_NOT_WORK = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|"
    r"Cargo\.lock|go\.sum|Gemfile\.lock|composer\.lock|CHANGELOG[^/]*|"
    r"node_modules/.*|dist/.*|build/.*|vendor/.*|\.[^/]+)$"
)
_CODE = re.compile(
    r"\.(py|ts|tsx|js|jsx|mjs|go|rs|java|kt|swift|c|cc|cpp|h|hpp|cs|rb|php|scala|ex|exs)$"
)
_TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|[._-](test|spec)\.[a-z]+$")
#: The longest path an example names; a longer one is not offered.
PATH_CHARS = 60


def _git(cwd: Path, *args: str) -> str:
    """What a read-only git command prints in ``cwd``; ``""`` when it fails."""
    try:
        done = subprocess.run(
            [*git_command(cwd), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def _shown(path: str) -> bool:
    return (
        0 < len(path) <= PATH_CHARS
        and path.isprintable()
        and '"' not in path
        and not _NOT_WORK.search(path)
    )


#: What keeps a ``git diff`` or ``git log`` of the engine's own from starting a
#: program the repository's configuration names for showing a difference or
#: for turning a file into text.
_PLAIN = ("--no-ext-diff", "--no-textconv")


def examples(cwd: Path, *, trusted: bool | None = None) -> list[str]:
    """Messages to offer in the empty prompt before the first turn, from the project's git.

    Read from the working tree and the recent history, so they name the files
    the person has been working on: uncommitted changes to review, the branch
    to summarize, a file changed often lately to explain or to test. No model
    is asked, and nothing is spent. Empty outside a git repository, or where
    git says nothing useful: the client then shows its own examples.

    Before the folder is trusted git is asked for the name of the branch and
    nothing else. Comparing the files with what is committed puts their
    content through the filters the repository's configuration names, and
    reading the history can start what it names for checking a signature or
    for fetching what is missing: programs the folder chose. In a trusted
    folder both are read, and still no signature is checked and no program
    is started to show a difference.

    Args:
        cwd: The session's folder.
        trusted: Whether the folder is trusted. Left out, the person's own
            record of trusted folders says.
    """
    if not _git(cwd, "rev-parse", "--is-inside-work-tree").strip():
        return []
    if trusted is None:
        trusted = is_trusted(cwd)
    found: list[str] = []
    if trusted:
        # Paths as the session names them: from its folder, and only the files under it.
        changed = [
            path.strip()
            for path in _git(
                cwd, "diff", *_PLAIN, "--name-only", "--relative", "HEAD", "--"
            ).splitlines()
        ]
        changed = [path for path in changed if _shown(path)]
        if len(changed) == 1:
            found.append(f"review my changes to {changed[0]}")
        elif changed:
            found.append("review my uncommitted changes")
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch and branch not in ("HEAD", "main", "master", "trunk", "develop"):
        found.append("summarize what this branch changes")
    if not trusted:
        return found[:EXAMPLES]
    counts: dict[str, int] = {}
    log = _git(
        cwd,
        "log",
        f"-n{RECENT_COMMITS}",
        "--no-merges",
        "--no-show-signature",
        *_PLAIN,
        "--name-only",
        "--relative",
        "--format=",
    )
    for path in log.splitlines():
        path = path.strip()
        if _shown(path) and _CODE.search(path):
            counts[path] = counts.get(path, 0) + 1
    recent = sorted(counts, key=lambda path: -counts[path])
    code = [path for path in recent if not _TEST.search(path)]
    if code:
        found.append(f"explain how {code[0]} works")
    if len(code) > 1:
        found.append(f"add tests for {code[1]}")
    return found[:EXAMPLES]


__all__ = ["EXAMPLES", "examples"]
