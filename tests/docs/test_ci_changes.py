# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Locus Code has a pipeline of its own, and each pipeline runs for its own changes.

``scripts/ci_changes.py`` reads the paths a change touches and says what has
to run: the SDK's jobs (``ci.yml``), Locus Code's (``locus-code.yml``), or
both. The first tests hold the script to that. The rest hold the workflows
to the script: the paths that start Locus Code's pipeline are the paths the
script calls Locus Code's, the SDK's workflow no longer builds Locus Code,
and a release attaches nothing its checks did not pass.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import ci_changes
from scripts.ci_changes import needs


ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    # YAML reads the key ``on`` as the boolean true.
    loaded["on"] = loaded.pop(True)
    return loaded


# ------------------------------------------------------------- the script --


def test_a_change_to_locus_code_alone_runs_its_pipeline_and_not_the_sdk_s() -> None:
    assert needs(["locus-code/src/locus_code/cli/signin.py", "locus-code/client/src/app.tsx"]) == {
        "sdk": False,
        "code": True,
        "engine": True,
    }


def test_its_pages_the_navigation_and_the_changelog_go_with_it() -> None:
    """What a change to Locus Code usually brings along does not start the SDK's tests."""
    assert needs(
        [
            "locus-code/install.sh",
            "docs/code/install.md",
            "mkdocs.yml",
            "mkdocs.code.yml",
            "CHANGELOG.md",
        ]
    ) == {"sdk": False, "code": True, "engine": True}


def test_a_page_of_locus_code_alone_runs_the_engine_that_checks_it() -> None:
    # locus-code/tests/test_docs_tools.py holds docs/code/tools-reference.md to the tools.
    assert needs(["docs/code/tools-reference.md"]) == {"sdk": False, "code": False, "engine": True}


def test_the_changelog_alone_runs_neither() -> None:
    assert needs(["CHANGELOG.md"]) == {"sdk": False, "code": False, "engine": False}


@pytest.mark.parametrize("path", ["src/locus/agent/agent.py", "pyproject.toml"])
def test_the_sdk_under_the_engine_runs_the_sdk_s_jobs_and_the_engine(path: str) -> None:
    assert needs([path]) == {"sdk": True, "code": False, "engine": True}


@pytest.mark.parametrize(
    "path",
    [
        "tests/unit/test_agent.py",
        "docs/concepts/agent.md",
        "docs/index.md",
        "README.md",
        "examples/notebook_01_hello.py",
        "Dockerfile",
        ".github/workflows/ci.yml",
        ".github/workflows/_test.yml",
        # A folder whose name only starts like Locus Code's.
        "locus-code-notes/plan.md",
        "src/locus_extra/thing.py",
    ],
)
def test_anything_else_is_the_sdk_s_alone(path: str) -> None:
    assert needs([path]) == {"sdk": True, "code": False, "engine": False}


def test_a_change_to_both_runs_both() -> None:
    assert needs(["locus-code/README.md", "src/locus/cli/main.py"]) == {
        "sdk": True,
        "code": True,
        "engine": True,
    }


@pytest.mark.parametrize("path", sorted(ci_changes.WORKFLOWS))
def test_a_workflow_of_locus_code_is_locus_code(path: str) -> None:
    assert (ROOT / path).is_file(), f"{path} is named by the script and does not exist"
    assert needs([path]) == {"sdk": False, "code": True, "engine": True}


def test_the_script_itself_runs_both() -> None:
    """It decides what each pipeline runs, so a change to it is checked by both."""
    assert needs(["scripts/ci_changes.py"]) == {"sdk": True, "code": True, "engine": True}


def test_no_change_runs_nothing_and_blank_lines_are_no_change() -> None:
    assert needs([]) == {"sdk": False, "code": False, "engine": False}
    assert needs(["", "  \n"]) == {"sdk": False, "code": False, "engine": False}


def test_a_path_git_put_in_quotes_is_read_without_them() -> None:
    assert needs(['"locus-code/docs/a b.md"\n'])["code"] is True
    assert needs(['"locus-code/docs/a b.md"\n'])["sdk"] is False


def test_it_answers_in_the_lines_a_workflow_step_keeps(tmp_path: Path) -> None:
    changed = tmp_path / "changed"
    changed.write_text("locus-code/pyproject.toml\n", encoding="utf-8")
    with changed.open(encoding="utf-8") as paths:
        done = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "ci_changes.py")],
            stdin=paths,
            capture_output=True,
            text=True,
            check=True,
        )
    assert done.stdout == "sdk=false\ncode=true\nengine=true\n"


def test_with_no_change_to_read_everything_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert ci_changes.main(["--all"]) == 0
    assert capsys.readouterr().out == "sdk=true\ncode=true\nengine=true\n"
    # A push to a branch that did not exist: there is no commit before it.
    assert ci_changes.main(["--diff", f"{'0' * 40}..abc1234"]) == 0
    assert capsys.readouterr().out == "sdk=true\ncode=true\nengine=true\n"


def test_a_change_is_read_from_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    program = shutil.which("git")
    assert program, "git is needed for this test"

    def git(*args: str) -> str:
        done = subprocess.run(
            [program, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    git("init", "-q")
    (tmp_path / "README.md").write_text("one\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "--no-gpg-sign", "-m", "one")
    base = git("rev-parse", "HEAD")
    (tmp_path / "locus-code").mkdir()
    (tmp_path / "locus-code" / "install.sh").write_text("two\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "--no-gpg-sign", "-m", "two")
    head = git("rev-parse", "HEAD")

    monkeypatch.chdir(tmp_path)
    assert ci_changes.main(["--diff", f"{base}...{head}"]) == 0
    assert capsys.readouterr().out == "sdk=false\ncode=true\nengine=true\n"
    # A commit git does not know stops the job. It does not skip its tests.
    with pytest.raises(SystemExit, match="git diff"):
        ci_changes.main(["--diff", f"{'1' * 40}...{head}"])


# ---------------------------------------------------------- the workflows --


def test_the_pipeline_of_locus_code_starts_for_the_paths_the_script_names() -> None:
    """A path in one list and not in the other starts a run that does nothing, or none at all."""
    on = _workflow("locus-code.yml")["on"]
    expected = sorted(
        [
            f"{ci_changes.FOLDER}**",
            f"{ci_changes.PAGES}**",
            *(
                f"{place}**" if place.endswith("/") else place
                for place in ci_changes.SDK_UNDER_THE_ENGINE
            ),
            *ci_changes.SHARED,
            *ci_changes.WORKFLOWS,
        ]
    )
    assert sorted(on["pull_request"]["paths"]) == expected
    assert sorted(on["push"]["paths"]) == expected
    assert on["push"]["branches"] == ["main"]
    assert "workflow_dispatch" in on
    # Every path that starts it has a job to run.
    for pattern in expected:
        sample = pattern.replace("**", "some/file.py")
        assert needs([sample])["engine"] is True, f"{pattern} starts the workflow and runs no job"


def test_the_pipeline_of_locus_code_runs_each_part_for_its_own_changes() -> None:
    jobs = _workflow("locus-code.yml")["jobs"]
    assert jobs["client"]["uses"] == "./.github/workflows/_client.yml"
    assert jobs["engine"]["uses"] == "./.github/workflows/_engine.yml"
    assert jobs["download"]["uses"] == "./.github/workflows/_download.yml"
    assert jobs["client"]["if"] == "needs.changes.outputs.code == 'true'"
    assert jobs["engine"]["if"] == "needs.changes.outputs.engine == 'true'"
    assert jobs["download"]["if"].startswith("needs.changes.outputs.code == 'true'")
    # One status for the pipeline, which waits for every job and runs when one failed.
    success = jobs["success"]
    assert success["name"] == "Locus Code Success"
    assert success["if"] == "always()"
    assert sorted(success["needs"]) == sorted(set(jobs) - {"success"})


def test_the_sdk_s_workflow_does_not_build_locus_code() -> None:
    jobs = _workflow("ci.yml")["jobs"]
    called = {job.get("uses", "") for job in jobs.values()}
    for workflow in ("_client.yml", "_engine.yml", "_download.yml"):
        assert f"./.github/workflows/{workflow}" not in called, f"ci.yml still runs {workflow}"


def test_the_sdk_s_workflow_skips_only_what_is_made_from_the_sdk() -> None:
    jobs = _workflow("ci.yml")["jobs"]
    skipped = {name for name, job in jobs.items() if "outputs.sdk" in str(job.get("if", ""))}
    assert skipped == {"test", "integration", "notebooks", "docker"}
    for name in skipped:
        assert jobs[name]["if"] == "needs.changes.outputs.sdk == 'true'"
        assert jobs[name]["needs"] == "changes"
    # The jobs that read what a change to Locus Code brings along run every time.
    for name in ("lint", "secret-scan", "precommit", "docs-tests"):
        assert "outputs.sdk" not in str(jobs[name].get("if", "")), f"{name} is skipped"
    # A failed ``changes`` skips the jobs behind it: the gate has to see it fail.
    assert "changes" in jobs["ci-success"]["needs"]
    assert jobs["ci-success"]["if"] == "always()"


@pytest.mark.parametrize("name", ["ci.yml", "locus-code.yml"])
def test_the_script_is_read_from_the_merge_with_the_base_branch(name: str) -> None:
    """Not from the pull request's own branch: one cut before the script existed lacks it.

    Checked out there, the job that decides would fail, and every job behind it be skipped.
    """
    steps = _workflow(name)["jobs"]["changes"]["steps"]
    checkout = next(
        step for step in steps if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"] == {"fetch-depth": 0}, "the whole history, and no ref of its own"


def test_a_release_of_locus_code_attaches_nothing_its_checks_did_not_pass() -> None:
    jobs = _workflow("locus-code-release.yml")["jobs"]
    tag = "${{ github.event.release.tag_name || inputs.tag }}"
    for name, workflow in (
        ("client", "_client.yml"),
        ("engine", "_engine.yml"),
        ("download", "_download.yml"),
    ):
        assert jobs[name]["uses"] == f"./.github/workflows/{workflow}"
        assert jobs[name]["with"] == {"ref": tag}, f"{name} is not run on the release's tag"
        assert jobs[name]["needs"] == "version"
    assert sorted(jobs["attach"]["needs"]) == ["client", "download", "engine"]
    assert "always()" not in str(jobs["attach"].get("if", ""))


def _machines() -> list[dict[str, str]]:
    """The kinds of machine a download is built on, and for."""
    rows = _workflow("_download.yml")["jobs"]["build"]["strategy"]["matrix"]["include"]
    return [dict(row) for row in rows]


def test_the_download_is_built_and_tried_on_windows_too() -> None:
    assert {"platform": "windows-x64", "runner": "windows-latest"} in _machines()
    steps = _workflow("_download.yml")["jobs"]["build"]["steps"]
    # Before the checkout: the scripts keep the line ends they are written with.
    assert "core.autocrlf false" in steps[0]["run"]
    assert steps[0]["if"] == "runner.os == 'Windows'"
    # Installed where a person's install goes, once in each PowerShell.
    tried = [step for step in steps if "try-install.ps1" in str(step.get("run", ""))]
    assert [step["run"].split()[0] for step in tried] == ["powershell", "pwsh"]
    for step in tried:
        assert step["if"] == "runner.os == 'Windows'"
    kept = next(step for step in steps if step.get("name") == "Keep this machine's download")
    assert "-${{ matrix.platform }}.zip" in kept["with"]["path"]
    assert "-${{ matrix.platform }}.tar.gz" in kept["with"]["path"]


def test_a_release_attaches_the_download_of_every_machine_it_is_built_on() -> None:
    attach = _workflow("locus-code-release.yml")["jobs"]["attach"]
    listed = next(step["run"] for step in attach["steps"] if "is there" in step.get("name", ""))
    for row in _machines():
        kind = "zip" if row["platform"].startswith("windows") else "tar.gz"
        assert f'"locus-code-$version-{row["platform"]}.{kind}"' in listed


def test_a_release_proves_its_install_line_on_every_kind_of_machine() -> None:
    """After the files are attached, and against them: a line that fails fails the run."""
    verify = _workflow("locus-code-release.yml")["jobs"]["verify"]
    tag = "${{ github.event.release.tag_name || inputs.tag }}"

    assert verify["needs"] == "attach"
    assert "if" not in verify, "it runs whenever the files were attached"
    assert "continue-on-error" not in verify
    assert verify["strategy"]["matrix"]["include"] == _machines()
    assert verify["env"]["LOCUS_CODE_DOWNLOADS"] == (
        "https://github.com/${{ github.repository }}/releases/download"
    )
    steps = verify["steps"]
    for step in steps:
        assert "continue-on-error" not in step
    checkout = next(step for step in steps if str(step.get("uses", "")).startswith("actions/"))
    assert checkout["with"] == {"ref": tag}, "the installer is the one of the tagged tree"

    posix = [step for step in steps if "locus-code/install.sh" in str(step.get("run", ""))]
    assert len(posix) == 1
    assert posix[0]["if"] == "runner.os != 'Windows'"
    # On its standard input, as `curl ... | sh` gives it, and with the
    # runner's own Python and Node.js off the PATH.
    assert "sh < locus-code/install.sh" in posix[0]["run"]
    assert "env -i PATH=" in posix[0]["run"]
    assert "python*|node*" in posix[0]["run"]
    for line in ("locus --version", 'locus -p "read README.md" -m demo:coder'):
        assert line in posix[0]["run"]

    windows = [step for step in steps if "try-install.ps1" in str(step.get("run", ""))]
    assert [step["run"].split()[0] for step in windows] == ["powershell", "pwsh"]
    for step in windows:
        assert step["if"] == "runner.os == 'Windows'"
        assert '-Downloads "%LOCUS_CODE_DOWNLOADS%"' in step["run"]


@pytest.mark.parametrize("name", ["_client.yml", "_engine.yml", "_download.yml"])
def test_each_part_can_be_run_on_a_tag(name: str) -> None:
    workflow = _workflow(name)
    assert "ref" in workflow["on"]["workflow_call"]["inputs"]
    checkouts = [
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert checkouts, f"{name} checks nothing out"
    for step in checkouts:
        assert step["with"]["ref"] == "${{ inputs.ref }}"
