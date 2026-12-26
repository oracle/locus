# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus upgrade`` and the notice of a newer Locus Code."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from locus_code import __version__
from locus_code.cli import base, entry, routing, upgrade


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCUS_CODE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LOCUS_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("CI", raising=False)
    # No test here starts npm or pipx: a machine without them plans the same.
    monkeypatch.setattr(upgrade, "_program", lambda name: f"/opt/tools/{name}")


def test_only_locus_code_tags_count() -> None:
    releases = [
        {"tag_name": "v99.0.0"},
        {"tag_name": "locus-code-v0.1.4"},
        {"tag_name": "locus-code-v0.1.10"},
        {"tag_name": "locus-code-v1.0.0", "prerelease": True},
    ]
    assert upgrade.latest_from(releases) == "0.1.10"


def test_upgrade_is_locus_codes_own_command() -> None:
    assert "upgrade" in base.COMMANDS
    assert routing.route(["upgrade"]) == ("code", ["upgrade"])


def test_install_kind(tmp_path) -> None:
    site = tmp_path / "lib" / "site-packages" / "locus_code"
    standalone = tmp_path / "standalone" / "python"
    standalone.mkdir(parents=True)
    (tmp_path / "standalone" / "PLATFORM").write_text("macos-arm64")
    assert upgrade.install_kind(standalone, site) == "standalone"
    npm = tmp_path / "engine" / "0.1.4" / "venv"
    npm.mkdir(parents=True)
    (npm.parent / "installed.json").write_text("{}")
    assert upgrade.install_kind(npm, site) == "npm"
    assert upgrade.install_kind(tmp_path / "pipx" / "venvs" / "locus-code", site) == "pipx"
    assert upgrade.install_kind(tmp_path / "venv", site) == "pip"
    assert upgrade.install_kind(tmp_path / "venv", tmp_path / "src" / "locus_code") == "source"


def test_plans_use_the_release_files() -> None:
    npm = upgrade.plan("npm", "0.2.0")
    assert npm is not None and npm[-1].endswith("/locus-code-v0.2.0/locus-code-0.2.0.tgz")
    pipx = upgrade.plan("pipx", "0.2.0")
    assert pipx is not None and pipx[-1].endswith("/locus_code-0.2.0-py3-none-any.whl")
    assert upgrade.plan("standalone", "0.2.0") is None


def test_notice(monkeypatch) -> None:
    monkeypatch.setattr(upgrade, "remembered", lambda: ("99.0.0", True))
    line = upgrade.notice()
    assert line is not None and "99.0.0" in line and "locus upgrade" in line
    monkeypatch.setenv("LOCUS_NO_UPDATE_CHECK", "1")
    assert upgrade.notice() is None


def test_notice_never_waits_on_the_network(monkeypatch) -> None:
    import json
    import sys
    import time

    monkeypatch.setattr(
        upgrade, "fetch_releases", lambda: pytest.fail("looked up in the foreground")
    )
    started = []
    monkeypatch.setattr(upgrade.subprocess, "Popen", lambda argv, **kw: started.append(argv))

    assert upgrade.notice() is None
    assert started[0][0] == sys.executable
    assert "locus_code.cli.upgrade" in started[0][-1]

    upgrade.cache_path().parent.mkdir(parents=True, exist_ok=True)
    upgrade.cache_path().write_text(json.dumps({"checked": time.time(), "latest": "99.0.0"}))
    line = upgrade.notice()
    assert line is not None
    assert "99.0.0" in line
    assert len(started) == 1


def test_check_and_up_to_date(monkeypatch, capsys) -> None:
    monkeypatch.setattr(upgrade, "latest_version", lambda **_: "99.0.0")
    assert entry.main(["upgrade", "--check"]) == 0
    assert "99.0.0 is available" in capsys.readouterr().out
    monkeypatch.setattr(upgrade, "latest_version", lambda **_: __version__)
    assert entry.main(["upgrade"]) == 0
    assert "is the latest release" in capsys.readouterr().out


def test_upgrade_runs_the_plan(monkeypatch) -> None:
    ran = []
    monkeypatch.setattr(upgrade, "latest_version", lambda **_: "99.0.0")
    monkeypatch.setattr(upgrade, "install_kind", lambda: "pipx")
    monkeypatch.setattr(upgrade.subprocess, "call", lambda cmd: ran.append(cmd) or 0)
    assert entry.main(["upgrade"]) == 0
    assert ran and ran[0][-1].endswith("locus_code-99.0.0-py3-none-any.whl")


def test_upgrade_to_a_named_version(monkeypatch) -> None:
    ran = []
    monkeypatch.setattr(upgrade, "install_kind", lambda: "pip")
    monkeypatch.setattr(upgrade.subprocess, "call", lambda cmd: ran.append(cmd) or 0)
    assert entry.main(["upgrade", "--version", "0.1.3"]) == 0
    assert ran[0][-1].endswith("/locus-code-v0.1.3/locus_code-0.1.3-py3-none-any.whl")
    assert entry.main(["upgrade", "--version", "latest"]) == 2


def test_source_checkout_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(upgrade, "latest_version", lambda **_: "99.0.0")
    monkeypatch.setattr(upgrade, "install_kind", lambda: "source")
    assert entry.main(["upgrade"]) == 1


def test_an_optional_part_is_added_in_the_words_for_the_install() -> None:
    from locus_code.engine import installed

    assert installed.adding("ssh", "pip") == "Add it with:  pip install 'locus-code[ssh]'"
    assert installed.adding("ssh", "pipx") == "Add it with:  pipx inject locus-code paramiko"
    # Into the Python the engine runs on, where npm set one up and in a checkout.
    for kind in ("npm", "source"):
        said = installed.adding("telemetry", kind)
        assert said.startswith(f"Add it with:  {sys.executable} -m pip install ")
        assert said.endswith("opentelemetry-sdk opentelemetry-exporter-otlp")
    # The download has no package installer: no line is given that could not work.
    alone = installed.adding("openshell", "standalone")
    assert "pip install" not in alone and "pipx or npm" in alone
    # Every extra the engine names a part for is one the package has.
    extras = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    for part in installed.PARTS:
        assert f'\n{part} = ["locus-sdk[{part}]' in extras, part
