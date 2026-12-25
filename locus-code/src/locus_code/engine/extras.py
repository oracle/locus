# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a project or a person adds to a session: skills, hooks, MCP servers.

Each comes from the SDK. This module is where Locus Code finds them on disk
and in the settings, and where it puts the permission gate in front of the
tools they bring.

=========  ==================================================================
Skills     ``SKILL.md`` folders in ``~/.locus/skills``, ``.locus/skills`` and
           ``.agents/skills``. The agent sees a catalog and loads one on need.
Hooks      Commands run at lifecycle points, from ``hooks`` in the settings.
MCP        Servers from ``mcpServers`` in the settings. Their tools are named
           ``mcp__<server>__<tool>`` and ask before they run.
=========  ==================================================================
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code.engine import mcpservers
from locus_code.engine.settings import Settings, home, is_trusted

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.permissions import PermissionGate

log = logging.getLogger("locus_code.extras")

#: The gate's kind for a tool it knows nothing about: it asks.
KIND_MCP = "mcp.call"


def skill_dirs(cwd: Path) -> list[Path]:
    """Where skills live, most general first."""
    return [home() / "skills", cwd / ".agents" / "skills", cwd / ".locus" / "skills"]


def builtin_skills(problems: list[str]) -> list[Any]:
    """The skills that come with the SDK: today its own guide, ``locus``.

    The guide is the one the installed ``locus-sdk`` ships, so what the agent
    reads about the SDK always matches the version it runs on.
    """
    from locus.skills import Skill

    try:
        from locus.codex import skill_source

        return [Skill.from_file(skill_source())]
    except Exception as exc:
        problems.append(f"the built-in locus skill did not load: {exc}")
        return []


#: How a skill folder that did not load is reported among a session's problems.
SKILL_PROBLEM = "the skill in "


def skill_files(directory: Path) -> list[Path]:
    """The ``SKILL.md`` of every skill folder in ``directory``, by folder name."""
    try:
        return sorted(directory.glob("*/SKILL.md"))
    except OSError:
        return []


#: How the skills left out of a folder that is not trusted are named to the person.
WITHHELD_SKILLS = "skills: {count} of the project's named like a built-in one or one of yours"


def load_skills(
    cwd: Path,
    problems: list[str],
    *,
    trusted: bool | None = None,
    withheld: list[str] | None = None,
) -> list[Any]:
    """Every skill for a project. A closer directory wins on a repeated name.

    The built-in skills come first, so a person's or a project's own skill of
    the same name replaces them. A folder whose ``SKILL.md`` does not load is
    left out and said so: nobody should wonder why a skill is never used.

    In a folder that is not trusted yet a project's skill takes no name that
    is in use: the built-in skill, or the person's own, stays the one the
    agent loads under that name. A project's skill under a new name loads
    either way.

    Args:
        cwd: The session's folder.
        problems: Where a skill that did not load is said.
        trusted: Whether the folder is trusted. Left out, the person's own
            record of trusted folders says.
        withheld: Where to say what was left out, for the person to be told.
    """
    from locus.skills import Skill

    if trusted is None:
        trusted = is_trusted(cwd)
    found: dict[str, Any] = {skill.name: skill for skill in builtin_skills(problems)}
    user = skill_dirs(cwd)[0]
    in_use: set[str] | None = None
    left_out = 0
    for directory in skill_dirs(cwd):
        if directory != user and in_use is None:
            # The names taken before the first of the project's folders is read.
            in_use = set(found)
        for path in skill_files(directory):
            try:
                skill = Skill.from_file(path)
            except Exception as exc:
                problems.append(f"{SKILL_PROBLEM}{shown(path.parent, cwd)} did not load: {exc}")
                continue
            if in_use is not None and not trusted and skill.name in in_use:
                left_out += 1
                continue
            found[skill.name] = skill
    note = WITHHELD_SKILLS.format(count=left_out)
    if left_out and withheld is not None and note not in withheld:
        withheld.append(note)
    return list(found.values())


def is_skill_problem(problem: str) -> bool:
    """Whether ``problem`` is about a skill folder that did not load."""
    return problem.startswith(SKILL_PROBLEM)


def unloaded_skills(cwd: Path) -> list[tuple[Path, str]]:
    """The skill files on disk that do not load now, each with the reason."""
    found: list[tuple[Path, str]] = []
    for directory in skill_dirs(cwd):
        for path in skill_files(directory):
            name, problem = read_skill(path)
            if name is None:
                found.append((path, problem or "it could not be read"))
    return found


def skill_origin(skill: Any, cwd: Path) -> str:
    """Where a skill comes from, as a person is told: built-in, user or project."""
    path = getattr(skill, "path", None)
    if path is None:
        return "built-in"
    user, agents, own = skill_dirs(cwd)
    folder = Path(path).parent
    if folder == own:
        return "project, .locus/skills"
    if folder == agents:
        return "project, .agents/skills"
    if folder == user:
        return f"user, {_short(user)}"
    return "built-in"


def shown(path: Path, cwd: Path) -> str:
    """``path`` as a person is told: from the project folder when it is in it."""
    try:
        return path.relative_to(cwd).as_posix()
    except ValueError:
        return _short(path)


def _short(path: Path) -> str:
    """``path`` with ``~`` for the home folder."""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def skills_mark(cwd: Path) -> tuple[tuple[str, int], ...]:
    """The skill files as they are now: when it changes, the skills are read again."""
    found: list[tuple[str, int]] = []
    for directory in skill_dirs(cwd):
        try:
            for path in skill_files(directory):
                found.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(found)


def read_skill(path: Path) -> tuple[str | None, str | None]:
    """The name of the skill in ``path``, or why it does not load."""
    from locus.skills import Skill

    try:
        return str(Skill.from_file(path).name), None
    except Exception as exc:
        return None, str(exc)


def skills_plugin(skills: list[Any], *, uses_locus: bool) -> Any:
    """The SDK's skills plugin for a session: a catalog, and the guide when it applies.

    The model sees the catalog and loads a skill itself. The ``locus`` guide is
    not left to that choice: it is in force for a turn that names Locus, and
    for every turn in a project built on the SDK.
    """
    from locus.skills import SkillsPlugin

    from locus_code.engine.knowledge import about_locus

    has_guide = any(str(skill.name) == "locus" for skill in skills)

    def route(text: str, run: Any) -> list[str]:
        return ["locus"] if has_guide and (uses_locus or about_locus(text)) else []

    # After the prompt: what was already sent stays the same from turn to
    # turn, so a provider's cache keeps serving it when the guide comes and goes.
    # After the system prompt, not after the person's message: what the model
    # reads last is the request and the engine's notes on it (plan mode, an
    # interruption), and a list of skills placed after those draws it away.
    return SkillsPlugin(skills, catalog=True, router=route, placement="after_system")


#: Hook events the settings may name that nothing fires yet. Saying so beats a
#: hook that is accepted and silently never runs. ``PreCompact`` runs before
#: ``/compact``; the compaction the agent does by itself mid-turn has no hook.
NOT_RUN = ("SubagentStop", "Notification")


def build_hooks(
    settings: Settings,
    *,
    cwd: Path,
    session_id: str,
    gate: PermissionGate,
    problems: list[str],
    mode: Any,
    on_run: Any,
) -> list[Any]:
    """The lifecycle hooks the settings configure, as SDK hook providers."""
    if not settings.hooks:
        return []
    from locus.hooks import ExternalHooks, HookConfig

    try:
        config = HookConfig.from_settings(settings.hooks, source="settings")
    except TypeError as exc:
        problems.append(f"hooks: {exc}")
        return []
    problems.extend(f"hooks: {problem}" for problem in config.problems)
    for event in NOT_RUN:
        if config.has(event):
            problems.append(f"hooks: {event} hooks are not run in this version")
    return [
        ExternalHooks(
            config,
            cwd=str(cwd),
            session_id=session_id,
            env=settings.env or None,
            on_run=on_run,
            on_permission=gate.hook_decision,
            payload=lambda event: {"permission_mode": mode()},
        )
    ]


def _subject(arguments: dict[str, Any]) -> str:
    try:
        return json.dumps(arguments, sort_keys=True, default=str)[:300]
    except (TypeError, ValueError):
        return ""


async def connect_mcp(
    settings: Settings, gate: PermissionGate, problems: list[str]
) -> tuple[list[Tool], list[Any]]:
    """Connect the configured MCP servers. Returns their gated tools and the clients.

    A server that is signed in to through the browser is connected with the
    sign-in that is stored. No browser is opened from here: one with no
    sign-in, or with one that can no longer be renewed, is reported as
    waiting for ``/mcp login``.
    """
    if not settings.mcp_servers:
        return [], []
    try:
        from locus.integrations import MCPClient  # noqa: F401 - is the client installed
    except ImportError:
        problems.append(
            "mcpServers: the MCP client is not installed (pip install 'locus-code[mcp]')"
        )
        return [], []

    tools: list[Tool] = []
    clients: list[Any] = []
    for name, spec in settings.mcp_servers.items():
        prefix = f"mcp__{name}__"
        asked: list[str] = []
        unusable = mcpservers.needs_rename(name, spec)
        if unusable:
            problems.append(f"mcpServers.{name}: {unusable}")
            continue
        try:
            oauth = None
            if mcpservers.wants_browser(spec):
                if not mcpservers.signed_in(name, spec):
                    problems.append(mcpservers.needs_sign_in(name))
                    continue
                oauth = mcpservers.sign_in(name, spec, asked=asked)
            try:
                client = mcpservers.client_for(name, spec, oauth=oauth)
            except ValueError as exc:
                problems.append(f"mcpServers.{name}: {exc}")
                continue
            await client.connect()
            made = client.to_locus_tools(await client.list_tools())
        except Exception as exc:
            if asked:
                problems.append(mcpservers.needs_sign_in(name))
            else:
                problems.append(f"mcpServers.{name}: could not connect: {exc}")
            continue
        clients.append(client)
        for tool in made:
            named = (
                tool
                if tool.name.startswith(prefix)
                else tool.model_copy(update={"name": prefix + tool.name})
            )
            tools.append(gate.guard(named, kind=KIND_MCP, asset=_subject))
    return tools, clients


#: MCP tools beyond this many are loaded on demand instead of all at once.
EAGER_MCP_TOOLS = 12


def on_demand(settings: Settings, tools: list[Tool]) -> list[Tool]:
    """``tools`` as the agent gets them: all at once, or found through ``tool_search``.

    Every tool's description is sent with every request. A few servers can
    bring a hundred tools, most of them never used in a session: past a
    count they are held back, and the SDK's ``tool_search`` loads the ones a
    task needs. Only what the model is shown changes: a tool found this way
    is gated like any other.
    """
    choice = settings.tool_search.get("enabled")
    if choice is False or not tools:
        return tools
    above = settings.tool_search.get("above", EAGER_MCP_TOOLS)
    limit = above if isinstance(above, int) and not isinstance(above, bool) else EAGER_MCP_TOOLS
    if choice is not True and len(tools) <= limit:
        return tools
    return [tool.model_copy(update={"deferred": True}) for tool in tools]


async def close_mcp(clients: list[Any]) -> None:
    for client in clients:
        try:
            await client.close()
        except Exception:
            log.debug("closing an MCP client failed", exc_info=True)
