# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Settings: three JSON files, layered, under an administrator's file.

==========================================  ==========================
File                                        Scope
==========================================  ==========================
``~/.locus/settings.json``                  you, every project
``<project>/.locus/settings.json``          the project, shared in git
``<project>/.locus/settings.local.json``    you, this project
:func:`managed_file`                        everybody on this machine
==========================================  ==========================

A later file wins for a single value. Permission rules add up across the
files, and a ``deny`` in any of them holds. ``LOCUS_CODE_HOME`` moves
``~/.locus``.

**The administrator's file.** It is read last and it is not layered: a setting
it names is taken from it alone, whatever the other files say (see
:func:`_managed`). It can also say what no other file can: that only its own
``allow`` rules count, which modes are off, and which models may be used. It
is used whole or not at all: when any part of it cannot be read, no session
starts, because running without the limits it sets is the one outcome its
author did not want.

**Trust.** The two project files travel with a repository, so a repository
you cloned can carry them. Until you trust the folder, a project file may
only make the agent *more* careful: its ``deny`` and ``ask`` rules are in
force, and everything else in it (``allow`` rules, ``defaultMode``, hooks,
MCP servers, provider settings, environment variables, the model) is held
back and reported. ``/trust`` records the folder in ``~/.locus/trusted.json``.
"""

from __future__ import annotations

import copy
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from locus_code.engine.views import BYPASS, MODE_IDS
from locus_code.engine.winpaths import program_files

USER_FILE = "settings.json"
PROJECT_DIR = ".locus"
PROJECT_FILE = "settings.json"
LOCAL_FILE = "settings.local.json"
MANAGED_FILE = "managed-settings.json"


def managed_file() -> Path:
    """The administrator's settings file on this machine.

    It is where only an administrator writes. Nothing in the environment moves
    it: a file the person could point somewhere else would bind nobody.
    """
    if sys.platform == "darwin":
        return Path("/Library/Application Support/LocusCode") / MANAGED_FILE
    if sys.platform == "win32":
        # Not ProgramData: anybody may make a folder there, and would bind the others.
        return Path(program_files()) / "LocusCode" / MANAGED_FILE
    return Path("/etc/locus-code") / MANAGED_FILE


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
    #: The shell commands run in: "bash" or "powershell". Unset, the system's usual one.
    shell: str | None = None
    #: The bypass-permissions mode. Offered when the person's own settings
    #: file says ``"permissions": {"allowBypass": true}`` (or the launch asked
    #: for it); never when any settings file says ``"disableBypass": true``.
    allow_bypass: bool = False
    disable_bypass: bool = False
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
    #: unknown or is not what is billed: ``{"oci:openai.gpt-oss-120b": {"input":
    #: 0.15, "output": 0.6}}``, with ``cacheRead`` and ``cacheWrite`` if known.
    prices: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Turns nobody typed (loops, scheduled prompts, going on when background
    #: work ends): ``false`` turns them all off, ``{"background": false}`` only
    #: the last.
    wake: dict[str, Any] = field(default_factory=dict)
    #: ``/goal``: ``false`` turns it off; ``{"model": "provider:model"}`` names
    #: the model that checks a goal (default: the session's), ``{"checks": 10}``
    #: how many times a turn it may send the agent on.
    goal: dict[str, Any] = field(default_factory=dict)
    #: Pictures, speech and video made by a media model: ``false`` turns the
    #: tools off; ``{"image": "openai:gpt-image-1.5"}`` names who makes a kind.
    media: dict[str, Any] = field(default_factory=dict)
    #: ``run_code``, programs the model writes that call its tools: ``false``
    #: turns it off; ``{"timeout": 600}`` is how long one may run, in seconds;
    #: ``{"unconfined": true}`` offers it on a machine with no sandbox, where
    #: every run is put to the person first.
    programs: dict[str, Any] = field(default_factory=dict)
    #: The sandbox the agent's shell commands run in: ``true`` turns it on;
    #: ``{"network": {"allow": ["pypi.org"]}, "allowWrite": ["~/.cache/uv"],
    #: "excluded": ["docker"], "allowUnsandboxed": false, "autoAllow": false}``
    #: say what a command reaches. Read by :mod:`locus_code.engine.sandbox`.
    sandbox: dict[str, Any] = field(default_factory=dict)
    #: A model's reasoning: ``{"show": false}`` does not ask for it,
    #: ``{"effort": "low" | "medium" | "high" | "xhigh" | "max" | "default"}``
    #: is how hard the model thinks, ``{"carry": false}`` does not send a
    #: step's reasoning back with the next step of the same task.
    reasoning: dict[str, Any] = field(default_factory=dict)
    #: The second look at what automatic mode runs without asking: ``false``
    #: turns it off; ``{"model": "provider:model"}`` names the model that
    #: looks (default: a small one of the provider the session is signed in
    #: to), ``{"holdAt": 0.5}`` how unsure it may be before the call is put to
    #: the person, ``{"rules": ["never push to main"]}`` what the person wants
    #: held or let through, in their own words, ``{"timeout": 3}`` how long
    #: one look may take, in seconds. Read by :mod:`locus_code.engine.autocheck`.
    auto_mode: dict[str, Any] = field(default_factory=dict)
    #: The check of a turn's answer against what its tools returned: ``false``
    #: turns it off; ``{"mode": "revise"}`` sends the agent back once where
    #: the default says so under the answer, ``{"model": "provider:model"}``
    #: names the model that checks, ``{"timeout": 12}`` how long one check may
    #: take, in seconds. Read by :mod:`locus_code.engine.answercheck`.
    answer_check: dict[str, Any] = field(default_factory=dict)
    #: The guess at the person's next message shown in the empty prompt after
    #: a turn: ``false`` turns it off, ``{"model": "provider:model"}`` names
    #: the model that guesses, ``{"timeout": 8}`` how long one guess may take,
    #: in seconds, ``{"maxTokens": 100000}`` the most one session spends on
    #: guesses. Read by :mod:`locus_code.engine.suggest`.
    prompt_suggestions: dict[str, Any] = field(default_factory=dict)
    #: The most a session may spend: ``{"maxCostUsd": 5}`` in US dollars,
    #: ``{"maxTokens": 2000000}`` in tokens sent and received, or both. Read
    #: by :mod:`locus_code.engine.budget`.
    budget: dict[str, Any] = field(default_factory=dict)
    #: Signing of the audit log: ``{"signingKey": "~/.locus/keys/audit.pem"}``
    #: names an Ed25519 private key file every record is signed with;
    #: ``{"keyId": "..."}`` is the name verifiers know the key by. Read by
    #: :mod:`locus_code.engine.session.signing`.
    audit: dict[str, Any] = field(default_factory=dict)
    #: Traces of a session at a collector the person names:
    #: ``{"otlpEndpoint": "http://localhost:4318"}``, or ``{"ociApm": true}``;
    #: ``{"content": true}`` also records prompts, answers and tool results,
    #: ``{"serviceName": "..."}`` names the service. Read by
    #: :mod:`locus_code.engine.telemetry`.
    telemetry: dict[str, Any] = field(default_factory=dict)
    #: Large old tool outputs sent as placeholders the agent reads back:
    #: ``true`` turns it on; ``{"thresholdBytes": 10240}`` is the size from
    #: which an output is archived, ``{"fullSends": 2}`` how many model calls
    #: carry it whole first. Read by :mod:`locus_code.engine.session.observing`.
    observation_pack: dict[str, Any] = field(default_factory=dict)
    #: The models asked, in order, when the session's own does not answer:
    #: ``{"models": ["provider:model"]}``; ``{"after": 60}`` is how many
    #: seconds a model may take to start answering. ``false`` turns it off.
    #: Read by :mod:`locus_code.engine.fallback`.
    fallback: dict[str, Any] = field(default_factory=dict)
    #: The files that were read, in order, and what was wrong with any of them.
    sources: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: Whether the project folder is trusted, and what an untrusted project
    #: file asked for that was held back.
    trusted: bool = True
    withheld: list[str] = field(default_factory=list)
    #: The administrator's file, when this machine has one.
    managed: str | None = None
    #: The settings that file fixes: they are read from it alone.
    locked: list[str] = field(default_factory=list)
    #: Only the administrator's ``allow`` rules count, and an answer allows a
    #: call once, never from then on.
    managed_rules_only: bool = False
    #: The modes the administrator turned off.
    disabled_modes: list[str] = field(default_factory=list)
    #: The models the administrator allows, as patterns (``oci:*``); ``None``
    #: when any may be used.
    allowed_models: list[str] | None = None
    #: Why the administrator's file could not be used. No session starts then.
    managed_error: str | None = None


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
    if not text.strip():
        # An empty file sets nothing. On Linux the sandbox holds a settings
        # file that does not exist in place with one, while a command runs.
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
    """Add what one settings file says to ``into``; what it gets wrong goes to the problems."""
    _merge_choices(into, data, source)
    _merge_tables(into, data, source)
    _merge_features(into, data, source)


def _merge_choices(into: Settings, data: dict[str, Any], source: str) -> None:
    """The model, the models offered, the mode a session starts in, and the permission rules."""
    if isinstance(data.get("model"), str) and data["model"].strip():
        into.model = data["model"].strip()
    for name in _strings(data.get("models")):
        if name not in into.models:
            into.models.append(name)
    if isinstance(data.get("shell"), str) and data["shell"].strip():
        into.shell = data["shell"].strip()
    mode = data.get("defaultMode")
    if isinstance(mode, str):
        if mode in MODE_IDS:
            into.default_mode = mode
        elif mode != BYPASS:  # read by _bypass, from the person's own file only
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


def _merge_tables(into: Settings, data: dict[str, Any], source: str) -> None:
    """Hooks, provider settings, MCP servers, the environment and prices: tables added to."""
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


def _merge_features(into: Settings, data: dict[str, Any], source: str) -> None:
    """A feature's options, or ``true`` or ``false`` to turn it on or off; and the sandbox."""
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
        ("programs", into.programs),
        ("reasoning", into.reasoning),
        ("media", into.media),
        ("autoMode", into.auto_mode),
        ("answerCheck", into.answer_check),
        ("promptSuggestions", into.prompt_suggestions),
        ("fallback", into.fallback),
        ("observationPack", into.observation_pack),
        ("telemetry", into.telemetry),
        ("audit", into.audit),
    ):
        value = data.get(key)
        if isinstance(value, dict):
            held.update(value)
        elif value is False:
            held["enabled"] = False
            held["online"] = False
        elif value is True:
            held["enabled"] = True
    boxed = data.get("sandbox")
    if isinstance(boxed, bool):
        into.sandbox["enabled"] = boxed
    elif isinstance(boxed, dict):
        into.sandbox.update(boxed)
    elif boxed is not None:
        into.problems.append(f"{source}: sandbox is true, false or a set of options")
    limit = data.get("budget")
    if isinstance(limit, dict):
        into.budget.update(limit)
    elif limit is not None:
        into.problems.append(f"{source}: budget is a set of limits (maxCostUsd, maxTokens)")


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
    "shell": "the shell commands run in",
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
    "programs": "settings for programs that call tools",
    "reasoning": "reasoning settings",
    "autoMode": "settings for the check on automatic mode",
    "answerCheck": "settings for the check of an answer against the tool results",
    "promptSuggestions": "settings for the guess at your next message",
    "media": "settings for making pictures, speech and video",
    "budget": "the spending limit",
    "fallback": "the models asked when yours does not answer",
    "observationPack": "settings for archiving large tool outputs",
    "telemetry": "where traces of your sessions are sent",
    "audit": "the key the audit log is signed with",
    "sandbox": "sandbox settings",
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


#: Values of a setting that set nothing, so an untrusted file holding one holds nothing back.
_SETS_NOTHING: tuple[Any, ...] = (None, "", {}, [])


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
        # ``false`` turns a feature off, and is held back and named like any other value:
        # left unnamed, nothing would say so and /trust would have nothing to release.
        # An empty value sets nothing.
        if key in data and data[key] not in _SETS_NOTHING:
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
        whole = data
        if path != user_file and not merged.trusted:
            shown = path.relative_to(cwd).as_posix() if path.is_relative_to(cwd) else str(path)
            data = _restricting_only(data, shown, merged.withheld)
        _merge(merged, data, str(path))
        _bypass(merged, whole, path == user_file, str(path))
        _not_theirs(whole, str(path), merged.problems)
    _managed(merged)
    return merged


def after_move(held: Settings, cwd: Path) -> Settings:
    """The settings of a session that moved to ``cwd``: the ones it had, and what the
    project files there restrict. Never raises.

    ``held`` is what the session was started with and is not changed. From
    the settings files of the new folder only the deny and ask rules are
    taken, as from a folder nobody trusted. The session may have written
    those files itself a moment ago, so nothing in them that allows, runs or
    connects takes force in a session that is already running: no allow
    rule, mode, hook, environment variable or server. A session started in
    the folder reads them like any other project's.
    """
    moved = copy.deepcopy(held)
    user_file = home() / USER_FILE
    problems: list[str] = []
    for path in settings_files(cwd):
        if path == user_file:
            continue
        data = _read(path, problems)
        if data is None:
            continue
        _merge(moved, _restricting_only(data, str(path), []), str(path))
    moved.problems.extend(problem for problem in problems if problem not in moved.problems)
    return moved


#: What the administrator's file fixes when it names it, and where it is kept.
#: The rest of the file adds to what the other files say: rules, hooks,
#: environment variables, MCP servers, provider settings, prices, model names.
_FIXED = {
    "model": "model",
    "defaultMode": "default_mode",
    "shell": "shell",
    "docs": "docs",
    "webSearch": "web_search",
    "browser": "browser",
    "memory": "memory",
    "toolSearch": "tool_search",
    "advisor": "advisor",
    "lsp": "lsp",
    "wake": "wake",
    "goal": "goal",
    "programs": "programs",
    "reasoning": "reasoning",
    "autoMode": "auto_mode",
    "answerCheck": "answer_check",
    "promptSuggestions": "prompt_suggestions",
    "media": "media",
    "budget": "budget",
    "fallback": "fallback",
    "observationPack": "observation_pack",
    "telemetry": "telemetry",
    "audit": "audit",
    "sandbox": "sandbox",
}
#: What only the administrator's file can say: in any other file it is not used.
_ADMINISTRATOR_ONLY = ("allowedModels",)
_ADMINISTRATOR_ONLY_PERMISSIONS = ("managedRulesOnly", "disableModes")


def _not_theirs(data: dict[str, Any], source: str, problems: list[str]) -> None:
    """Say that a file other than the administrator's names what only that one can."""
    permissions = data.get("permissions")
    found = [key for key in _ADMINISTRATOR_ONLY if key in data]
    if isinstance(permissions, dict):
        found += [
            f"permissions.{key}" for key in _ADMINISTRATOR_ONLY_PERMISSIONS if key in permissions
        ]
    for key in found:
        problems.append(
            f"{source}: {key} is read from the administrator's settings "
            f"({managed_file()}) only, so it is not used here"
        )


def _managed(into: Settings) -> None:
    """Put the administrator's file on top of what the other files said.

    A setting it names (:data:`_FIXED`) replaces the merged one whole: with
    ``"sandbox"`` in it, no other file adds a folder the sandbox may write or
    a command that runs outside. Its rules, hooks and the like are added, as
    the last file, so its value wins where two files name the same thing.
    """
    path = managed_file()
    source = str(path)
    problems: list[str] = []
    data = _read(path, problems)
    if data is None and not problems:
        return  # no such file, or an empty one: nothing is managed here
    into.managed = source
    if data is not None:
        alone = Settings()
        _merge(alone, {key: data[key] for key in _FIXED if key in data}, source)
        added = Settings()
        _merge(added, {key: value for key, value in data.items() if key not in _FIXED}, source)
        problems += alone.problems + added.problems
        problems += _administrator_only(into, data, source)
    if problems or data is None:
        into.managed_error = "; ".join(problems)
        into.problems.append(
            f"The administrator's settings cannot be used ({into.managed_error}). "
            "Nothing runs without them: ask whoever manages this machine to correct the file."
        )
        return
    into.sources.append(source)
    for key, name in _FIXED.items():
        if key in data:
            setattr(into, name, getattr(alone, name))
            into.locked.append(key)
    _merge(into, {key: value for key, value in data.items() if key not in _FIXED}, source)
    _bypass(into, data, False, source)
    if into.managed_rules_only:
        into.permissions["allow"] = list(added.permissions.get("allow", []))
    if into.default_mode in into.disabled_modes:
        into.default_mode = "default"


def managed_summary(settings: Settings) -> str | None:
    """One line on the administrator's file and what it sets; ``None`` without one."""
    if settings.managed is None:
        return None
    if settings.managed_error is not None:
        return f"{settings.managed} cannot be used: {settings.managed_error}"
    sets = [_WITHHELD_LABELS.get(key, key) for key in settings.locked]
    if settings.managed_rules_only:
        sets.append("the only allow rules")
    if settings.disabled_modes:
        sets.append("modes turned off: " + ", ".join(settings.disabled_modes))
    if settings.allowed_models is not None:
        sets.append(
            "the models that may be used: " + (", ".join(settings.allowed_models) or "none")
        )
    return settings.managed + (" sets " + "; ".join(sets) if sets else "")


def unmanaged(settings: Settings) -> str | None:
    """Why nothing may run under ``settings``; ``None`` when all is well.

    The administrator's file is there and cannot be read. Running without the
    limits it sets is what its author wanted to rule out.
    """
    if settings.managed_error is None:
        return None
    return (
        f"The administrator's settings for this machine cannot be used "
        f"({settings.managed_error}). Locus Code does not run without them: ask whoever "
        "manages this machine to correct the file."
    )


def _administrator_only(into: Settings, data: dict[str, Any], source: str) -> list[str]:
    """Read what only the administrator's file can say. Returns what was wrong with it."""
    problems: list[str] = []
    permissions = data.get("permissions")
    permissions = permissions if isinstance(permissions, dict) else {}
    only = permissions.get("managedRulesOnly")
    if only is True:
        into.managed_rules_only = True
    elif only not in (None, False):
        problems.append(f"{source}: permissions.managedRulesOnly is true or false")
    modes = permissions.get("disableModes")
    if modes is not None:
        if not isinstance(modes, list) or not all(isinstance(mode, str) for mode in modes):
            problems.append(f"{source}: permissions.disableModes is a list of mode names")
            modes = []
        for mode in modes:
            if mode == BYPASS:
                into.disable_bypass = True
            elif mode == "default":
                problems.append(
                    f"{source}: permissions.disableModes cannot turn off the default mode, "
                    "the one that asks"
                )
            elif mode in MODE_IDS:
                if mode not in into.disabled_modes:
                    into.disabled_modes.append(mode)
            else:
                problems.append(
                    f"{source}: permissions.disableModes names {mode!r}, which is not one of "
                    f"{', '.join(sorted({*MODE_IDS, BYPASS} - {'default'}))}"
                )
    allowed = data.get("allowedModels")
    if allowed is not None:
        if isinstance(allowed, list) and all(isinstance(a, str) and a.strip() for a in allowed):
            into.allowed_models = [a.strip() for a in allowed]
        else:
            problems.append(f'{source}: allowedModels is a list of model patterns, like ["oci:*"]')
    return problems


def _bypass(into: Settings, data: dict[str, Any], own: bool, source: str) -> None:
    """Read what one settings file says about the bypass-permissions mode.

    Any file may turn the mode off, trusted or not: that only restricts. Only
    the person's own file turns it on. A project's file is written by whoever
    wrote the project, and must not be able to take the questions away.
    """
    permissions = data.get("permissions")
    permissions = permissions if isinstance(permissions, dict) else {}
    if permissions.get("disableBypass") is True:
        into.disable_bypass = True
    wants = permissions.get("allowBypass") is True
    starts = data.get("defaultMode") == BYPASS
    if not (wants or starts):
        return
    if not own:
        into.problems.append(
            f"{source}: the bypass-permissions mode can only be turned on in "
            f"{home() / USER_FILE}, so this is not used"
        )
        return
    into.allow_bypass = True
    if starts:
        into.default_mode = BYPASS


BYPASS_FILE = "bypass-accepted.json"


def bypass_accepted() -> bool:
    """Whether the person has accepted, once, what the bypass-permissions mode does."""
    return (home() / BYPASS_FILE).is_file()


def accept_bypass() -> Path:
    """Record that the person accepted the bypass-permissions mode. Returns the file."""
    path = home() / BYPASS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"accepted": date.today().isoformat()}) + "\n", encoding="utf-8")
    return path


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
