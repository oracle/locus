# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What reaches PyPI: a release, checked first.

The Release workflow starts for a published release and for a manual run. A
manual run can be started on any branch, so the job that uploads to PyPI
runs only for a published release or a manual run on a release tag
(``v<version>``), and only after the job that installs the built wheel and
imports it has passed.

These tests read the workflow file. The rules of the ``pypi`` environment
(which refs may use it, who has to approve) are a setting of the repository
and are not in the file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest


yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"

pytestmark = pytest.mark.skipif(
    not WORKFLOWS.is_dir(), reason="the workflows are not in this copy of the tree"
)


def _jobs() -> dict[str, Any]:
    loaded = yaml.safe_load((WORKFLOWS / "_release.yml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return dict(loaded["jobs"])


def _step(job: dict[str, Any], wanted: str) -> dict[str, Any]:
    """The step of ``job`` named ``wanted``."""
    for step in job["steps"]:
        if step.get("name") == wanted:
            return dict(step)
    raise AssertionError(f"no step named {wanted!r}")


_TERM = re.compile(
    r"^(?:(?P<left>github\.(?:event_name|ref)) == '(?P<equal>[^']*)'"
    r"|startsWith\((?P<value>github\.(?:event_name|ref)), '(?P<prefix>[^']*)'\))$"
)


def _holds(condition: str, *, event_name: str, ref: str) -> bool:
    """Whether a job's ``if`` holds for an event, for the one shape this file expects.

    The shape is terms joined by ``||``, each ``github.<name> == '<text>'`` or
    ``startsWith(github.<name>, '<text>')``. Anything else fails the test, so a
    new condition is read by a person before it is trusted.
    """
    context = {"github.event_name": event_name, "github.ref": ref}
    for term in (part.strip() for part in condition.split("||")):
        match = _TERM.match(term)
        assert match is not None, f"a condition this test does not know how to read: {term!r}"
        if match["left"] is not None:
            if context[match["left"]] == match["equal"]:
                return True
        elif context[match["value"]].startswith(match["prefix"]):
            return True
    return False


@pytest.mark.parametrize(
    ("event_name", "ref", "published"),
    [
        # A published release of the SDK: the normal path.
        ("release", "refs/tags/v6.12.0", True),
        # A manual run on a release tag: the same build, run again by hand.
        ("workflow_dispatch", "refs/tags/v6.12.0", True),
        # A manual run on a branch builds and checks, and uploads nothing to PyPI.
        ("workflow_dispatch", "refs/heads/main", False),
        ("workflow_dispatch", "refs/heads/some-branch", False),
        # A tag that is not a release of the SDK.
        ("workflow_dispatch", "refs/tags/locus-code-v1.0.0", False),
        ("workflow_dispatch", "refs/tags/experiment", False),
        # A branch whose name merely looks like a tag.
        ("workflow_dispatch", "refs/heads/refs/tags/v1", False),
    ],
)
def test_pypi_gets_a_build_only_from_a_release_or_a_release_tag(
    event_name: str, ref: str, published: bool
) -> None:
    publish = _jobs()["publish"]
    assert "if" in publish, "the publish job runs for every event and every ref"
    assert _holds(str(publish["if"]), event_name=event_name, ref=ref) is published


def test_pypi_gets_a_build_only_after_it_was_installed_and_imported() -> None:
    jobs = _jobs()
    assert set(jobs["publish"]["needs"]) == {"build", "test-pypi-publish", "pre-release-checks"}
    # The condition names no status function, so a failed or skipped check stops it.
    assert not re.search(r"always\(\)|failure\(\)|cancelled\(\)", str(jobs["publish"]["if"]))
    # And the check is the one that installs the wheel and imports it.
    assert "pip install" in _step(jobs["pre-release-checks"], "Verify package imports")["run"]


def _environment_of(job: dict[str, Any]) -> str | None:
    """The environment a job runs in: written as a name, or as a mapping with one."""
    environment = job.get("environment")
    if isinstance(environment, dict):
        name = environment.get("name")
        return None if name is None else str(name)
    return None if environment is None else str(environment)


def test_only_the_publish_job_can_use_the_pypi_environment() -> None:
    users = [name for name, job in _jobs().items() if _environment_of(job) == "pypi"]
    assert users == ["publish"]


def test_a_release_of_locus_code_still_publishes_nothing_of_the_sdk() -> None:
    """Every job of the release stands on ``build``, which a Locus Code tag skips."""
    jobs = _jobs()
    assert "!startsWith(github.event.release.tag_name, 'locus-code-v')" in jobs["build"]["if"]
    for name, job in jobs.items():
        if name == "build":
            continue
        needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
        assert "build" in needs, f"{name} does not wait for build"
