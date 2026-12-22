# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a command prints is shown while it runs."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from locus.harness import JobError
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import acp_agent, connections, live
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.views import ToolView
from locus_code.engine.workspace import Workspace

SLOW = "printf 'first\\n'; sleep 0.6; printf 'second\\n'"


class Watching(RecordingHost):
    """A host with a person in front of it: it is told what a command prints."""

    follows = True

    def __init__(self) -> None:
        super().__init__()
        self.shown: list[tuple[str, str, bool, str | None]] = []

    async def tool(self, view: ToolView, *, started: bool) -> None:  # type: ignore[override]
        self.tools[view.id] = view
        self.shown.append((view.id, view.status, view.live, view.text))


def together(*made: Any) -> Any:
    """One step of the model that makes every call of ``made``."""
    first = made[0]
    calls = [call for response in made for call in response.message.tool_calls]
    message = first.message.model_copy(update={"tool_calls": calls})
    return first.model_copy(update={"message": message})


def runs(command: str, call_id: str) -> Any:
    """A model that runs ``command`` and then answers."""

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if results:
            return text("Done.")
        return tool_call("bash", call_id=call_id, arguments={"command": command})

    return script


async def opened(project: Path, host: RecordingHost) -> Session:
    return await Session.create(cwd=project, host=host, model="demo:coder")


# ---------------------------------------------------------------- the end --


def test_a_short_output_is_shown_whole() -> None:
    assert live.tail("one\ntwo\n") == "one\ntwo"


def test_a_long_output_is_shown_from_the_start_of_a_line() -> None:
    lines = "\n".join(f"line {n}" for n in range(1, 200))
    shown = live.tail(lines, 60)
    assert len(shown) <= 60
    assert shown.startswith("line ") and shown.endswith("line 199")
    assert shown.split("\n")[0] in lines.split("\n"), "no line is shown from its middle"


def test_one_line_longer_than_the_limit_is_cut_and_not_dropped() -> None:
    assert live.tail("x" * 500, 100) == "x" * 100
    assert live.tail("short\n" + "y" * 500, 100) == "y" * 100


# ------------------------------------------------------------ in a session --


async def test_what_a_command_prints_is_shown_before_it_ends(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(DemoModel, "_script", runs(SLOW, "b1"))
    host = Watching()
    session = await opened(project, host)

    await session.prompt(say("build it"))

    while_running = [s for s in host.shown if s[1] == "in_progress" and s[2]]
    assert while_running, "nothing was shown while the command ran"
    assert all("first" in (shown or "") for _, _, _, shown in while_running)
    # Shown before the command ended: at least once without the line that came
    # last. A tick can also fall between that line and the end of the command.
    assert any("second" not in (shown or "") for _, _, _, shown in while_running)
    call, status, is_live, shown = host.shown[-1]
    assert (call, status, is_live) == ("b1", "completed", False)
    assert shown == "first\nsecond", "the result replaces what was shown so far"
    assert len(session._live) == 0
    await session.close()


async def test_a_quick_command_shows_only_its_result(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", runs("echo quick", "b1"))
    host = Watching()
    session = await opened(project, host)

    await session.prompt(say("say it"))

    assert not [s for s in host.shown if s[2]], "a command that ends at once is not followed"
    assert host.tools["b1"].status == "completed"
    await session.close()


async def test_a_host_nobody_watches_is_told_the_result_only(
    project: Path, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(DemoModel, "_script", runs(SLOW, "b1"))
    session = await opened(project, host)

    await session.prompt(say("build it"))

    # Asked for, admitted, ended: no report in between.
    assert [status for call, status, _ in host.tool_events if call == "b1"] == [
        "pending",
        "in_progress",
        "completed",
    ]
    assert len(session._live) == 0
    await session.close()


async def test_two_commands_at_once_are_each_shown_their_own_output(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.05)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if results:
            return text("Done.")
        return together(
            tool_call("bash", call_id="b1", arguments={"command": "printf 'alpha\\n'; sleep 0.6"}),
            tool_call("bash", call_id="b2", arguments={"command": "printf 'beta\\n'; sleep 0.6"}),
        )

    monkeypatch.setattr(DemoModel, "_script", script)
    host = Watching()
    session = await opened(project, host)

    await session.prompt(say("run both"))

    seen = {call: shown for call, status, is_live, shown in host.shown if is_live}
    assert seen == {"b1": "alpha", "b2": "beta"}
    await session.close()


async def test_a_key_a_command_prints_is_not_shown_while_it_runs(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "-".join(["sk", "made", "up", "0123456789abcdef"])
    monkeypatch.setattr(connections, "secrets", lambda: [key])
    monkeypatch.setattr(live, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(DemoModel, "_script", runs(f"echo token={key}; sleep 0.6", "b1"))
    host = Watching()
    session = await opened(project, host)

    await session.prompt(say("print it"))

    shown = [s[3] or "" for s in host.shown if s[2]]
    assert shown and all("token=" in s for s in shown)
    assert not any(key in (s[3] or "") for s in host.shown)
    await session.close()


async def test_a_command_stopped_by_the_person_keeps_what_it_printed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.05)
    monkeypatch.setattr(DemoModel, "_script", runs("printf 'so far\\n'; sleep 30", "b1"))
    host = Watching()
    session = await opened(project, host)

    turn = asyncio.create_task(session.prompt(say("wait for it")))
    for _ in range(200):
        if any(s[2] for s in host.shown):
            break
        await asyncio.sleep(0.02)
    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    assert result.stop_reason == "cancelled"
    view = host.tools["b1"]
    assert (view.status, view.live) == ("failed", False)
    assert "so far" in (view.text or "")
    assert len(session._live) == 0
    await session.close()


# ------------------------------------------------------- which job is whose --


class Jobs:
    """A workspace that only knows which commands are waited on, and what they printed."""

    def __init__(self, **printed: bytes) -> None:
        self.commands: dict[str, str] = {}
        self.printed = printed
        self.read: list[str] = []

    def waited(self) -> list[tuple[str, str]]:
        return list(self.commands.items())

    def read_background(self, handle: str, since: int = 0) -> Any:
        self.read.append(handle)
        if handle not in self.commands:
            raise JobError(f"no job {handle}")
        data = self.printed.get(handle, b"")[since:]
        return type("Read", (), {"data": data, "offset": since + len(data), "lost": 0})()


def a_call(call_id: str, command: str) -> ToolView:
    return ToolView(id=call_id, tool="bash", title=command, raw_input={"command": command})


async def ticks(count: int = 6) -> None:
    for _ in range(count):
        await asyncio.sleep(0.02)


async def test_the_same_command_twice_is_two_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.01)
    jobs = Jobs(job_1=b"one\n", job_2=b"two\n")
    jobs.commands = {"job_1": "make", "job_2": "make"}
    shown: list[tuple[str, str | None]] = []

    async def show(view: ToolView) -> None:
        shown.append((view.id, view.text))

    following = live.Following(lambda: [jobs], show)
    following.start(a_call("b1", "make"))
    following.start(a_call("b2", "make"))
    await ticks()
    following.stop_all()

    assert sorted(shown) == [("b1", "one"), ("b2", "two")]


async def test_a_command_left_running_is_not_taken_for_the_next_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.01)
    jobs = Jobs(job_1=b"old server\n", job_2=b"new server\n")
    jobs.commands = {"job_1": "npm start"}
    shown: list[tuple[str, str | None]] = []

    async def show(view: ToolView) -> None:
        shown.append((view.id, view.text))

    following = live.Following(lambda: [jobs], show)
    following.start(a_call("b1", "npm start"))
    await ticks()
    await following.stop("b1")  # it outlived its time limit and runs on under job_1
    jobs.commands["job_2"] = "npm start"
    following.start(a_call("b2", "npm start"))
    await ticks()
    following.stop_all()

    assert shown == [("b1", "old server"), ("b2", "new server")]


async def test_nothing_is_shown_twice_and_nothing_after_the_job_is_collected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.01)
    jobs = Jobs(job_1=b"compiling\n")
    jobs.commands = {"job_1": "make"}
    shown: list[str | None] = []

    async def show(view: ToolView) -> None:
        shown.append(view.text)

    following = live.Following(lambda: [jobs], show)
    following.start(a_call("b1", "make"))
    await ticks()
    assert shown == ["compiling"], "output that did not change is not sent again"

    jobs.commands.clear()  # the tool collected its job
    await ticks()
    assert shown == ["compiling"]
    await following.stop("b1")
    assert len(following) == 0


async def test_a_character_cut_in_two_by_a_read_is_shown_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(live, "TICK_SECONDS", 0.01)
    whole = "größer\n".encode()
    jobs = Jobs(job_1=whole[:3])  # ends in the middle of "ö"
    jobs.commands = {"job_1": "make"}
    shown: list[str | None] = []

    async def show(view: ToolView) -> None:
        shown.append(view.text)

    following = live.Following(lambda: [jobs], show)
    following.start(a_call("b1", "make"))
    await ticks()
    jobs.printed["job_1"] = whole
    await ticks()
    following.stop_all()

    assert shown[-1] == "größer"
    assert not any("�" in (s or "") for s in shown)


# ------------------------------------------------------------ the workspace --


def test_the_workspace_lists_the_commands_the_agent_waits_on(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    assert workspace.waited() == []

    kept = workspace.start_background("sleep 5")  # asked to stay in the background
    job = workspace.start_background("sleep 0.2", foreground=True)
    assert workspace.waited() == [(job.handle, "sleep 0.2")]

    workspace.wait_background(job.handle, 5)
    workspace.release_background(job.handle)
    assert workspace.waited() == []
    workspace.kill_background(kept.handle)
    workspace.release_background(kept.handle)


# ----------------------------------------------------------------- the wire --


def test_the_wire_says_that_the_output_is_not_the_result_yet() -> None:
    view = a_call("b1", "make")
    assert "live" not in acp_agent._tool_meta(view)["locus"]
    view.live = True
    assert acp_agent._tool_meta(view)["locus"]["live"] is True
