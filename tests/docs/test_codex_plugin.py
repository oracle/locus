# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The Codex plugin is the skill, a manifest and two icons; this keeps the package valid.

``.agents`` is the plugin root. ``scripts/build_codex_plugin.py`` holds the
package rules a public plugin directory publishes and writes the ZIP. The
tests that matter are the ones that break one thing in a copy of the package
and see it named, because a check that only passes is no check.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest
from scripts import build_codex_plugin as plugin

import locus


ROOT = Path(__file__).resolve().parents[2]


def _interface(data: dict[str, Any]) -> dict[str, Any]:
    interface = data["extensions"]["com.openai"]["interface"]
    assert isinstance(interface, dict)
    return interface


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """A copy of the plugin root that a test can break."""
    root = tmp_path / ".agents"
    shutil.copytree(plugin.PLUGIN_ROOT, root)
    return root


def _rewrite(root: Path, change: Any) -> None:
    data = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    change(data)
    (root / "plugin.json").write_text(json.dumps(data), encoding="utf-8")


# ------------------------------------------------------------------ the package


def test_the_package_meets_the_published_rules() -> None:
    assert plugin.problems() == []


def test_the_plugin_states_the_sdk_version() -> None:
    assert plugin.manifest()["version"] == locus.__version__


def test_the_plugin_carries_the_skill_the_wheel_carries() -> None:
    skill = sorted(
        path.relative_to(plugin.PLUGIN_ROOT)
        for path in (ROOT / ".agents" / "skills" / "locus").rglob("*")
        if path.is_file()
    )
    packaged = [path for path in plugin.package_files() if path.parts[0] == "skills"]
    assert packaged == skill
    assert Path("skills/locus/SKILL.md") in packaged


def test_the_icons_are_the_marks_of_the_site() -> None:
    for name in ("mark.svg", "mark-dark.svg"):
        packaged = (plugin.PLUGIN_ROOT / "assets" / name).read_bytes()
        assert packaged == (ROOT / "docs" / "img" / name).read_bytes(), name


def test_the_listing_names_the_product_and_where_to_get_help() -> None:
    data = plugin.manifest()
    interface = _interface(data)
    full_name = "Oracle Generative AI Multi-Agent Reasoning Orchestrator SDK"
    assert full_name in data["description"]
    assert full_name in interface["longDescription"]
    assert "locus-sdk" in interface["longDescription"]
    assert interface["developerName"] == "Oracle"
    assert interface["websiteURL"] == "https://locusagents.ai/"
    assert interface["supportURL"].startswith("https://github.com/oracle/locus/")


def test_the_marketplace_lists_the_plugin_at_the_plugin_root() -> None:
    catalog = json.loads(plugin.MARKETPLACE.read_text(encoding="utf-8"))
    (entry,) = catalog["plugins"]
    assert entry["name"] == plugin.manifest()["name"]
    assert (ROOT / entry["source"]["path"]).resolve() == plugin.PLUGIN_ROOT.resolve()
    assert entry["category"] == _interface(plugin.manifest())["category"]


@pytest.mark.parametrize("page", ["docs/how-to/codex.md", "codex/README.md", "README.md"])
def test_the_pages_give_the_commands_the_catalog_and_the_manifest_imply(page: str) -> None:
    """A renamed marketplace, plugin or skill has to reach the install instructions."""
    market = json.loads(plugin.MARKETPLACE.read_text(encoding="utf-8"))["name"]
    name = plugin.manifest()["name"]
    (skill,) = (path.parent.name for path in plugin.PLUGIN_ROOT.glob("skills/*/SKILL.md"))
    text = (ROOT / page).read_text(encoding="utf-8")
    assert "codex plugin marketplace add oracle/locus" in text
    assert f"codex plugin add {name}@{market}" in text
    assert f"${name}:{skill}" in text


def test_the_guide_covers_the_life_of_an_install() -> None:
    market = json.loads(plugin.MARKETPLACE.read_text(encoding="utf-8"))["name"]
    name = plugin.manifest()["name"]
    text = (ROOT / "docs" / "how-to" / "codex.md").read_text(encoding="utf-8")
    for command in (
        f"codex plugin list -m {market}",
        f"codex plugin marketplace upgrade {market}",
        f"codex plugin remove {name}@{market}",
        f"codex plugin marketplace remove {market}",
    ):
        assert command in text, command


# ---------------------------------------------------------------------- the ZIP


def test_the_zip_holds_the_manifest_the_skill_and_the_icons(tmp_path: Path) -> None:
    target = plugin.build(tmp_path)
    data = plugin.manifest()
    assert target.name == f"{data['name']}-codex-plugin-{data['version']}.zip"
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        assert names == [path.as_posix() for path in plugin.package_files()]
        assert names[0] == "plugin.json"
        assert not any(name.startswith("plugins/") for name in names)
        for name in names:
            assert archive.read(name) == (plugin.PLUGIN_ROOT / name).read_bytes(), name


def test_two_builds_of_one_tree_are_the_same_file(tmp_path: Path) -> None:
    first = plugin.build(tmp_path / "a").read_bytes()
    second = plugin.build(tmp_path / "b").read_bytes()
    assert first == second


def test_main_checks_and_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert plugin.main(["--check"]) == 0
    assert "no problems" in capsys.readouterr().out
    assert plugin.main(["--out", str(tmp_path)]) == 0
    assert len(list(tmp_path.glob("*.zip"))) == 1


def test_main_reports_problems_and_writes_nothing(
    package: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _rewrite(package, lambda data: data.update(name="Locus SDK"))
    monkeypatch.setattr(plugin, "PLUGIN_ROOT", package)
    monkeypatch.setattr(plugin.problems, "__defaults__", (package,))
    out = tmp_path / "out"
    assert plugin.main(["--out", str(out)]) == 1
    assert "name is lowercase" in capsys.readouterr().err
    assert not out.exists()


# ------------------------------------------------------- each rule, broken once


def test_a_copy_of_the_package_is_valid(package: Path) -> None:
    assert plugin.problems(package) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda d: d.update(name="Locus_SDK"), "name is lowercase"),
        (lambda d: d.update(version="6.11"), "version is not MAJOR.MINOR.PATCH"),
        (lambda d: d.update(version="0.0.1"), "is not the SDK's"),
        (lambda d: d.pop("description"), "description is missing"),
        (lambda d: d.update(author={}), "author.name is missing"),
        (lambda d: d.update(homepage="http://locusagents.ai/"), "homepage is not an HTTPS URL"),
        (lambda d: d.update(keywords=["a"] * 2), "keywords are a list"),
        (lambda d: d.update(skills="./skills/"), "unknown field 'skills'"),
        (lambda d: d.update({"$schema": "https://example.com/x.json"}), "$schema is not"),
        (lambda d: d.pop("extensions"), "extensions.com.openai is missing"),
        (lambda d: d["extensions"]["com.openai"].pop("interface"), "interface is missing"),
        (lambda d: d["extensions"]["com.openai"].update(hooks="./hooks.json"), "carries 'hooks'"),
        (lambda d: _interface(d).update(displayName="x" * 31), "displayName is 31 characters"),
        (lambda d: _interface(d).pop("shortDescription"), "shortDescription is missing"),
        (lambda d: _interface(d).update(shortDescription="a\nb"), "shortDescription is one line"),
        (lambda d: _interface(d).update(category=" "), "category is missing"),
        (lambda d: _interface(d).update(capabilities=["x" * 121]), "capabilities are up to 20"),
        (
            lambda d: _interface(d).update(supportURL="https://user:pw@example.com/"),
            "supportURL carries credentials",
        ),
        (lambda d: _interface(d).update(websiteURL="ftp://example.com/"), "websiteURL is not"),
        (lambda d: _interface(d).update(defaultPrompt=["a", "a"]), "defaultPrompt is up to three"),
        (lambda d: _interface(d).update(defaultPrompt="Ask @codex."), "defaultPrompt is up to"),
        (lambda d: _interface(d).update(brandColor="red"), "brandColor is not #RRGGBB"),
        (lambda d: _interface(d).pop("logo"), "interface.logo is missing"),
        (lambda d: _interface(d).update(logo="assets/mark.svg"), "logo is a path that starts"),
        (lambda d: _interface(d).update(logo="./assets/none.svg"), "is not a file in the package"),
        (lambda d: _interface(d).update(logo="./../outside.svg"), "is not a file in the package"),
        (lambda d: _interface(d).update(logo="./plugin.json"), "is not PNG, JPEG, WebP or SVG"),
    ],
)
def test_a_broken_manifest_is_named(package: Path, change: Any, expected: str) -> None:
    _rewrite(package, change)
    found = plugin.problems(package)
    assert any(expected in line for line in found), found


def test_a_manifest_that_is_not_json_is_reported(package: Path) -> None:
    (package / "plugin.json").write_text("{not json", encoding="utf-8")
    (problem,) = plugin.problems(package)
    assert problem.startswith("plugin.json:")
    (package / "plugin.json").write_text("[]", encoding="utf-8")
    assert plugin.problems(package) == ["plugin.json: plugin.json is not a JSON object"]


@pytest.mark.parametrize(
    ("svg", "expected"),
    [
        ('<svg viewBox="0 0 100 50"></svg>', "is not square (100 by 50)"),
        ('<svg viewBox="0 0 24 24"></svg>', "is smaller than 48 by 48"),
        ('<svg width="64" height="32"></svg>', "is not square (64 by 32)"),
        ("<svg></svg>", "has neither a viewBox nor numeric width and height"),
        ("<p>not an image</p>", "has neither a viewBox nor numeric width and height"),
    ],
)
def test_an_icon_that_is_not_a_square_of_48_is_named(
    package: Path, svg: str, expected: str
) -> None:
    (package / "assets" / "mark.svg").write_text(svg, encoding="utf-8")
    found = plugin.problems(package)
    assert any(expected in line for line in found), found


def test_a_png_icon_is_measured(package: Path) -> None:
    def png(width: int, height: int) -> bytes:
        header = width.to_bytes(4, "big") + height.to_bytes(4, "big")
        return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + header + b"\x08\x06\x00\x00\x00"

    def problems_for(data: bytes) -> list[str]:
        (package / "assets" / "icon.png").write_bytes(data)
        _rewrite(package, lambda d: _interface(d).update(logo="./assets/icon.png"))
        return plugin.problems(package)

    assert problems_for(png(64, 64)) == []
    assert any("is not square (64 by 32)" in line for line in problems_for(png(64, 32)))
    assert any("is larger than 4096 pixels" in line for line in problems_for(png(5000, 5000)))
    assert any("is not a PNG file" in line for line in problems_for(b"GIF89a" + b"\x00" * 40))


def test_an_icon_over_the_size_limit_is_named(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plugin, "ICON_MAX_BYTES", 100)
    assert any("is larger than 5 MiB" in line for line in plugin.problems(package))


def test_other_image_formats_are_left_to_the_directory(package: Path) -> None:
    (package / "assets" / "icon.webp").write_bytes(b"RIFF....WEBP")
    _rewrite(package, lambda d: _interface(d).update(logo="./assets/icon.webp"))
    assert plugin.problems(package) == []


@pytest.mark.parametrize("part", [".app.json", "hooks", "mcp.json", ".mcp.json", ".codex-plugin"])
def test_a_part_a_public_directory_does_not_take_is_named(package: Path, part: str) -> None:
    (package / part).mkdir()
    assert any(line.startswith(f"{part}:") for line in plugin.problems(package))


def test_a_skill_needs_front_matter_that_names_it(package: Path) -> None:
    skill = package / "skills" / "locus" / "SKILL.md"
    skill.write_text("# Locus\n", encoding="utf-8")
    found = plugin.problems(package)
    assert "skills/locus/SKILL.md: name is not 'locus'" in found
    assert "skills/locus/SKILL.md: description is missing" in found
    shutil.rmtree(package / "skills" / "locus")
    assert "skills/: no skill with a SKILL.md" in plugin.problems(package)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda c: c.update(name="Oracle Locus"), "name is lowercase"),
        (lambda c: c["plugins"][0].update(name="other"), "no entry for the plugin 'locus-sdk'"),
        (lambda c: c["plugins"][0].update(source="plugins/x"), "source path starts with ./"),
        (
            lambda c: c["plugins"][0].update(source={"source": "local", "path": "./plugins"}),
            "is not the plugin root",
        ),
        (lambda c: c["plugins"][0].pop("policy"), "has no policy.installation"),
        (lambda c: c["plugins"][0]["policy"].pop("authentication"), "no policy.authentication"),
        (lambda c: c["plugins"][0].pop("category"), "has no category"),
    ],
)
def test_a_broken_marketplace_entry_is_named(package: Path, change: Any, expected: str) -> None:
    path = package / "plugins" / "marketplace.json"
    catalog = json.loads(path.read_text(encoding="utf-8"))
    change(catalog)
    path.write_text(json.dumps(catalog), encoding="utf-8")
    found = plugin.problems(package)
    assert any(expected in line for line in found), found


def test_a_missing_marketplace_file_is_named(package: Path) -> None:
    (package / "plugins" / "marketplace.json").unlink()
    assert any(line.endswith("marketplace.json: missing") for line in plugin.problems(package))
