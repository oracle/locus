#!/usr/bin/env python3
# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Check the Codex plugin package and write the ZIP a plugin directory takes.

The plugin root is the repository's ``.agents`` directory: ``plugin.json`` is
the manifest, ``skills/locus`` is the skill the wheel also carries, and
``assets`` holds the icons. ``.agents/plugins/marketplace.json`` lists the
plugin, which is what makes the repository a marketplace Codex can add.

The checks are the package rules OpenAI publishes for a public submission: the
manifest fields and their limits, HTTPS links, square icons, a skills-only
package with no hooks, app mappings or MCP servers, and a version equal to
the SDK's. The ZIP holds the manifest, the skill and the icons and nothing
else, with fixed timestamps so two builds of one commit are the same file.

Run it::

    python scripts/build_codex_plugin.py --check        # validate only
    python scripts/build_codex_plugin.py                # dist/locus-sdk-codex-plugin-<version>.zip
    python scripts/build_codex_plugin.py --out /tmp/out

Exit 0 when the package is valid, 1 otherwise with each problem on a line.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import tomllib
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / ".agents"
MARKETPLACE = PLUGIN_ROOT / "plugins" / "marketplace.json"

SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
EXTENSION = "com.openai"
#: What the portable manifest schema allows at the root; it rejects anything else.
ROOT_FIELDS = frozenset(
    {
        "$schema",
        "name",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
        "extensions",
    }
)
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
VERSION = re.compile(r"\d+\.\d+\.\d+")
COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)

#: Listing text a submission needs, with its limit in characters.
REQUIRED_TEXT = {
    "displayName": 30,
    "shortDescription": 30,
    "longDescription": 4000,
    "developerName": 80,
}
LISTING_URLS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")
ICONS = ("logo", "logoDark", "composerIcon", "composerIconDark")
REQUIRED_ICONS = ("logo", "composerIcon")
ICON_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
ICON_MAX_BYTES = 5 * 1024 * 1024
ICON_MIN_SIDE = 48
ICON_MAX_SIDE = 4096
#: Parts of a plugin a public directory does not take, and this package does not have.
NOT_SUBMITTABLE = (".app.json", "hooks", "mcp.json", ".mcp.json", ".codex-plugin")
#: A date a ZIP can hold, so the archive does not change with the clock.
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def sdk_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def manifest(root: Path = PLUGIN_ROOT) -> dict[str, Any]:
    loaded = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        msg = "plugin.json is not a JSON object"
        raise TypeError(msg)
    return loaded


def package_files(root: Path = PLUGIN_ROOT) -> list[Path]:
    """The files of the package, relative to ``root``: the manifest, the skills and the icons."""
    files = [Path("plugin.json")]
    for part in ("skills", "assets"):
        files += sorted(
            path.relative_to(root)
            for path in (root / part).rglob("*")
            if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store"
        )
    return files


def _https(url: object, limit: int) -> str | None:
    if not isinstance(url, str):
        return "is not a string"
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return "is not an HTTPS URL"
    if parts.username or parts.password:
        return "carries credentials"
    if len(url) > limit:
        return f"is longer than {limit} characters"
    return None


def _svg_side(text: str) -> tuple[float, float] | None:
    tag = re.search(r"<svg\b[^>]*>", text, re.DOTALL)
    if tag is None:
        return None
    box = re.search(r'\bviewBox="([^"]+)"', tag.group(0))
    if box:
        numbers = box.group(1).replace(",", " ").split()
        if len(numbers) == 4:
            return float(numbers[2]), float(numbers[3])
    width = re.search(r'\bwidth="([0-9.]+)(?:px)?"', tag.group(0))
    height = re.search(r'\bheight="([0-9.]+)(?:px)?"', tag.group(0))
    if width and height:
        return float(width.group(1)), float(height.group(1))
    return None


def _icon_problem(path: Path) -> str | None:
    data = path.read_bytes()
    if len(data) > ICON_MAX_BYTES:
        return "is larger than 5 MiB"
    suffix = path.suffix.lower()
    if suffix == ".svg":
        side = _svg_side(data.decode("utf-8", "replace"))
        if side is None:
            return "has neither a viewBox nor numeric width and height"
    elif suffix == ".png":
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return "is not a PNG file"
        side = struct.unpack(">II", data[16:24])
        if max(side) > ICON_MAX_SIDE:
            return f"is larger than {ICON_MAX_SIDE} pixels on a side"
    else:
        return None  # JPEG and WebP sizes are left to the directory's own check
    if side[0] != side[1]:
        return f"is not square ({side[0]:g} by {side[1]:g})"
    if side[0] < ICON_MIN_SIDE:
        return f"is smaller than {ICON_MIN_SIDE} by {ICON_MIN_SIDE}"
    return None


def _identity_problems(data: dict[str, Any]) -> list[str]:
    found = [f"plugin.json: unknown field {key!r}" for key in sorted(set(data) - ROOT_FIELDS)]
    if data.get("$schema") != SCHEMA:
        found.append(f"plugin.json: $schema is not {SCHEMA}")
    name = data.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 64:
        found.append("plugin.json: name is lowercase letters, numbers and single hyphens, up to 64")
    version = data.get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        found.append("plugin.json: version is not MAJOR.MINOR.PATCH")
    elif version != sdk_version():
        found.append(f"plugin.json: version {version} is not the SDK's {sdk_version()}")
    description = data.get("description")
    if not isinstance(description, str) or not 0 < len(description) <= 4000:
        found.append("plugin.json: description is missing or longer than 4000 characters")
    author = data.get("author")
    author_name = author.get("name") if isinstance(author, dict) else None
    if not isinstance(author_name, str) or not 0 < len(author_name) <= 120:
        found.append("plugin.json: author.name is missing or longer than 120 characters")
    if "homepage" in data and (why := _https(data["homepage"], 2048)):
        found.append(f"plugin.json: homepage {why}")
    keywords = data.get("keywords", [])
    if not isinstance(keywords, list) or len(keywords) > 25 or len(set(keywords)) != len(keywords):
        found.append("plugin.json: keywords are a list of up to 25 distinct terms")
    return found


def _listing_problems(root: Path, extension: dict[str, Any]) -> list[str]:
    found = [
        f"plugin.json: the package carries {key!r}, which a public directory does not take"
        for key in ("apps", "hooks")
        if key in extension
    ]
    interface = extension.get("interface")
    if not isinstance(interface, dict):
        return [*found, f"plugin.json: extensions.{EXTENSION}.interface is missing"]
    for field, limit in REQUIRED_TEXT.items():
        value = interface.get(field)
        if not isinstance(value, str) or not value.strip():
            found.append(f"interface.{field} is missing")
        elif len(value) > limit:
            found.append(f"interface.{field} is {len(value)} characters; the limit is {limit}")
    if "\n" in str(interface.get("shortDescription", "")):
        found.append("interface.shortDescription is one line")
    if not isinstance(interface.get("category"), str) or not interface["category"].strip():
        found.append("interface.category is missing")
    capabilities = interface.get("capabilities", [])
    if (
        not isinstance(capabilities, list)
        or len(capabilities) > 20
        or any(not isinstance(item, str) or len(item) > 120 for item in capabilities)
    ):
        found.append("interface.capabilities are up to 20 labels of up to 120 characters")
    for field in LISTING_URLS:
        if field in interface and (why := _https(interface[field], 1024)):
            found.append(f"interface.{field} {why}")
    prompts = interface.get("defaultPrompt", [])
    prompts = [prompts] if isinstance(prompts, str) else prompts
    if (
        not isinstance(prompts, list)
        or len(prompts) > 3
        or len(set(prompts)) != len(prompts)
        or any(not isinstance(p, str) or not 0 < len(p) <= 128 or "@" in p for p in prompts)
    ):
        found.append(
            "interface.defaultPrompt is up to three distinct prompts of up to 128 characters, "
            "with no @mentions"
        )
    for field in ("brandColor", "brandColorDark"):
        if field in interface and not COLOR.fullmatch(str(interface[field])):
            found.append(f"interface.{field} is not #RRGGBB")
    found += [f"interface.{field} is missing" for field in REQUIRED_ICONS if field not in interface]
    for field in ICONS:
        if field not in interface:
            continue
        value = interface[field]
        if not isinstance(value, str) or not value.startswith("./"):
            found.append(f"interface.{field} is a path that starts with ./")
            continue
        path = (root / value).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            found.append(f"interface.{field}: {value} is not a file in the package")
        elif path.suffix.lower() not in ICON_SUFFIXES:
            found.append(f"interface.{field}: {value} is not PNG, JPEG, WebP or SVG")
        elif why := _icon_problem(path):
            found.append(f"interface.{field}: {value} {why}")
    return found


def _skill_problems(root: Path) -> list[str]:
    skills = sorted(path.parent for path in (root / "skills").glob("*/SKILL.md"))
    if not skills:
        return ["skills/: no skill with a SKILL.md"]
    found = []
    for skill in skills:
        match = FRONT_MATTER.match((skill / "SKILL.md").read_text(encoding="utf-8"))
        fields = dict(
            line.split(":", 1)
            for line in (match.group(1).splitlines() if match else [])
            if re.match(r"^[a-z]", line) and ":" in line
        )
        if fields.get("name", "").strip() != skill.name:
            found.append(f"skills/{skill.name}/SKILL.md: name is not {skill.name!r}")
        if not fields.get("description", "").strip():
            found.append(f"skills/{skill.name}/SKILL.md: description is missing")
    return found


def _marketplace_problems(root: Path, name: object) -> list[str]:
    path = root / "plugins" / "marketplace.json"
    if not path.is_file():
        return [f"{path.relative_to(root.parent)}: missing"]
    catalog = json.loads(path.read_text(encoding="utf-8"))
    label = str(path.relative_to(root.parent))
    found = []
    if not isinstance(catalog.get("name"), str) or not NAME.fullmatch(catalog["name"]):
        found.append(f"{label}: name is lowercase letters, numbers and single hyphens")
    entries = [e for e in catalog.get("plugins", []) if isinstance(e, dict)]
    entry = next((e for e in entries if e.get("name") == name), None)
    if entry is None:
        return [*found, f"{label}: no entry for the plugin {name!r}"]
    source = entry.get("source")
    target = source.get("path") if isinstance(source, dict) else source
    if not isinstance(target, str) or not target.startswith("./"):
        found.append(f"{label}: the entry's source path starts with ./")
    elif (root.parent / target).resolve() != root.resolve():
        found.append(f"{label}: the entry's source path {target} is not the plugin root")
    policy = entry.get("policy") if isinstance(entry.get("policy"), dict) else {}
    found += [
        f"{label}: the entry has no policy.{key}"
        for key in ("installation", "authentication")
        if not policy.get(key)
    ]
    if not entry.get("category"):
        found.append(f"{label}: the entry has no category")
    return found


def problems(root: Path = PLUGIN_ROOT) -> list[str]:
    """Everything that would keep the package out of a public plugin directory."""
    try:
        data = manifest(root)
    except (OSError, ValueError, TypeError) as exc:
        return [f"plugin.json: {exc}"]
    found = _identity_problems(data)
    extensions = data.get("extensions")
    extension = extensions.get(EXTENSION) if isinstance(extensions, dict) else None
    if isinstance(extension, dict):
        found += _listing_problems(root, extension)
    else:
        found.append(f"plugin.json: extensions.{EXTENSION} is missing")
    found += [
        f"{name}: a public directory does not take this part of a plugin"
        for name in NOT_SUBMITTABLE
        if (root / name).exists()
    ]
    found += _skill_problems(root)
    found += _marketplace_problems(root, data.get("name"))
    return found


def build(out_dir: Path, root: Path = PLUGIN_ROOT) -> Path:
    """Write the ZIP for ``root`` into ``out_dir`` and return its path."""
    data = manifest(root)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{data['name']}-codex-plugin-{data['version']}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative in package_files(root):
            info = zipfile.ZipInfo(relative.as_posix(), date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, (root / relative).read_bytes())
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--check", action="store_true", help="validate the package and stop")
    parser.add_argument("--out", default=str(ROOT / "dist"), help="where the ZIP goes")
    args = parser.parse_args(argv)

    found = problems()
    if found:
        for line in found:
            print(line, file=sys.stderr)
        return 1
    data = manifest()
    if args.check:
        print(f"{data['name']} {data['version']}: {len(package_files())} files, no problems")
        return 0
    target = build(Path(args.out))
    print(f"{target} ({len(package_files())} files, {target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
