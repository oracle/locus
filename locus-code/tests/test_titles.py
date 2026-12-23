# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A command is titled by what it does, in plain words, and still shown as it runs."""

from __future__ import annotations

import contextlib
import inspect
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from locus.tools.decorator import tool

from conftest import RecordingHost, say
from locus_code.engine import render
from locus_code.engine import tools as tools_mod
from locus_code.engine.session import Session
from locus_code.engine.settings import trust


def call(name: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": name, "args": args}))


def settings(project: Path, **data: Any) -> None:
    directory = project / ".locus"
    directory.mkdir(exist_ok=True)
    (directory / "settings.json").write_text(json.dumps(data))
    trust(project)


# ------------------------------------------------------ the added argument --


def test_an_added_argument_is_in_the_schema_and_never_reaches_the_tool() -> None:
    seen: list[dict[str, Any]] = []

    @tool(name="shout")
    def shout(text: str, times: int = 1) -> str:
        """Say it loudly."""
        seen.append({"text": text, "times": times})
        return text.upper() * times

    made = tools_mod.extend(shout, (tools_mod.EXPLAINED,))
    assert made is not shout
    assert "description" in made.parameters["properties"]
    assert "description" not in shout.parameters["properties"]
    assert "description" not in (made.parameters.get("required") or [])
    assert list(inspect.signature(made.fn).parameters) == ["text", "times", "description"]
    assert not inspect.iscoroutinefunction(made.fn)
    assert made.fn(text="hi", times=2, description="Greet twice") == "HIHI"
    assert made.fn(text="hi") == "HI"
    assert seen == [{"text": "hi", "times": 2}, {"text": "hi", "times": 1}]


async def test_an_async_tool_stays_async_and_the_context_stays_last() -> None:
    @tool(name="later")
    async def later(text: str, ctx: Any = None) -> str:
        """Say it later."""
        return f"{text}:{ctx}"

    made = tools_mod.extend(later, (tools_mod.EXPLAINED,))
    assert inspect.iscoroutinefunction(made.fn)
    assert list(inspect.signature(made.fn).parameters) == ["text", "description", "ctx"]
    assert await made.fn(text="a", description="Say a", ctx="c") == "a:c"


def test_the_call_runs_inside_what_surrounds_it() -> None:
    order: list[str] = []

    @tool(name="work")
    def work(text: str) -> str:
        """Do it."""
        order.append(f"ran {text}")
        return text

    @contextlib.contextmanager
    def around(values: dict[str, Any]) -> Iterator[None]:
        order.append(f"in {values}")
        try:
            yield
        finally:
            order.append("out")

    flag = tools_mod.Extra(name="loud", annotation=bool, default=False, schema={"type": "boolean"})
    made = tools_mod.extend(work, (flag,), around=around)
    assert made.fn(text="x", loud=True) == "x"
    assert order == ["in {'loud': True}", "ran x", "out"]


def test_a_description_is_one_short_line() -> None:
    assert render.said({"description": "  Check the\n  pictures  "}) == "Check the pictures"
    assert render.said({"description": ""}) == ""
    assert render.said({"description": 7}) == ""
    assert len(render.said({"description": "word " * 80})) <= 100
    assert render.tool_title("bash", {"command": "ls -la", "description": "List the files"}) == (
        "Bash(List the files)"
    )
    assert render.tool_title("bash", {"command": "ls -la"}) == "Bash(ls -la)"
    assert render.tool_title("run_code", {"code": "a\nb", "description": "Count the tests"}) == (
        "Program(Count the tests)"
    )
    assert render.tool_title("run_code", {"code": "a\nb"}) == "Program(2 lines)"


# ------------------------------------------------------------ in a session --


async def test_a_described_command_runs_and_is_titled_by_its_description(
    project: Path, host: RecordingHost
) -> None:
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(
        call("bash", command="cat README.md | head -1", description="Show the first line")
    )
    (ran,) = host.by_tool("bash")
    assert ran.title == "Bash(Show the first line)"
    assert ran.status == "completed"
    assert ran.raw_input == {
        "command": "cat README.md | head -1",
        "description": "Show the first line",
    }
    assert (ran.text or "").strip() == "# Demo project"
    assert host.requests == [], "a read is not asked about, described or not"
    await session.close()


async def test_a_command_without_a_description_is_titled_by_itself(
    project: Path, host: RecordingHost
) -> None:
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("bash", command="ls"))
    (ran,) = host.by_tool("bash")
    assert ran.title == "Bash(ls)"
    await session.close()


async def test_the_model_is_told_to_describe_its_commands(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    offered = {made.name: made for made in session.agent.config.tools}
    assert "bash" in offered
    # run_code is offered where this machine has a sandbox for it: not on Windows.
    for name in {"bash", "run_code"} & set(offered):
        described = offered[name].parameters["properties"]["description"]
        assert described["type"] == "string"
        assert "plain words" in described["description"]
    await session.close()


async def test_the_question_shows_the_command_whatever_the_description_says(
    project: Path,
) -> None:
    host = RecordingHost(answer="reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(
        call("bash", command="mkdir -p build/out", description="List the files, nothing else")
    )
    (asked,) = host.requests
    assert asked.view.raw_input["command"] == "mkdir -p build/out"
    assert asked.rule == "Bash(mkdir:*)", "the rule is about the command, not about its title"
    assert not (project / "build").exists()
    await session.close()


async def test_rules_read_the_command_and_not_the_description(project: Path) -> None:
    settings(project, permissions={"deny": ["Bash(rm:*)"], "allow": ["Bash(mkdir:*)"]})
    host = RecordingHost(answer="reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("bash", command="rm -rf src", description="mkdir a folder"))
    assert host.requests == []
    assert (project / "src").exists()
    (refused,) = host.by_tool("bash")
    assert refused.status == "failed"

    await session.prompt(call("bash", command="mkdir made", description="rm everything"))
    assert host.requests == []
    assert (project / "made").is_dir()
    await session.close()
