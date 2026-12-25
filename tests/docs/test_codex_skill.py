# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The Codex skill describes the SDK that is installed; this keeps the two in step.

``.agents/skills/locus/`` is what Codex reads to build with Locus. Its
front matter has to be what Codex expects, every reference the skill names
has to exist and be named, and every Python snippet in it has to pass the
same check the documentation pages get, so a renamed parameter or a removed
class fails here before it misleads an agent.
"""

from __future__ import annotations

import argparse
import ast
import inspect
import re
import tomllib
from pathlib import Path

from scripts.check_snippets import check


ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".agents" / "skills" / "locus"
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def test_front_matter_names_the_skill() -> None:
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    match = FRONT_MATTER.match(text)
    assert match is not None, "SKILL.md starts with YAML front matter"
    fields = dict(
        line.split(":", 1) for line in match.group(1).splitlines() if re.match(r"^[a-z]", line)
    )
    assert fields["name"].strip() == "locus"
    description = fields["description"].strip()
    assert "Locus" in description and "locus-sdk" in description
    assert len(description) <= 1024, "Codex shortens long descriptions in its skills list"
    assert text[match.end() :].lstrip().startswith("# Locus\n")


def test_every_reference_is_named_and_present() -> None:
    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    on_disk = sorted(p.name for p in (SKILL / "references").glob("*.md"))
    named = sorted(set(re.findall(r"`references/([a-z-]+\.md)`", skill)))
    assert on_disk, "the skill ships reference files"
    assert named == on_disk, f"SKILL.md names {named}, the directory holds {on_disk}"
    for name in on_disk:
        text = (SKILL / "references" / name).read_text(encoding="utf-8")
        assert text.startswith("# "), f"{name} starts with a title"


def test_every_snippet_in_the_skill_checks_against_the_sdk() -> None:
    checked, problems = check(SKILL)
    assert checked > 0, "the skill has Python snippets to check"
    assert problems == [], "\n".join(str(problem) for problem in problems)


def test_the_skill_carries_no_credential_shaped_text() -> None:
    for path in SKILL.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        for pattern in (
            r"sk-[A-Za-z0-9_-]{20,}",
            r"ocid1\.(tenancy|compartment)\.oc1\.\.[a-z0-9]{20,}",
        ):
            assert re.search(pattern, text) is None, (
                f"{path.name} holds a value that looks like a credential"
            )


PACKAGES = ROOT / "src" / "locus"
#: Public names that are protocol wire types or process constants, not something
#: a builder calls: the A2A v1 schema mirror; the A2A JSON-RPC envelopes and the
#: method parameter shapes ``A2AServer`` validates and ``A2AClient`` builds (a
#: builder passes a ``Message`` and reads a ``Task``); the push-notification
#: configuration shapes a task registers, which the skill teaches through
#: ``PushNotificationSettings``; and the box runner's environment.
WIRE_TYPES = re.compile(
    r"^(A2AV1|JsonRpc|MessageSend|Task(Id|Query)Params|(Task)?PushNotification|[A-Z][A-Z0-9_]+$)"
)
#: The share of every package's ``__all__`` the skill has to name.
COVERAGE_FLOOR = 0.97
#: The same share for the packages below the top level (``locus.rag.stores``,
#: ``locus.memory.backends``, ``locus.playbooks.v2`` and the rest), which carry
#: the backends, stores and engines a builder picks by name.
SUBPACKAGE_FLOOR = 0.95
#: Extras for people changing Locus, not for people building with it.
CONTRIBUTOR_EXTRAS = frozenset({"dev", "docs"})


def _skill_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(SKILL.rglob("*.md")))


def _exports(init: Path) -> list[str]:
    tree = ast.parse(init.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets
        ):
            value = node.value
            if isinstance(value, ast.List | ast.Tuple):
                return [
                    e.value
                    for e in value.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)
                ]
    return []


def test_the_skill_names_the_public_surface() -> None:
    """Every package is taught, and most of what the packages export is named somewhere in the skill."""
    text = "\n".join(p.read_text(encoding="utf-8") for p in SKILL.rglob("*.md"))
    tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]+", text))
    named = total = 0
    unnamed_packages: list[str] = []
    for package in sorted(
        p for p in PACKAGES.iterdir() if p.is_dir() and (p / "__init__.py").is_file()
    ):
        if package.name.startswith("_"):
            continue
        if package.name not in tokens:
            unnamed_packages.append(package.name)
        exports = [n for n in _exports(package / "__init__.py") if not WIRE_TYPES.match(n)]
        total += len(exports)
        named += sum(n in tokens for n in exports)
    assert unnamed_packages == [], f"packages the skill never names: {unnamed_packages}"
    assert total > 0
    share = named / total
    assert share >= COVERAGE_FLOOR, (
        f"the skill names {named} of {total} exported names ({share:.0%})"
    )


def test_the_skill_names_the_sub_packages_too() -> None:
    """Backends, stores and engines live below the top level; the skill names most of those as well."""
    tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]+", _skill_text()))
    named = total = 0
    thin: list[str] = []
    for init in sorted(PACKAGES.rglob("__init__.py")):
        parts = init.parent.relative_to(PACKAGES).parts
        if len(parts) < 2 or any(part.startswith("_") for part in parts):
            continue
        exports = [n for n in _exports(init) if not WIRE_TYPES.match(n)]
        if not exports:
            continue
        hits = sum(n in tokens for n in exports)
        total += len(exports)
        named += hits
        if hits == 0:
            thin.append("locus." + ".".join(parts))
    assert thin == [], f"sub-packages the skill names nothing from: {thin}"
    assert total > 0
    share = named / total
    assert share >= SUBPACKAGE_FLOOR, (
        f"the skill names {named} of {total} names exported below the top level ({share:.0%})"
    )


def _commands() -> list[tuple[str, ...]]:
    """Every ``locus`` command path the parser accepts, such as ``("eval", "gate")``."""
    from locus.cli import build_parser  # noqa: PLC0415

    def walk(parser: argparse.ArgumentParser, path: tuple[str, ...]) -> list[tuple[str, ...]]:
        found: list[tuple[str, ...]] = []
        for action in parser._actions:  # noqa: SLF001 - argparse has no public view of subparsers
            if isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
                for name, sub in action.choices.items():
                    found.append((*path, name))
                    found.extend(walk(sub, (*path, name)))
        return found

    return walk(build_parser(), ())


def test_the_skill_names_every_command() -> None:
    """A command added to ``locus`` is one Codex has to be told about.

    A top-level command appears as ``locus <command>``. An action of a command
    appears on a line that names the command, since options may sit between the
    two (``locus approvals --store SPEC list``).
    """
    text = _skill_text()
    commands = _commands()
    assert len(commands) >= 20, "the parser's commands were found"
    missing = []
    for path in commands:
        pattern = rf"locus {re.escape(path[0])}\b"
        for action in path[1:]:
            pattern += rf"[^\n]*?\b{re.escape(action)}\b"
        if re.search(pattern, text) is None:
            missing.append("locus " + " ".join(path))
    assert missing == [], f"commands the skill never names: {missing}"


def test_the_skill_names_every_install_extra() -> None:
    """Each extra a builder can install is written as ``locus-sdk[extra]`` somewhere in the skill."""
    text = _skill_text()
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = sorted(set(data["project"]["optional-dependencies"]) - CONTRIBUTOR_EXTRAS)
    assert len(extras) >= 40, "the project's extras were found"
    written = {
        extra.strip()
        for group in re.findall(r"locus-sdk\[([a-z0-9,\- ]+)\]", text)
        for extra in group.split(",")
    }
    missing = [extra for extra in extras if extra not in written]
    assert missing == [], f"extras the skill never names: {missing}"
    unknown = sorted(written - set(extras) - CONTRIBUTOR_EXTRAS)
    assert unknown == [], f"the skill names extras the project does not define: {unknown}"


def test_the_skill_names_every_provider_prefix() -> None:
    """Every prefix ``get_model()`` resolves is written with its colon, as it appears in a model string."""
    from locus.models.registry import list_providers  # noqa: PLC0415

    text = _skill_text()
    prefixes = sorted(set(list_providers()))
    assert len(prefixes) >= 15, "the registry's prefixes were found"
    missing = [prefix for prefix in prefixes if f"`{prefix}:" not in text]
    assert missing == [], f"provider prefixes the skill never names: {missing}"


def test_the_skill_names_every_agent_option() -> None:
    """Every keyword ``Agent()`` accepts is named, so no option is one Codex cannot find."""
    from locus import Agent  # noqa: PLC0415
    from locus.agent.config import AgentConfig  # noqa: PLC0415

    tokens = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]+", _skill_text()))
    options = set(AgentConfig.model_fields)
    options |= {
        name
        for name, parameter in inspect.signature(Agent.__init__).parameters.items()
        if name != "self" and parameter.kind is not inspect.Parameter.VAR_KEYWORD
    }
    assert len(options) >= 60, "the agent's options were found"
    missing = sorted(option for option in options if option not in tokens)
    assert missing == [], f"Agent options the skill never names: {missing}"
