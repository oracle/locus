#!/usr/bin/env python3
# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Say which pipeline a change needs: the SDK's, Locus Code's, or both.

The repository holds two things that are built and tested apart: the SDK,
and Locus Code under ``locus-code/``. A change to one does not need the
other's jobs, so each workflow asks this script first::

    python3 scripts/ci_changes.py --diff "$BASE...$HEAD"
    git diff --name-only ... | python3 scripts/ci_changes.py
    python3 scripts/ci_changes.py --all

It answers in the ``name=value`` lines a workflow step appends to
``$GITHUB_OUTPUT``:

``sdk``
    Something changed that the SDK's tests, notebooks or image are made
    from. Their jobs run (``ci.yml``). Locus Code, its pages on the site,
    the site's navigation and the changelog are not that: no test of the
    SDK reads them, and the jobs that do read them run for every pull
    request.
``code``
    Locus Code changed, or a workflow that builds it. Its client is checked
    and its downloads are built (``locus-code.yml``).
``engine``
    Locus Code changed, or something its engine's tests read: the SDK
    source the engine is installed on, and its pages on the site, which one
    of those tests holds to the tools the agent has (``locus-code.yml``).

``--all`` answers ``true`` to all three, for a run that has no change to
read: a manual run, or a push to a branch that did not exist before.

A job this script says is not needed is skipped, and a skipped job counts as
passed. So for a pull request the workflows run the base branch's copy of
this file (``git show <base>:scripts/ci_changes.py``), not the pull
request's: a change here takes effect once it is merged, and the pull request
that makes it runs everything, because ``SHARED`` names this file.

The paths below are also the ``paths`` of ``locus-code.yml``;
``tests/docs/test_ci_changes.py`` keeps the two in step.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Iterable


#: The folder of Locus Code.
FOLDER = "locus-code/"

#: The workflows that build, check and release Locus Code, and nothing else.
WORKFLOWS = frozenset(
    {
        ".github/workflows/locus-code.yml",
        ".github/workflows/locus-code-release.yml",
        ".github/workflows/_client.yml",
        ".github/workflows/_engine.yml",
        ".github/workflows/_download.yml",
    }
)

#: What both pipelines stand on: this script decides what each of them runs.
SHARED = frozenset({"scripts/ci_changes.py"})

#: The pages of Locus Code on the site. The engine's tests read them.
PAGES = "docs/code/"

#: Written by every change, and read by no test of the SDK: the lint job and
#: the documentation tests check them, and both run for every pull request.
WORDS = frozenset({"CHANGELOG.md", "mkdocs.yml", "mkdocs.code.yml"})

#: The SDK as the engine's job installs it (``pip install -e .``): its
#: source, and the file that names its dependencies.
SDK_UNDER_THE_ENGINE = ("src/locus/", "pyproject.toml")

#: What ``github.event.before`` holds for a branch that did not exist.
NO_COMMIT = "0" * 40


def is_locus_code(path: str) -> bool:
    """Whether ``path`` is Locus Code itself: its folder, or a workflow of its own."""
    return path.startswith(FOLDER) or path in WORKFLOWS


def _under(path: str, places: Iterable[str]) -> bool:
    """Whether ``path`` is one of ``places``, or inside one that ends with ``/``."""
    return any(
        path == place or (place.endswith("/") and path.startswith(place)) for place in places
    )


def needs(paths: Iterable[str]) -> dict[str, bool]:
    """What a change to ``paths`` has to run."""
    # ``git diff --name-only`` puts a path with unusual characters in quotes.
    changed = [path for path in (line.strip().strip('"') for line in paths) if path]
    code = any(is_locus_code(path) or path in SHARED for path in changed)
    return {
        "sdk": any(
            not (is_locus_code(path) or path.startswith(PAGES) or path in WORDS) for path in changed
        ),
        "code": code,
        "engine": code or any(_under(path, (*SDK_UNDER_THE_ENGINE, PAGES)) for path in changed),
    }


def everything() -> dict[str, bool]:
    """The answer when there is no change to read."""
    return dict.fromkeys(("sdk", "code", "engine"), True)


def changed_in(span: str) -> list[str]:
    """The paths ``git diff`` names for ``span``, as in ``base...head``."""
    git = shutil.which("git")
    if git is None:
        raise SystemExit("ci_changes: git is not on the PATH")
    done = subprocess.run(  # noqa: S603 - git's own path, and arguments given one by one
        [git, "-c", "core.quotepath=off", "diff", "--name-only", span],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(f"ci_changes: git diff {span} failed: {done.stderr.strip()}")
    return done.stdout.splitlines()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--diff", metavar="SPAN", help="read the change from git, as base...head")
    source.add_argument("--all", action="store_true", help="answer true to everything")
    args = parser.parse_args(argv)
    if args.all or (args.diff and args.diff.startswith(NO_COMMIT)):
        answer = everything()
    elif args.diff:
        answer = needs(changed_in(args.diff))
    else:
        answer = needs(sys.stdin)
    for name, value in answer.items():
        print(f"{name}={'true' if value else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
