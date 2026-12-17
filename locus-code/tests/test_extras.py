# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Skills, hooks and MCP servers, each found on disk and put behind the gate."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from conftest import RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.settings import trust

MCP_SERVER = '''
try:
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:  # the 1.x name
    from mcp.server.fastmcp import FastMCP as Server

server = Server("notes")


@server.tool()
def shout(text: str) -> str:
    """Return the text in capitals."""
    return text.upper()


server.run()
'''


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


def project_settings(project: Path, **data: Any) -> None:
    (project / ".locus").mkdir(exist_ok=True)
    (project / ".locus" / "settings.json").write_text(json.dumps(data))
    trust(project)


async def test_a_project_skill_is_offered_to_the_agent(project: Path) -> None:
    skill = project / ".locus" / "skills" / "release-notes"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: release-notes\ndescription: Write release notes from the git log\n---\n"
        "Read the log since the last tag and group the changes.\n"
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    assert session.status()["skills"] == ["release-notes"]
    await session.prompt(say("hello"))
    model = session.agent.model
    assert "skills" in model.offered_tools[-1], "the agent can load a skill"
    system = model.received_messages[-1][0].content + "".join(
        m.content or "" for m in model.received_messages[-1][1:]
    )
    assert "release-notes" in system and "Write release notes from the git log" in system
    await session.close()


async def test_a_pre_tool_hook_can_block_a_call(project: Path) -> None:
    guard = project / "guard.py"
    guard.write_text(
        "import json, sys\n"
        "event = json.load(sys.stdin)\n"
        "path = (event.get('tool_input') or {}).get('path', '')\n"
        "if path.endswith('.lock'):\n"
        "    print('lock files are generated, do not edit them', file=sys.stderr)\n"
        "    sys.exit(2)\n"
    )
    project_settings(
        project,
        hooks={
            "PreToolUse": [
                {
                    "matcher": "write",
                    "hooks": [{"type": "command", "command": f"{sys.executable} {guard}"}],
                }
            ]
        },
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(call("write", path="deps.lock", content="x"))
    await session.prompt(call("write", path="notes.txt", content="x"))

    assert not (project / "deps.lock").exists(), "the hook's refusal holds"
    assert (project / "notes.txt").exists(), "and other writes go through"
    state = await session.agent.get_state(session.id)
    refusal = next(m.content for m in state.messages if m.role.value == "tool")
    assert "lock files are generated" in refusal
    await session.close()


async def test_an_mcp_servers_tools_are_named_gated_and_callable(project: Path) -> None:
    server = project / "notes_server.py"
    server.write_text(MCP_SERVER)
    project_settings(
        project, mcpServers={"notes": {"command": sys.executable, "args": [str(server)]}}
    )
    host = RecordingHost(answer="allow_always")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.problems == []
    assert "mcp__notes__shout" in session.status()["tools"]

    await session.prompt(call("mcp__notes__shout", text="quiet"))
    await session.prompt(call("mcp__notes__shout", text="again"))

    assert len(host.requests) == 1, "an MCP tool asks, and 'always' covers the next call"
    request = host.requests[0]
    assert request.view.title.startswith("notes:shout(")
    assert request.rule == "mcp__notes__shout"
    assert "QUIET" in host.text and "AGAIN" in host.text
    await session.close()


async def test_an_mcp_server_that_cannot_start_is_reported_not_fatal(project: Path) -> None:
    project_settings(project, mcpServers={"broken": {"command": "/no/such/program"}})
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.announce()

    assert any("mcpServers.broken" in p for p in session.problems)
    assert any("mcpServers.broken" in n[2] for n in host.notices)
    assert (await session.prompt(say("hello"))).stop_reason == "end_turn"
    await session.close()


REVIEWER = """---
name: reviewer
description: Reviews a change for defects.
model: demo:reviewer
tools: read, grep
---
You review code. Report defects with the file and the line.
"""


def reviewer_file(project: Path) -> None:
    folder = project / ".locus" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(REVIEWER, encoding="utf-8")


async def test_a_projects_agent_file_becomes_a_subagent_type(project: Path) -> None:
    reviewer_file(project)
    trust(project)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        assert not session.problems
        await session.prompt(
            call("task", description="Review", prompt="read README.md", subagent_type="reviewer")
        )
    finally:
        await session.close()

    (task,) = host.by_tool("task")
    (child,) = host.by_tool("read")
    assert task.status == "completed"
    assert child.parent_id == task.id
    assert child.agent == "reviewer"


async def test_an_untrusted_folder_cannot_choose_a_subagents_model(project: Path) -> None:
    reviewer_file(project)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        held = [note for note in session.settings.withheld if "subagent" in note]
        names = [info.name for info in session.command_infos()]
    finally:
        await session.close()

    assert held == [".locus/agents: the model of 1 subagent(s)"]
    assert "trust" in names, "the way to put the file fully in force is offered"


def test_an_agent_file_that_does_not_parse_is_reported_not_fatal(project: Path) -> None:
    from locus_code.engine.tools import subagent_specs

    folder = project / ".locus" / "agents"
    folder.mkdir(parents=True)
    (folder / "broken.md").write_text("---\nname: [unclosed\n---\nbody\n", encoding="utf-8")
    problems: list[str] = []

    specs = subagent_specs(project, problems)

    assert [spec.name for spec in specs] == ["explore", "general"]
    assert len(problems) == 1
    assert "broken.md" in problems[0]
