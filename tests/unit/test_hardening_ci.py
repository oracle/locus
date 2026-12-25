# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The workflows run and scan from things the repository fixes.

Three rules, each held here against the workflow files themselves:

- A program a workflow downloads is checked against a checksum written in
  the workflow before it is unpacked, and a package installed next to a
  secret is one named version, installed by a step that does not hold the
  secret.
- A pull request cannot choose which jobs it skips: the script that decides
  is read from the base branch, never from the pull request.
- The images a workflow starts and the build backend are named exactly: an
  image by digest, the backend by version.

The steps that can be run are run, in a temporary folder, with stand-ins for
what they would download; nothing here reaches the network.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from typing import Any

import pytest


yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"

pytestmark = pytest.mark.skipif(
    not WORKFLOWS.is_dir(), reason="the workflows are not in this copy of the tree"
)

BASH = shutil.which("bash")
GIT = shutil.which("git")

needs_a_shell = pytest.mark.skipif(
    sys.platform == "win32" or BASH is None, reason="the step is a bash script"
)


def _workflow(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _step(job: dict[str, Any], wanted: str) -> dict[str, Any]:
    """The step of ``job`` whose name or id is ``wanted``."""
    for step in job["steps"]:
        if wanted in (step.get("name"), step.get("id")):
            return dict(step)
    raise AssertionError(f"no step named {wanted!r}")


def _run_step(script: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a step's script the way the runner does: bash, stopping at the first failure."""
    assert BASH is not None
    return subprocess.run(  # noqa: S603 — bash on a script of this repository, in a temporary folder
        [BASH, "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _stand_in(folder: Path, name: str, script: str) -> None:
    """Put an executable ``name`` in ``folder``; the step finds it first on its PATH."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)


def _environment(tmp_path: Path, **more: str) -> dict[str, str]:
    """A small environment for a step: stand-ins first on the PATH, a home of its own."""
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir(exist_ok=True)
    return {
        "PATH": os.pathsep.join([str(tmp_path / "bin"), os.environ.get("PATH", "")]),
        "HOME": str(tmp_path),
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_OUTPUT": str(tmp_path / "github-output"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        **more,
    }


# ── the secret scan: what is downloaded, and what runs next to the key ──────

GITLEAKS_STEP = "Scan history with gitleaks"


def _archive(marker: Path) -> bytes:
    """A ``.tar.gz`` holding a harmless ``gitleaks``: run, it only writes ``marker``."""
    script = f'#!/bin/sh\necho ran > "{marker}"\n'.encode()
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        member = tarfile.TarInfo("gitleaks")
        member.size = len(script)
        member.mode = 0o755
        archive.addfile(member, io.BytesIO(script))
    return packed.getvalue()


_CURL = """#!/bin/sh
# Stand-in for curl: hands over the archive the test made, whatever the address.
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o|--output) out="$2"; shift ;;
  esac
  shift
done
if [ -n "$out" ]; then cat "$ARCHIVE" > "$out"; else cat "$ARCHIVE"; fi
"""


def _scan(tmp_path: Path, **overrides: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run the gitleaks step with a stand-in download; returns the run and the marker."""
    step = _step(_workflow("_secrets.yml")["jobs"]["gitleaks"], GITLEAKS_STEP)
    marker = tmp_path / "the-download-ran"
    archive = tmp_path / "download.tar.gz"
    archive.write_bytes(_archive(marker))
    _stand_in(tmp_path / "bin", "curl", _CURL)
    work = tmp_path / "work"
    work.mkdir()
    env = _environment(tmp_path, ARCHIVE=str(archive))
    env.update({key: str(value) for key, value in (step.get("env") or {}).items()})
    env.update(overrides)
    return _run_step(step["run"], work, env), marker


needs_sha256sum = pytest.mark.skipif(
    shutil.which("sha256sum") is None, reason="sha256sum is not installed"
)


@needs_a_shell
@needs_sha256sum
def test_a_download_that_is_not_the_named_one_is_never_unpacked_or_run(tmp_path: Path) -> None:
    done, marker = _scan(tmp_path)
    assert done.returncode != 0, "the step went on with an archive it did not name"
    assert not marker.exists(), "the download was run before it was checked"
    assert not list((tmp_path / "work").iterdir()), "the download was unpacked into the checkout"


@needs_a_shell
@needs_sha256sum
def test_the_named_download_is_unpacked_and_run(tmp_path: Path) -> None:
    """The same step with the checksum of the stand-in: it runs, so the check is the gate."""
    marker = tmp_path / "the-download-ran"
    checksum = hashlib.sha256(_archive(marker)).hexdigest()
    done, marker = _scan(tmp_path, GITLEAKS_SHA256=checksum)
    assert done.returncode == 0, done.stderr
    assert marker.read_text().strip() == "ran"


def test_the_gitleaks_download_names_one_version_and_its_checksum() -> None:
    step = _step(_workflow("_secrets.yml")["jobs"]["gitleaks"], GITLEAKS_STEP)
    env = step.get("env") or {}
    assert re.fullmatch(r"\d+\.\d+\.\d+", str(env.get("GITLEAKS_VERSION", "")))
    assert re.fullmatch(r"[0-9a-f]{64}", str(env.get("GITLEAKS_SHA256", "")))
    assert "sha256sum" in step["run"]
    assert "${GITLEAKS_VERSION}" in step["run"]


GITGUARDIAN_KEY = "${{ secrets.GITGUARDIAN_API_KEY }}"


def test_ggshield_is_one_version_installed_without_the_key() -> None:
    job = _workflow("_secrets.yml")["jobs"]["gitguardian"]
    assert GITGUARDIAN_KEY not in (job.get("env") or {}).values(), "every step would hold the key"
    installs = [step for step in job["steps"] if "pip install" in str(step.get("run", ""))]
    assert installs, "no step installs ggshield"
    for step in installs:
        assert GITGUARDIAN_KEY not in (step.get("env") or {}).values()
        assert re.search(r"ggshield==\d+\.\d+\.\d+\b", step["run"])
        assert not re.search(r"ggshield(?!==)", step["run"]), "ggshield without a version"


def test_the_key_is_given_to_the_scan_and_to_nothing_else() -> None:
    job = _workflow("_secrets.yml")["jobs"]["gitguardian"]
    holders = [step for step in job["steps"] if GITGUARDIAN_KEY in (step.get("env") or {}).values()]
    assert len(holders) == 1
    assert holders[0]["run"].strip() == "ggshield secret scan ci"
    # Without the key the job says so and passes, as before: every step that
    # needs it has a condition, and one step tells the reader it was skipped.
    assert holders[0]["if"] == "env.HAS_GITGUARDIAN_KEY == 'true'"
    assert job["env"]["HAS_GITGUARDIAN_KEY"] == "${{ secrets.GITGUARDIAN_API_KEY != '' }}"
    told = [step for step in job["steps"] if step.get("if") == "env.HAS_GITGUARDIAN_KEY != 'true'"]
    assert len(told) == 1
    assert "::notice::" in told[0]["run"]


# ── a pull request does not choose which jobs it skips ──────────────────────

#: A stand-in for a pull request's own copy of the script: it answers that
#: nothing has to run, whatever changed.
_ANSWERS_NOTHING = """#!/usr/bin/env python3
print("sdk=false")
print("code=false")
print("engine=false")
"""

CHANGES_STEP = "diff"

needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


class _Repository:
    """A small repository with a base commit and a pull request's head commit."""

    def __init__(self, tmp_path: Path) -> None:
        self.path = tmp_path / "checkout"
        self.path.mkdir()
        self.env = _environment(tmp_path)
        # The step calls ``python3``: give it the interpreter running the tests.
        _stand_in(tmp_path / "bin", "python3", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        self._git("init", "-q")

    def _git(self, *args: str) -> str:
        assert GIT is not None
        done = subprocess.run(  # noqa: S603 — git on a repository this test made
            [
                GIT,
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=self.path,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        )
        return done.stdout.strip()

    def commit(self, files: dict[str, str | None]) -> str:
        """Write ``files`` (``None`` removes one), commit, and return the commit."""
        for relative, content in files.items():
            path = self.path / relative
            if content is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "change")
        return self._git("rev-parse", "HEAD")

    def answer(self, workflow: str, event: str, base: str, head: str) -> dict[str, str]:
        """What the ``changes`` job of ``workflow`` writes to its outputs for this event."""
        step = _step(_workflow(workflow)["jobs"]["changes"], CHANGES_STEP)
        env = {
            **self.env,
            "EVENT": event,
            "BASE_SHA": base,
            "HEAD_SHA": head,
            "BEFORE": base,
            "AFTER": head,
        }
        done = _run_step(step["run"], self.path, env)
        assert done.returncode == 0, done.stderr
        written = Path(self.env["GITHUB_OUTPUT"]).read_text(encoding="utf-8")
        return dict(line.split("=", 1) for line in written.splitlines() if line)


THE_SCRIPT = "scripts/ci_changes.py"
EVERYTHING = {"sdk": "true", "code": "true", "engine": "true"}

both_workflows = pytest.mark.parametrize("workflow", ["ci.yml", "locus-code.yml"])


@needs_a_shell
@needs_git
@both_workflows
def test_a_pull_request_that_rewrites_the_script_still_runs_everything(
    tmp_path: Path, workflow: str
) -> None:
    repository = _Repository(tmp_path)
    real = (ROOT / THE_SCRIPT).read_text(encoding="utf-8")
    base = repository.commit({THE_SCRIPT: real, "src/locus/thing.py": "ONE = 1\n"})
    head = repository.commit({THE_SCRIPT: _ANSWERS_NOTHING, "src/locus/thing.py": "ONE = 2\n"})

    assert repository.answer(workflow, "pull_request", base, head) == EVERYTHING


@needs_a_shell
@needs_git
@both_workflows
def test_a_pull_request_is_judged_by_the_script_of_the_base_branch(
    tmp_path: Path, workflow: str
) -> None:
    """With the script untouched, the answer is the one it always gave."""
    repository = _Repository(tmp_path)
    real = (ROOT / THE_SCRIPT).read_text(encoding="utf-8")
    base = repository.commit({THE_SCRIPT: real, "locus-code/README.md": "one\n"})
    head = repository.commit({"locus-code/README.md": "two\n"})

    answer = repository.answer(workflow, "pull_request", base, head)

    assert answer == {"sdk": "false", "code": "true", "engine": "true"}


@needs_a_shell
@needs_git
@both_workflows
def test_a_base_branch_without_the_script_skips_nothing(tmp_path: Path, workflow: str) -> None:
    repository = _Repository(tmp_path)
    base = repository.commit({"locus-code/README.md": "one\n"})
    head = repository.commit({THE_SCRIPT: _ANSWERS_NOTHING, "locus-code/README.md": "two\n"})

    assert repository.answer(workflow, "pull_request", base, head) == EVERYTHING


@needs_a_shell
@needs_git
@both_workflows
def test_a_manual_run_checks_everything(tmp_path: Path, workflow: str) -> None:
    repository = _Repository(tmp_path)
    real = (ROOT / THE_SCRIPT).read_text(encoding="utf-8")
    base = repository.commit({THE_SCRIPT: real, "locus-code/README.md": "one\n"})
    head = repository.commit({"locus-code/README.md": "two\n"})

    assert repository.answer(workflow, "workflow_dispatch", base, head) == EVERYTHING


# ── images by digest, the build backend by version ──────────────────────────

BY_DIGEST = re.compile(r"^[\w./-]+(?::[\w.-]+)?@sha256:[0-9a-f]{64}$")


def _images(workflow: dict[str, Any]) -> list[str]:
    """Every image a workflow starts: its jobs' containers and their services."""
    images: list[str] = []
    for job in workflow["jobs"].values():
        container = job.get("container")
        if isinstance(container, str):
            images.append(container)
        elif isinstance(container, dict):
            images.append(str(container["image"]))
        images.extend(str(service["image"]) for service in (job.get("services") or {}).values())
    return images


def test_every_image_a_workflow_starts_is_named_by_digest() -> None:
    started = {path.name: _images(_workflow(path.name)) for path in sorted(WORKFLOWS.glob("*.yml"))}
    assert any(started.values()), "no workflow starts an image: this test reads the wrong place"
    by_tag = {
        name: [image for image in images if not BY_DIGEST.match(image)]
        for name, images in started.items()
    }
    assert {name: images for name, images in by_tag.items() if images} == {}


@pytest.mark.parametrize("project_file", ["pyproject.toml", "locus-code/pyproject.toml"])
def test_the_build_backend_is_one_version(project_file: str) -> None:
    project = tomllib.loads((ROOT / project_file).read_text(encoding="utf-8"))
    requires = project["build-system"]["requires"]
    assert requires, "no build backend is named"
    for requirement in requires:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+==\d+(\.\d+)+", requirement), requirement
