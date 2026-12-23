# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus upgrade`` and the notice of a newer SDK release."""

from __future__ import annotations

import json
import sys
import time

import pytest

from locus import __version__, cli, update


RELEASES = [
    {"tag_name": "locus-code-v9.9.9", "draft": False, "prerelease": False},
    {"tag_name": "v99.0.0", "draft": False, "prerelease": True},
    {"tag_name": "v98.0.0", "draft": True, "prerelease": False},
    {"tag_name": "v6.10.0", "draft": False, "prerelease": False},
    {"tag_name": "v50.1.2", "draft": False, "prerelease": False},
    {"tag_name": "v50.1.10", "draft": False, "prerelease": False},
]


@pytest.fixture(autouse=True)
def _cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv("LOCUS_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("CI", raising=False)


def test_latest_skips_other_products_drafts_and_prereleases() -> None:
    assert update.latest_from(RELEASES) == "50.1.10"
    assert update.latest_from([]) is None


def test_is_newer_compares_numbers_not_text() -> None:
    assert update.is_newer("6.10.0", "6.9.9")
    assert not update.is_newer("6.9.0", "6.9.0")
    assert not update.is_newer("garbage", "6.9.0")


def test_lookup_is_cached_for_a_day_and_failures_too(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(update, "fetch_releases", lambda: calls.append(1) or RELEASES)
    assert update.latest_version(now=1000.0) == "50.1.10"
    assert update.latest_version(now=1000.0 + 3600) == "50.1.10"
    assert len(calls) == 1
    update.latest_version(now=1000.0 + update.CHECK_EVERY_SECONDS + 1)
    assert len(calls) == 2

    def offline():
        raise OSError("no network")

    monkeypatch.setattr(update, "fetch_releases", offline)
    assert update.latest_version(refresh=True, now=5.0) is None
    assert json.loads(update.cache_path().read_text())["latest"] is None


def test_notice_only_on_a_terminal_and_not_when_turned_off(monkeypatch) -> None:
    monkeypatch.setattr(update, "remembered", lambda: ("50.1.10", True))
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    line = update.notice("6.0.0")
    assert line is not None
    assert "50.1.10" in line
    assert "locus upgrade" in line
    assert update.notice("50.1.10") is None
    monkeypatch.setenv("LOCUS_NO_UPDATE_CHECK", "1")
    assert update.notice("6.0.0") is None
    monkeypatch.delenv("LOCUS_NO_UPDATE_CHECK")
    monkeypatch.setenv("CI", "true")
    assert update.notice("6.0.0") is None


def test_notice_never_waits_on_the_network(monkeypatch) -> None:
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    monkeypatch.setattr(
        update, "fetch_releases", lambda: pytest.fail("looked up in the foreground")
    )
    started = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda argv, **kw: started.append((argv, kw)))

    # Nothing known yet: no line now, a lookup started apart for the next command.
    assert update.notice("6.0.0") is None
    assert len(started) == 1
    argv, options = started[0]
    assert argv[0] == sys.executable
    assert "latest_version(refresh=True)" in argv[-1]
    assert options["stdout"] is update.subprocess.DEVNULL

    # A stale answer is still shown, and looked up again apart.
    update.cache_path().parent.mkdir(parents=True, exist_ok=True)
    update.cache_path().write_text(json.dumps({"checked": 0, "latest": "50.1.10"}))
    line = update.notice("6.0.0")
    assert line is not None
    assert "50.1.10" in line
    assert len(started) == 2

    # A fresh answer: no lookup at all.
    update.cache_path().write_text(json.dumps({"checked": time.time(), "latest": "50.1.10"}))
    assert update.notice("6.0.0") is not None
    assert len(started) == 2


def test_upgrade_check_reports_without_installing(monkeypatch, capsys) -> None:
    monkeypatch.setattr(update, "latest_version", lambda **_: "999.0.0")
    monkeypatch.setattr(update, "run_upgrade", lambda v: pytest.fail("must not install"))
    assert cli.main(["upgrade", "--check"]) == 0
    assert "999.0.0 is available" in capsys.readouterr().out


def test_upgrade_installs_the_latest_into_this_python(monkeypatch, capsys) -> None:
    ran = []
    monkeypatch.setattr(update, "latest_version", lambda **_: "999.0.0")
    monkeypatch.setattr(update, "run_upgrade", lambda v: ran.append(v) or 0)
    assert cli.main(["upgrade"]) == 0
    assert ran == ["999.0.0"]
    command = update.upgrade_command("999.0.0")
    assert "locus-sdk==999.0.0" in command


def test_upgrade_when_already_latest_or_offline(monkeypatch, capsys) -> None:
    monkeypatch.setattr(update, "latest_version", lambda **_: __version__)
    assert cli.main(["upgrade"]) == 0
    assert "is the latest release" in capsys.readouterr().out
    monkeypatch.setattr(update, "latest_version", lambda **_: None)
    assert cli.main(["upgrade"]) == 1


def test_fetch_releases_reads_the_github_list(monkeypatch) -> None:
    import io

    seen = []

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout):
        seen.append((request.full_url, request.get_header("User-agent"), timeout))
        return Reply(json.dumps([*RELEASES, "not a release"]).encode())

    monkeypatch.setattr(update.urllib.request, "urlopen", urlopen)
    assert update.fetch_releases() == RELEASES
    assert seen == [(update.RELEASES_API, "locus-sdk-update-check", update.TIMEOUT_SECONDS)]

    monkeypatch.setattr(update.urllib.request, "urlopen", lambda r, timeout: Reply(b"{}"))
    assert update.fetch_releases() == []


def test_a_lower_release_after_a_higher_one_is_ignored() -> None:
    ordered = [{"tag_name": "v7.0.0"}, {"tag_name": "v6.0.0"}, {"tag_name": "vbeta"}]
    assert update.latest_from(ordered) == "7.0.0"


def test_background_lookup_is_detached_and_survives_a_failed_start(monkeypatch) -> None:
    started = []
    monkeypatch.setattr(update.subprocess, "Popen", lambda argv, **kw: started.append(kw))
    update.refresh_in_background()
    assert started[0].get("start_new_session") is True or "creationflags" in started[0]

    def cannot_start(argv, **kw):
        raise OSError("no fork")

    monkeypatch.setattr(update.subprocess, "Popen", cannot_start)
    update.refresh_in_background()  # does not raise


def test_background_lookup_on_windows_uses_creation_flags(monkeypatch) -> None:
    started = []
    monkeypatch.setattr(update.os, "name", "nt")
    monkeypatch.setattr(update.subprocess, "Popen", lambda argv, **kw: started.append(kw))
    update.refresh_in_background()
    assert "creationflags" in started[0]
    assert "start_new_session" not in started[0]


def test_an_unwritable_cache_still_answers(monkeypatch, tmp_path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setenv("XDG_CACHE_HOME", str(blocker))
    monkeypatch.setattr(update, "fetch_releases", lambda: RELEASES)
    assert update.latest_version(refresh=True) == "50.1.10"


def test_upgrade_uses_uv_where_there_is_no_pip(monkeypatch) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(update.shutil, "which", lambda name: "/bin/uv" if name == "uv" else None)
    assert update.upgrade_command("7.0.0") == [
        "/bin/uv",
        "pip",
        "install",
        "--python",
        sys.executable,
        "--upgrade",
        "locus-sdk==7.0.0",
    ]


def test_run_upgrade_returns_the_installer_exit_code(monkeypatch) -> None:
    ran = []
    monkeypatch.setattr(update.subprocess, "call", lambda argv: ran.append(argv) or 3)
    assert update.run_upgrade("7.0.0") == 3
    assert "locus-sdk==7.0.0" in ran[0]
