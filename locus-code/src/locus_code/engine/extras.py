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

from locus_code.engine.settings import Settings, home

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.permissions import PermissionGate

log = logging.getLogger("locus_code.extras")

#: The gate's kind for a tool it knows nothing about: it asks.
KIND_MCP = "mcp.call"


def skill_dirs(cwd: Path) -> list[Path]:
    """Where skills live, most general first."""
    return [home() / "skills", cwd / ".agents" / "skills", cwd / ".locus" / "skills"]


def load_skills(cwd: Path, problems: list[str]) -> list[Any]:
    """Every skill for a project. A closer directory wins on a repeated name."""
    from locus.skills import Skill

    found: dict[str, Any] = {}
    for directory in skill_dirs(cwd):
        if not directory.is_dir():
            continue
        try:
            for skill in Skill.from_directory(directory):
                found[skill.name] = skill
        except Exception as exc:
            problems.append(f"skills in {directory}: {exc}")
    return list(found.values())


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
    """Connect the configured MCP servers. Returns their gated tools and the clients."""
    if not settings.mcp_servers:
        return [], []
    try:
        from locus.integrations import MCPClient
    except ImportError:
        problems.append(
            "mcpServers: the MCP client is not installed (pip install 'locus-code[mcp]')"
        )
        return [], []

    tools: list[Tool] = []
    clients: list[Any] = []
    for name, spec in settings.mcp_servers.items():
        prefix = f"mcp__{name}__"
        try:
            if spec.get("command"):
                command = [str(spec["command"]), *[str(a) for a in spec.get("args") or []]]
                client = MCPClient(
                    server_command=command,
                    env={str(k): str(v) for k, v in (spec.get("env") or {}).items()} or None,
                    name=name,
                    prefix=prefix,
                )
            elif spec.get("url"):
                client = MCPClient(
                    base_url=str(spec["url"]),
                    headers={str(k): str(v) for k, v in (spec.get("headers") or {}).items()},
                    name=name,
                    prefix=prefix,
                )
            else:
                problems.append(f'mcpServers.{name}: needs a "command" or a "url"')
                continue
            await client.connect()
            made = client.to_locus_tools(await client.list_tools())
        except Exception as exc:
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


async def close_mcp(clients: list[Any]) -> None:
    for client in clients:
        try:
            await client.close()
        except Exception:
            log.debug("closing an MCP client failed", exc_info=True)
