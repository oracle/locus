# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Where credentials are kept under a home folder is closed to a sandboxed command.

The list is the stores a tool keeps a sign-in in and nothing else of its own:
a file that holds a tool's ordinary settings as well stays open, because the
tool stops when it cannot read it, and is closed by naming it in ``denyRead``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from hardening_sandbox_support import (
    NO_SANDBOX_ON_WINDOWS,
    Place,
    arguments,
    inside,
    make_place,
    mounts,
    profile,
    real,
    refused,
)
from locus_code.engine import sandbox

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason=NO_SANDBOX_ON_WINDOWS)


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    return make_place(tmp_path, monkeypatch)


#: A sign-in kept in a file of its own.
FILES = (
    ".config/git/credentials",
    ".pgpass",
    ".mylogin.cnf",
    ".vault-token",
    ".boto",
    ".s3cfg",
    ".databrickscfg",
    ".claude.json",
    ".cargo/credentials",
    ".pulumi/credentials.json",
    ".config/containers/auth.json",
    ".config/helm/registry/config.json",
    ".composer/auth.json",
    ".config/composer/auth.json",
    ".config/pypoetry/auth.toml",
    "Library/Application Support/pypoetry/auth.toml",
    ".m2/settings-security.xml",
    ".sbt/.credentials",
    ".ivy2/.credentials",
    ".cache/huggingface/token",
)

#: A folder that holds sign-ins, keys or the sessions of a browser.
FOLDERS = (
    ".git-credential-cache",
    ".cache/git/credential",
    ".config/glab-cli",
    ".config/hub",
    ".subversion/auth",
    ".config/rclone",
    ".config/doctl",
    ".config/op",
    ".1password",
    ".password-store",
    ".config/sops",
    "Library/Application Support/sops",
    ".local/share/uv/credentials",
    ".kaggle",
    ".huggingface",
    ".cache/huggingface/stored_tokens",
    ".gemini",
    ".qwen",
    ".config/github-copilot",
    ".local/share/opencode",
    ".local/share/keyrings",
    ".local/share/kwalletd",
    ".mozilla",
    ".config/google-chrome",
    ".config/chromium",
    ".config/microsoft-edge",
    ".config/BraveSoftware",
    "Library/Cookies",
    "Library/Safari",
    "Library/Application Support/Firefox",
    "Library/Application Support/Google/Chrome",
    "Library/Application Support/Chromium",
    "Library/Application Support/Microsoft Edge",
    "Library/Application Support/BraveSoftware",
)

#: A tool's settings, which can hold a token next to them. Open, as the page says.
SHARED = (".npmrc", ".yarnrc.yml", ".m2/settings.xml", ".gradle/gradle.properties", ".my.cnf")


def _put(place: Place, name: str, *, folder: bool) -> Path:
    """Something made up at ``name`` under the home folder, and the file to read there."""
    path = place.person / name
    if folder:
        path.mkdir(parents=True)
        path = path / "kept"
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("a made-up sign-in\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("name", FILES)
def test_a_file_that_holds_a_sign_in_is_closed(place: Place, name: str) -> None:
    kept = _put(place, name, folder=False)
    layout = place.policy().layout(place.project)
    assert layout.blocks_read(kept)
    assert layout.blocks_write(kept) is not None
    # The same on both systems: the profile names it, and the mounts cover it.
    assert f'(subpath "{kept}")' in profile(place).split("(deny file-read* ", 1)[1].splitlines()[0]
    line = arguments(place)
    assert str(kept) in [line[at + 2] for at, word in enumerate(line) if word == "--ro-bind"]
    assert line[line.index(str(kept)) - 1] == "/dev/null"


@pytest.mark.parametrize("name", FOLDERS)
def test_a_folder_that_holds_sign_ins_is_closed(place: Place, name: str) -> None:
    kept = _put(place, name, folder=True)
    layout = place.policy().layout(place.project)
    assert layout.blocks_read(kept)
    assert layout.blocks_read(kept.parent)
    assert layout.blocks_write(kept) is not None
    denied = profile(place).split("(deny file-read* ", 1)[1].splitlines()[0]
    assert f'(subpath "{kept.parent}")' in denied
    assert str(kept.parent) in mounts(arguments(place), "--tmpfs")


@pytest.mark.parametrize("name", SHARED)
def test_a_tools_own_settings_stay_open(place: Place, name: str) -> None:
    kept = _put(place, name, folder=False)
    layout = place.policy().layout(place.project)
    assert not layout.blocks_read(kept)
    # Named in the settings, it is closed like the rest.
    closed = place.policy({"enabled": True, "denyRead": [f"~/{name}"]}).layout(place.project)
    assert closed.blocks_read(kept)


def test_what_was_closed_before_still_is(place: Place) -> None:
    layout = place.policy().layout(place.project)
    for name in (".ssh", ".aws", ".oci", ".netrc", ".gnupg", ".kube", ".config/gh", ".pypirc"):
        assert layout.blocks_read(place.person / name), name
    assert layout.blocks_read(place.locus / "credentials.json")


def test_a_project_among_them_is_still_read(place: Place) -> None:
    project = place.person / ".config" / "rclone" / "work"
    project.mkdir(parents=True)
    layout = place.policy().layout(project)
    assert not layout.blocks_read(project / "notes.txt")
    assert layout.blocks_read(place.person / ".config" / "rclone" / "rclone.conf")


def test_the_page_names_every_closed_place() -> None:
    page = Path(__file__).resolve().parents[2] / "docs" / "code" / "sandbox.md"
    if not page.is_file():
        pytest.skip("the documentation is not part of this checkout")
    text = page.read_text(encoding="utf-8")
    table = text.split("| Kind | Closed |", 1)[1].split("\n\n", 1)[0]
    under = "Library/Application Support/"
    named = set()
    for row in table.splitlines():
        shown = re.findall(r"`([^`]+)`", row)
        # One row names a folder and then what is closed under it.
        if f"`{under.rstrip('/')}`" in row:
            at = shown.index(under.rstrip("/"))
            shown = [*shown[:at], *(under + name for name in shown[at + 1 :])]
        named.update(shown)
    assert named == set(sandbox.DENY_READ)


@real
def test_real_a_sign_in_is_not_read_from_inside(place: Place) -> None:
    for name in (".pgpass", ".config/git/credentials", ".vault-token"):
        _put(place, name, folder=False)
    _put(place, ".password-store", folder=True)
    _put(place, ".npmrc", folder=False)
    for name in (".pgpass", ".config/git/credentials", ".vault-token", ".password-store/kept"):
        code, output = inside(place, f'cat "$HOME/{name}"')
        assert "made-up" not in output, name
        assert code != 0 and refused(output), (name, output)
    code, output = inside(place, 'cat "$HOME/.npmrc"')
    assert code == 0 and "made-up" in output, output
