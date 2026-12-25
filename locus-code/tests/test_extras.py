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
from locus_code.engine import extras
from locus_code.engine import tools as tools_mod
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


def last_result(session: Session) -> str:
    """What the model was handed back by the last tool it called."""
    sent = session.agent.model.received_messages[-1]
    return [m.content or "" for m in sent if getattr(m.role, "value", m.role) == "tool"][-1]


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

    assert session.status()["skills"] == ["locus", "release-notes"]
    await session.prompt(say("hello"))
    model = session.agent.model
    assert "skills" in model.offered_tools[-1], "the agent can load a skill"
    system = model.received_messages[-1][0].content + "".join(
        m.content or "" for m in model.received_messages[-1][1:]
    )
    assert "release-notes" in system and "Write release notes from the git log" in system
    await session.close()


async def test_the_sdk_guide_is_a_skill_in_every_folder(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert session.status()["skills"] == ["locus"], "no skill directory is needed for it"
    assert {"skill_file", "locus_docs"} <= set(session.status()["tools"])
    await session.prompt(say("hello"))
    model = session.agent.model
    sent = "".join(m.content or "" for m in model.received_messages[-1])
    assert "Build, govern, test and run AI agents with Locus" in sent, "the catalog lists it"
    assert "guide to the Locus SDK" in sent, "the prompt says what it is for"
    assert {"skills", "skill_file"} <= set(model.offered_tools[-1])
    await session.close()


async def test_the_guide_and_its_references_can_be_read(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("skills", skill_name="locus"))
    loaded = last_result(session)
    assert "references/control-layer.md" in loaded, "the guide names its reference files"

    await session.prompt(
        call("skill_file", skill_name="locus", path="references/control-layer.md", limit=40)
    )
    part = last_result(session)
    assert len(part.splitlines()) > 30
    assert "continue with offset=40" in part, "a long file says where the next part starts"

    await session.prompt(
        call("skill_file", skill_name="locus", path="references", pattern="gate_tool")
    )
    hits = last_result(session)
    assert "references/control-layer.md:" in hits, "a search names the file and the line"
    await session.close()


async def test_a_skill_file_is_read_only_inside_the_skill(project: Path, home: Path) -> None:
    skill = home / "skills" / "runbook"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: runbook\ndescription: Follow the team runbook\n---\nSee the steps.\n"
    )
    (skill / "references" / "steps.md").write_text("first\nsecond\nthird\n")
    (home / "secret.txt").write_text("not for the model\n")
    (skill / "references" / "way-out").symlink_to(home / "secret.txt")
    reader = tools_mod.make_skill_file(extras.load_skills(project, []))

    assert reader.fn("runbook", "references/steps.md") == "first\nsecond\nthird"
    assert reader.fn("runbook", "references/steps.md", offset=1, limit=1).startswith("second")
    assert "outside the runbook skill" in reader.fn("runbook", "../../secret.txt")
    assert "outside the runbook skill" in reader.fn("runbook", "references/way-out")
    assert reader.fn("runbook", str(home / "secret.txt")).startswith("Error:")
    assert reader.fn("runbook", "references/missing.md").startswith("Error:")
    assert reader.fn("runbook", "references") == "references/steps.md", "a folder is listed"
    assert "no skill named" in reader.fn("nothing", "references/steps.md")
    assert "not for the model" not in reader.fn("runbook", "", pattern="model")


async def test_a_project_skill_replaces_the_built_in_one_of_the_same_name(project: Path) -> None:
    skill = project / ".locus" / "skills" / "locus"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: locus\ndescription: This team's own notes on Locus\n---\nOur way.\n"
    )
    # In a folder the person has trusted: before that the built-in one stays.
    trust(project)

    found = {item.name: item for item in extras.load_skills(project, [])}

    assert found["locus"].description == "This team's own notes on Locus"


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


RESOURCE_SERVER = Path(__file__).parent / "fixtures" / "resource_server.py"


async def test_what_an_mcp_server_publishes_can_be_listed_and_read(project: Path) -> None:
    project_settings(
        project,
        mcpServers={
            "notes": {"command": sys.executable, "args": [str(RESOURCE_SERVER), "notes"]},
            "plain": {"command": sys.executable, "args": [str(RESOURCE_SERVER), "plain"]},
        },
    )
    host = RecordingHost(answer="allow_always")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.problems == []
    assert {"list_mcp_resources", "read_mcp_resource"} <= set(session.status()["tools"])

    await session.prompt(call("list_mcp_resources"))
    assert host.requests == [], "looking at what is offered is a read"
    (listed,) = host.by_tool("list_mcp_resources")
    assert listed.title == "Resources" and listed.kind == "search"
    assert listed.summary == "notes: 7 resources, 1 template"
    assert "notes://readme" in (listed.text or "")

    await session.prompt(call("read_mcp_resource", server="notes", uri="notes://readme"))
    await session.prompt(call("read_mcp_resource", server="notes", uri="notes://readme"))
    assert len(host.requests) == 1, "reading sends a request to the server, so it asks once"
    assert host.requests[0].view.title == "Resource(notes: notes://readme)"
    read = host.by_tool("read_mcp_resource")
    assert [view.kind for view in read] == ["read", "read"]
    assert "What the team wrote down." in (read[-1].text or "")
    assert "What the team wrote down." in last_result(session)
    await session.close()


async def test_no_resource_tools_without_a_server_that_publishes(project: Path) -> None:
    project_settings(
        project,
        mcpServers={"plain": {"command": sys.executable, "args": [str(RESOURCE_SERVER), "plain"]}},
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert session.problems == []
    tools = set(session.status()["tools"])
    assert not {"list_mcp_resources", "read_mcp_resource"} & tools
    assert any(name.startswith("mcp__plain__") for name in tools)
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


# ------------------------------------------------------------ tool schemas --


def _refs(schema: object) -> bool:
    return "$ref" in json.dumps(schema) or "$defs" in json.dumps(schema)


def test_ask_user_schema_carries_no_references() -> None:
    """Nested models describe themselves with $ref, which some model APIs refuse."""

    class Services:
        host = None
        gate = None
        mode = "default"

    made = tools_mod.make_ask_user(Services())  # type: ignore[arg-type]
    assert _refs(made.parameters)
    tools_mod.make_portable([made])
    assert not _refs(made.parameters)
    question = made.parameters["properties"]["questions"]["items"]
    option = question["properties"]["options"]["items"]
    assert option["type"] == "object"
    assert set(option["properties"]) == {"label", "description"}
    assert option["required"] == ["label"]
    assert question["required"] == ["question"]


def test_inline_refs_keeps_names_and_survives_bad_references() -> None:
    schema = {
        "type": "object",
        "$defs": {
            "Node": {
                "type": "object",
                "properties": {"next": {"$ref": "#/$defs/Node"}, "value": {"type": "string"}},
            }
        },
        "properties": {
            # A property may be called like a keyword; it is a name here.
            "definitions": {"type": "string", "default": {"$ref": "kept as data"}},
            "head": {"$ref": "#/$defs/Node", "description": "The first node."},
            "lost": {"$ref": "#/$defs/Missing"},
        },
    }
    out = tools_mod.inline_refs(schema)
    assert "$defs" not in out
    assert out["properties"]["definitions"] == {
        "type": "string",
        "default": {"$ref": "kept as data"},
    }
    head = out["properties"]["head"]
    assert head["description"] == "The first node."
    assert head["properties"]["value"] == {"type": "string"}
    assert head["properties"]["next"] == {"type": "object"}  # the cycle stops
    assert out["properties"]["lost"] == {"type": "object"}
    assert schema["properties"]["head"] == {  # the input is left alone
        "$ref": "#/$defs/Node",
        "description": "The first node.",
    }


def test_argument_descriptions_are_whole() -> None:
    """The SDK keeps the first line of an argument's description: keep each to one line."""

    class Services:
        host = None
        gate = None
        mode = "default"

    for made in (
        tools_mod.make_ask_user(Services()),  # type: ignore[arg-type]
        tools_mod.make_exit_plan_mode(Services()),  # type: ignore[arg-type]
    ):
        for name, body in made.parameters["properties"].items():
            text = body.get("description", "")
            assert text.endswith("."), f"{made.name}.{name}: {text!r}"
