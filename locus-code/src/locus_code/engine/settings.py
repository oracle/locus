# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Settings: three JSON files, layered.

==========================================  ==========================
File                                        Scope
==========================================  ==========================
``~/.locus/settings.json``                  you, every project
``<project>/.locus/settings.json``          the project, shared in git
``<project>/.locus/settings.local.json``    you, this project
==========================================  ==========================

A later file wins for a single value. Permission rules add up across the
files, and a ``deny`` in any of them holds. ``LOCUS_CODE_HOME`` moves
``~/.locus``.

**Trust.** The two project files travel with a repository, so a repository
you cloned can carry them. Until you trust the folder, a project file may
only make the agent *more* careful: its ``deny`` and ``ask`` rules are in
force, and everything else in it (``allow`` rules, ``defaultMode``, hooks,
MCP servers, provider settings, environment variables, the model) is held
back and reported. ``/trust`` records the folder in ``~/.locus/trusted.json``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locus_code.engine.views import MODE_IDS

USER_FILE = "settings.json"
PROJECT_DIR = ".locus"
PROJECT_FILE = "settings.json"
LOCAL_FILE = "settings.local.json"


def home() -> Path:
    """Where Locus Code keeps its own files: ``~/.locus`` unless moved."""
    override = os.environ.get("LOCUS_CODE_HOME")
    return Path(override).expanduser() if override else Path.home() / ".locus"


@dataclass
class Settings:
    """The merged settings of one session."""

    model: str | None = None
    #: The models offered in the picker, besides the one in use.
    models: list[str] = field(default_factory=list)
    default_mode: str = "default"
    #: ``{"allow": [...], "ask": [...], "deny": [...]}`` in the rule grammar of
    #: :class:`locus.control.PermissionRules`.
    permissions: dict[str, list[str]] = field(default_factory=dict)
    #: Lifecycle hooks, in the shape :class:`locus.hooks.HookConfig` reads.
    hooks: dict[str, Any] = field(default_factory=dict)
    #: Keyword arguments for a provider's models, by provider prefix:
    #: ``{"oci": {"profile": "...", "region": "...", "compartment_id": "..."}}``.
    providers: dict[str, dict[str, Any]] = field(default_factory=dict)
    mcp_servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Environment variables for the commands the agent runs.
    env: dict[str, str] = field(default_factory=dict)
    #: The Locus documentation: ``{"online": false}`` keeps to the guide shipped
    #: with the SDK, ``{"url": ...}`` names a mirror of the site.
    docs: dict[str, Any] = field(default_factory=dict)
    #: Web search: ``{"model": ...}`` names the model that searches,
    #: ``{"enabled": false}`` turns the tool off.
    web_search: dict[str, Any] = field(default_factory=dict)
    #: The browser the agent drives: ``{"connect": "http://127.0.0.1:9222"}``
    #: attaches to a running Chrome, ``{"enabled": false}`` turns the tools off.
    browser: dict[str, Any] = field(default_factory=dict)
    #: Notes kept between sessions: ``{"enabled": false}`` turns them off.
    memory: dict[str, Any] = field(default_factory=dict)
    #: Loading MCP tools on demand: ``true`` always, ``false`` never,
    #: ``{"above": 12}`` when the servers offer more tools than that.
    tool_search: dict[str, Any] = field(default_factory=dict)
    #: A second model the agent may consult: ``{"model": "provider:name"}``.
    advisor: dict[str, Any] = field(default_factory=dict)
    #: Language servers: ``false`` turns them off, ``{"python": {"command":
    #: [...]}}`` names the server for a language.
    lsp: dict[str, Any] = field(default_factory=dict)
    #: What a model costs, in USD per million tokens, where the list price is
    #: unknown or is not what is billed: ``{"oci:openai.gpt-5.5": {"input":
    #: 1.25, "output": 10}}``, with ``cacheRead`` and ``cacheWrite`` if known.
    prices: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Turns nobody typed (loops, scheduled prompts, going on when background
    #: work ends): ``false`` turns them all off, ``{"background": false}`` only
    #: the last.
    wake: dict[str, Any] = field(default_factory=dict)
    #: ``/goal``: ``false`` turns it off; ``{"model": "provider:model"}`` names
    #: the model that checks a goal (default: the session's), ``{"checks": 10}``
    #: how many times a turn it may send the agent on.
    goal: dict[str, Any] = field(default_factory=dict)
    #: The files that were read, in order, and what was wrong with any of them.
    sources: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: Whether the project folder is trusted, and what an untrusted project
    #: file asked for that was held back.
    trusted: bool = True
    withheld: list[str] = field(default_factory=list)


def _read(path: Path, problems: list[str]) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        problems.append(f"{path}: {exc.strerror or exc}")
        return None
    except UnicodeDecodeError:
        problems.append(f"{path}: not UTF-8 text")
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        problems.append(f"{path}: not valid JSON (line {exc.lineno}: {exc.msg})")
        return None
    except (ValueError, RecursionError):
        # A number too long to read, or nesting too deep: still not settings.
        problems.append(f"{path}: not valid JSON (a value is too large or too deeply nested)")
        return None
    if not isinstance(data, dict):
        problems.append(f"{path}: expected a JSON object")
        return None
    return data


def _strings(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _rules(
    permissions: dict[str, Any], outcome: str, source: str, problems: list[str]
) -> list[str]:
    """One outcome's rules. What cannot be read as rules is said, never dropped quietly.

    A rule written alone, without the list around it, is taken as that one
    rule: ignoring a lone ``deny`` would leave the person believing in a
    protection that is not there.
    """
    value = permissions.get(outcome)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        problems.append(
            f"{source}: permissions.{outcome} is not a list of rules, so it is not used"
        )
        return []
    odd = sum(1 for rule in value if not isinstance(rule, str))
    if odd:
        problems.append(
            f"{source}: permissions.{outcome} has {odd} "
            f"{'entry that is' if odd == 1 else 'entries that are'} not a rule, left out"
        )
    return [rule for rule in value if isinstance(rule, str)]


def _merge(into: Settings, data: dict[str, Any], source: str) -> None:
    if isinstance(data.get("model"), str) and data["model"].strip():
        into.model = data["model"].strip()
    for name in _strings(data.get("models")):
        if name not in into.models:
            into.models.append(name)
    mode = data.get("defaultMode")
    if isinstance(mode, str):
        if mode in MODE_IDS:
            into.default_mode = mode
        else:
            into.problems.append(
                f"{source}: defaultMode {mode!r} is not one of {', '.join(sorted(MODE_IDS))}"
            )
    permissions = data.get("permissions")
    if isinstance(permissions, dict):
        for outcome in ("allow", "ask", "deny"):
            rules = into.permissions.setdefault(outcome, [])
            found = _rules(permissions, outcome, source, into.problems)
            rules.extend(r for r in found if r not in rules)
    elif permissions is not None:
        into.problems.append(f"{source}: permissions is not an object, so it is not used")
    hooks = data.get("hooks")
    if isinstance(hooks, dict):
        for event, entries in hooks.items():
            if isinstance(entries, list):
                into.hooks.setdefault(event, []).extend(entries)
    providers = data.get("providers")
    if isinstance(providers, dict):
        for prefix, kwargs in providers.items():
            if isinstance(kwargs, dict):
                into.providers.setdefault(prefix, {}).update(kwargs)
    servers = data.get("mcpServers")
    if isinstance(servers, dict):
        for name, spec in servers.items():
            if isinstance(spec, dict):
                into.mcp_servers[name] = spec
    env = data.get("env")
    if isinstance(env, dict):
        into.env.update({str(k): str(v) for k, v in env.items()})
    prices = data.get("prices")
    if isinstance(prices, dict):
        for name, price in prices.items():
            if isinstance(price, dict):
                into.prices[str(name)] = price
            else:
                into.problems.append(
                    f"{source}: prices.{name} is not an object with input and output, "
                    "so it is not used"
                )
    for key, held in (
        ("docs", into.docs),
        ("webSearch", into.web_search),
        ("browser", into.browser),
        ("memory", into.memory),
        ("toolSearch", into.tool_search),
        ("advisor", into.advisor),
        ("lsp", into.lsp),
        ("wake", into.wake),
        ("goal", into.goal),
    ):
        value = data.get(key)
        if isinstance(value, dict):
            held.update(value)
        elif value is False:
            held["enabled"] = False
            held["online"] = False
        elif value is True:
            held["enabled"] = True


def settings_files(cwd: Path) -> list[Path]:
    """The settings files for a project, lowest precedence first."""
    return [
        home() / USER_FILE,
        cwd / PROJECT_DIR / PROJECT_FILE,
        cwd / PROJECT_DIR / LOCAL_FILE,
    ]


# ---------------------------------------------------------------- trust --

TRUST_FILE = "trusted.json"

#: What an untrusted project file may still set: only what restricts.
_RESTRICTING = ("deny", "ask")

_WITHHELD_LABELS = {
    "model": "the model",
    "models": "the model list",
    "defaultMode": "the default mode",
    "hooks": "hooks",
    "providers": "provider settings",
    "mcpServers": "MCP servers",
    "env": "environment variables",
    "docs": "the documentation address",
    "webSearch": "web search settings",
    "browser": "browser settings",
    "memory": "memory settings",
    "toolSearch": "tool search settings",
    "advisor": "the advisor model",
    "lsp": "language server settings",
    "wake": "loop and schedule settings",
    "goal": "goal settings",
    "prices": "model prices",
}


def _trusted_folders() -> list[str]:
    try:
        data = json.loads((home() / TRUST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):  # unreadable, not UTF-8, or not JSON
        return []
    folders = data.get("folders") if isinstance(data, dict) else None
    return [f for f in folders if isinstance(f, str)] if isinstance(folders, list) else []


def is_trusted(cwd: Path) -> bool:
    """Whether ``cwd``, or a folder above it, was trusted with ``/trust``."""
    if os.environ.get("LOCUS_CODE_TRUST") == "1":
        return True
    resolved = cwd.resolve()
    for folder in _trusted_folders():
        try:
            resolved.relative_to(folder)
        except ValueError:
            continue
        return True
    return False


def trust(folder: Path) -> Path:
    """Record ``folder`` as trusted. Returns the trust file."""
    path = home() / TRUST_FILE
    folders = _trusted_folders()
    resolved = str(folder.resolve())
    if resolved not in folders:
        folders.append(resolved)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"folders": sorted(folders)}, indent=2) + "\n", encoding="utf-8")
    return path


def _restricting_only(data: dict[str, Any], source: str, withheld: list[str]) -> dict[str, Any]:
    """What an untrusted project file may contribute, noting the rest."""
    kept: dict[str, Any] = {}
    permissions = data.get("permissions")
    if isinstance(permissions, dict):
        kept["permissions"] = {k: permissions[k] for k in _RESTRICTING if k in permissions}
        allowed = _rules(permissions, "allow", source, [])
        if allowed:
            withheld.append(f"{source}: {len(allowed)} allow rule(s)")
    for key, label in _WITHHELD_LABELS.items():
        if data.get(key):
            withheld.append(f"{source}: {label}")
    return kept


def load_settings(cwd: Path, *, trusted: bool | None = None) -> Settings:
    """Read and merge the settings for a project. Never raises.

    ``trusted`` overrides the trust store, for a caller that was told on its
    command line to trust the folder for this run.
    """
    merged = Settings()
    merged.trusted = is_trusted(cwd) if trusted is None else trusted
    user_file = home() / USER_FILE
    for path in settings_files(cwd):
        data = _read(path, merged.problems)
        if data is None:
            continue
        merged.sources.append(str(path))
        if path != user_file and not merged.trusted:
            shown = str(path.relative_to(cwd)) if path.is_relative_to(cwd) else str(path)
            data = _restricting_only(data, shown, merged.withheld)
        _merge(merged, data, str(path))
    return merged


def add_local_rule(cwd: Path, outcome: str, rule: str) -> Path:
    """Append a permission rule to the project's local settings file."""
    path = cwd / PROJECT_DIR / LOCAL_FILE
    problems: list[str] = []
    data = _read(path, problems) or {}
    if problems:
        raise ValueError(problems[0])
    rules = data.setdefault("permissions", {}).setdefault(outcome, [])
    if rule not in rules:
        rules.append(rule)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path
