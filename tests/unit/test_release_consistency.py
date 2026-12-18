# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Tests for the release-metadata consistency check.

The check exists because a human checklist failed: SECURITY.md claimed 2.1.x
support while the package shipped 2.10.0. So the tests that matter are the
ones proving it *fails* on each kind of drift — a consistency checker that
only ever passes is indistinguishable from no checker at all.

Each test builds a complete, self-consistent repo in a tmp_path and then
breaks exactly one thing, so a failure names the drift rather than a fixture.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_consistency.py"


def _load(root: Path):
    """Import the script with its ROOT pointed at a throwaway repo."""
    spec = importlib.util.spec_from_file_location(f"_rc_{root.name}", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.ROOT = root
    return module


def _repo(
    tmp_path: Path,
    *,
    pyproject: str = "2.11.0",
    dunder: str = "2.11.0",
    changelog: str = "2.11.0",
    security_major: str = "2",
    plugin: str | None = "",
) -> Path:
    """A complete repo, consistent unless a caller asks for drift."""
    (tmp_path / "src" / "locus").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "locus-sdk"\nversion = "{pyproject}"\n'
    )
    (tmp_path / "src" / "locus" / "__init__.py").write_text(f'__version__ = "{dunder}"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [Unreleased]\n\n## [{changelog}] - 2026-08-16\n\n- a change\n"
    )
    (tmp_path / "SECURITY.md").write_text(
        f"# Security Policy\n\n## Supported Versions\n\n"
        f"| Latest `{security_major}.x` minor | yes |\n"
    )
    if plugin is not None:  # "" follows the package version; None leaves the manifest out
        (tmp_path / ".agents").mkdir()
        (tmp_path / ".agents" / "plugin.json").write_text(
            f'{{"name": "locus-sdk", "version": "{plugin or pyproject}"}}\n'
        )
    return tmp_path


# ------------------------------------------------------------------ passes --


def test_a_consistent_repo_passes(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path))
    version = module.check_versions_agree(verbose=False)
    module.check_changelog(version, verbose=False)
    module.check_security_major(version, verbose=False)
    assert version == "2.11.0"


def test_the_real_repo_is_consistent() -> None:
    """The check must pass against the repo it ships in."""
    module = _load(SCRIPT.parent.parent)
    version = module.check_versions_agree(verbose=False)
    module.check_changelog(version, verbose=False)
    module.check_security_major(version, verbose=False)
    module.check_released_sections(verbose=False)


# ----------------------------------------------------------------- catches --


def test_desynced_versions_name_both_values(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path, pyproject="2.12.0", dunder="2.11.0"))
    with pytest.raises(module.ConsistencyError) as exc:
        module.check_versions_agree(verbose=False)
    assert "2.12.0" in str(exc.value)
    assert "2.11.0" in str(exc.value)


def test_missing_changelog_entry_lists_what_was_found(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path, changelog="2.99.0"))
    with pytest.raises(module.ConsistencyError) as exc:
        module.check_changelog("2.11.0", verbose=False)
    assert "no entry for 2.11.0" in str(exc.value)
    assert "2.99.0" in str(exc.value)


def test_unreleased_heading_alone_is_not_enough(tmp_path: Path) -> None:
    """`## [Unreleased]` is the working area, not a record of what shipped."""
    root = _repo(tmp_path)
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n\n- pending\n")
    module = _load(root)
    with pytest.raises(module.ConsistencyError, match=r"no entry for 2\.11\.0"):
        module.check_changelog("2.11.0", verbose=False)


def test_security_covering_the_wrong_major_is_caught(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path, security_major="9"))
    with pytest.raises(module.ConsistencyError) as exc:
        module.check_security_major("2.11.0", verbose=False)
    assert "`2.x`" in str(exc.value)
    assert "['9']" in str(exc.value)


def test_a_plugin_manifest_left_at_the_last_version_is_caught(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path, plugin="2.10.0"))
    with pytest.raises(module.ConsistencyError) as exc:
        module.check_plugin_version("2.11.0", verbose=False)
    assert "2.11.0" in str(exc.value)
    assert "2.10.0" in str(exc.value)


def test_a_missing_plugin_manifest_is_a_failure(tmp_path: Path) -> None:
    module = _load(_repo(tmp_path, plugin=None))
    with pytest.raises(module.ConsistencyError, match=r"\.agents/plugin\.json is missing"):
        module.check_plugin_version("2.11.0", verbose=False)


def test_a_plugin_manifest_that_is_not_json_is_a_failure(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / ".agents" / "plugin.json").write_text("{not json")
    module = _load(root)
    with pytest.raises(module.ConsistencyError, match=r"not valid JSON"):
        module.check_plugin_version("2.11.0", verbose=False)


def test_a_missing_document_is_a_failure_not_a_crash(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "SECURITY.md").unlink()
    module = _load(root)
    with pytest.raises(module.ConsistencyError, match=r"SECURITY\.md is missing"):
        module.check_security_major("2.11.0", verbose=False)


def test_missing_dunder_version_is_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "src" / "locus" / "__init__.py").write_text("# no version here\n")
    module = _load(root)
    with pytest.raises(module.ConsistencyError, match=r"declares no __version__"):
        module.dunder_version()


# -------------------------------------------------------------------- main --


def test_main_returns_zero_on_a_consistent_repo(tmp_path: Path, monkeypatch) -> None:
    module = _load(_repo(tmp_path))
    monkeypatch.setattr(sys, "argv", ["check_release_consistency.py"])
    assert module.main() == 0


def test_main_returns_one_and_explains_on_drift(tmp_path: Path, monkeypatch, capsys) -> None:
    module = _load(_repo(tmp_path, pyproject="2.12.0", dunder="2.11.0"))
    monkeypatch.setattr(sys, "argv", ["check_release_consistency.py"])
    assert module.main() == 1
    assert "cannot agree with itself" in capsys.readouterr().err


def test_verbose_reports_each_passing_check(tmp_path: Path, monkeypatch, capsys) -> None:
    module = _load(_repo(tmp_path))
    monkeypatch.setattr(sys, "argv", ["check_release_consistency.py", "--verbose"])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "CHANGELOG.md" in out
    assert "SECURITY.md" in out


# ------------------------------------------------- released sections vs tags --


def _git(root: Path, *args: str) -> str:
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "PATH": os.environ["PATH"],
    }
    git = shutil.which("git")
    assert git is not None, "these tests need git on PATH"
    return subprocess.run(
        [git, "-C", str(root), "-c", "commit.gpgsign=false", *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout


def _tagged_repo(tmp_path: Path) -> Path:
    """The consistent repo at 3.11.0, committed and tagged ``v3.11.0`` as released."""
    root = _repo(
        tmp_path, pyproject="3.11.0", dunder="3.11.0", changelog="3.11.0", security_major="3"
    )
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "Release 3.11.0")
    _git(root, "tag", "v3.11.0")
    return root


def _changelog(root: Path) -> Path:
    return root / "CHANGELOG.md"


def test_a_released_section_unchanged_since_its_tag_passes(tmp_path: Path, capsys) -> None:
    module = _load(_tagged_repo(tmp_path))
    module.check_released_sections(verbose=True)
    assert "1 released sections unchanged since their tags" in capsys.readouterr().out


def test_an_entry_added_after_the_tag_is_caught(tmp_path: Path) -> None:
    """The 6.0.0 and 6.1.0 incident: a PR merged after the tag lands its
    Unreleased hunk inside the released section."""
    root = _tagged_repo(tmp_path)
    text = _changelog(root).read_text()
    _changelog(root).write_text(
        text + "- **A fix merged after the tag.** It is not in the wheel.\n"
    )
    module = _load(root)
    with pytest.raises(module.ConsistencyError) as exc:
        module.check_released_sections(verbose=False)
    message = str(exc.value)
    assert "[3.11.0] section has 1 more entry" in message
    assert "A fix merged after the tag" in message
    assert "## [Unreleased]" in message


def test_rewording_an_existing_entry_after_the_tag_is_allowed(tmp_path: Path) -> None:
    """Link rewrites and renames touch released sections; only new entries are
    claims about the wheel."""
    root = _tagged_repo(tmp_path)
    text = _changelog(root).read_text()
    _changelog(root).write_text(
        text.replace("- a change\n", "- a change, reworded\n  on two lines\n")
    )
    module = _load(root)
    module.check_released_sections(verbose=False)


def test_a_section_whose_tag_does_not_exist_yet_is_skipped(tmp_path: Path, capsys) -> None:
    """The release PR renames Unreleased before the tag exists."""
    root = _tagged_repo(tmp_path)
    text = _changelog(root).read_text()
    _changelog(root).write_text(
        text.replace(
            "## [Unreleased]\n", "## [Unreleased]\n\n## [3.12.0] - 2026-08-17\n\n- shipping next\n"
        )
    )
    module = _load(root)
    module.check_released_sections(verbose=True)
    out = capsys.readouterr().out
    assert "1 released sections unchanged" in out
    assert "no tag yet for 3.12.0" in out


def test_a_section_absent_at_its_own_tag_is_caught(tmp_path: Path) -> None:
    root = _tagged_repo(tmp_path)
    _git(root, "tag", "v3.12.0")  # tagged before the section was written
    text = _changelog(root).read_text()
    _changelog(root).write_text(
        text.replace("## [Unreleased]\n", "## [Unreleased]\n\n## [3.12.0] - 2026-08-17\n\n- late\n")
    )
    module = _load(root)
    with pytest.raises(
        module.ConsistencyError, match=r"\[3\.12\.0\] section that does not exist at tag v3\.12\.0"
    ):
        module.check_released_sections(verbose=False)


def test_sections_before_the_guarded_floor_are_not_compared(tmp_path: Path) -> None:
    root = _tagged_repo(tmp_path)
    _git(root, "tag", "v1.0.0")
    text = _changelog(root).read_text()
    _changelog(root).write_text(
        text + "\n## [1.0.0] - 2025-01-01\n\n- written long after the tag\n"
    )
    module = _load(root)
    module.check_released_sections(verbose=False)


def test_outside_a_git_checkout_the_comparison_is_skipped(tmp_path: Path, capsys) -> None:
    module = _load(_repo(tmp_path))
    module.check_released_sections(verbose=False)
    assert "not a git checkout" in capsys.readouterr().out


def test_a_checkout_without_tags_says_so(tmp_path: Path, capsys) -> None:
    root = _repo(tmp_path)
    _git(root, "init", "-q")
    module = _load(root)
    module.check_released_sections(verbose=False)
    assert "no release tags in this checkout" in capsys.readouterr().out


def test_main_fails_on_an_entry_added_after_the_tag(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _tagged_repo(tmp_path)
    _changelog(root).write_text(_changelog(root).read_text() + "- after the tag\n")
    module = _load(root)
    monkeypatch.setattr(sys, "argv", ["check_release_consistency.py"])
    assert module.main() == 1
    assert "more entry than it had at tag v3.11.0" in capsys.readouterr().err
