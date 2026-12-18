# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Work in the background: subagents nobody waits for, and commands left running."""

from __future__ import annotations

import asyncio
import contextvars
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import background
from locus_code.engine import session as session_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.permissions import IN_BACKGROUND, STOPPED_REFUSAL
from locus_code.engine.session import Session


class StayingHost(RecordingHost):
    """A host whose person stays between turns, as in the terminal."""

    interactive = True


def is_main(model: Any) -> bool:
    """Whether the request being answered is the main agent's, not a subagent's."""
    system = next((m.content or "" for m in model.received_messages[-1] if m.role == "system"), "")
    return "You are Locus Code" in system


def sent(model: Any) -> str:
    return "".join(m.content or "" for m in model.received_messages[-1])


def start(description: str = "count the files", **more: Any) -> Any:
    arguments = {
        "description": description,
        "prompt": "Count the files under src.",
        "subagent_type": "explore",
        "background": True,
        **more,
    }
    return tool_call("task", call_id="t1", arguments=arguments)


async def test_a_background_subagent_works_while_the_agent_goes_on(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("There is 1 file under src: src/calc.py.")
        if not results:
            return start()
        if len(results) == 1:
            assert results[0].startswith("Started in the background as bg1 (explore).")
            return tool_call(
                "task_output", call_id="o1", arguments={"task_id": "bg1", "wait_seconds": 20}
            )
        assert "There is 1 file under src" in results[1] and "[task_id=task_" in results[1]
        return text("One file: src/calc.py.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("how many files are under src?"))

    assert result.text == "One file: src/calc.py."
    (started,) = host.by_tool("task")
    assert started.summary == "running in the background as bg1"
    assert ("info", "Background agent finished: count the files") in [n[:2] for n in host.notices]
    (job,) = session.jobs.all()
    assert job.status == "done" and job.collected
    await session.close()


async def test_a_report_nobody_read_reaches_the_agent_with_the_next_message(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("There is 1 file under src.")
        if "and now?" in prompt:
            seen.append(sent(self))
            return text("It found one file.")
        return text("Started the count.") if results else start()

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("count the files in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)
    assert not job.collected

    result = await session.prompt(say("and now?"))

    assert result.text == "It found one file."
    assert "The background subagent bg1 (count the files) finished while you were not" in seen[0]
    assert "There is 1 file under src." in seen[0]
    assert job.collected, "it is told once"
    await session.close()


async def test_a_finished_background_subagent_is_continued_by_its_id(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            asked.append(prompt)
            return text(f"answer {len(asked)}")
        if "more" in prompt and not results:
            return tool_call(
                "task",
                call_id="t2",
                arguments={"description": "again", "prompt": "And the tests?", "task_id": "bg1"},
            )
        if results:
            return text(results[-1].split("\n")[0])
        return start()

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=StayingHost(), model="demo:coder")
    await session.prompt(say("count"))
    await asyncio.wait_for(session.jobs.all()[0].done.wait(), 10)

    result = await session.prompt(say("more"))

    assert asked == ["Count the files under src.", "And the tests?"]
    assert result.text == "answer 2", "the same subagent answered, with its conversation"
    await session.close()


async def test_a_run_nobody_attends_waits_for_every_subagent(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("There is 1 file under src.")
        assert "task_output" not in offered and "wait_shell" in offered
        return text(results[0].split("\n")[0]) if results else start()

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("count"))

    assert result.text == "There is 1 file under src.", "the call waited for the answer"
    assert session.jobs.all() == []
    await session.close()


async def test_a_background_subagent_is_stopped_by_name(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(background, "STOP_GRACE_SECONDS", 0.2)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return tool_call("bash", call_id="b1", arguments={"command": "mkdir asked"})
        return text("Started.") if results else start(subagent_type="general")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    host.gate = asyncio.Event()  # the subagent's command waits for an answer
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("go"))
    (job,) = session.jobs.all()
    for _ in range(100):
        if host.requests:
            break
        await asyncio.sleep(0.02)
    assert host.requests and job.running, "it is asking to run its command"

    await session.prompt(say("/tasks"))
    assert host.notices[-1][1] == "Background: 1 running" and "bg1 (general)" in host.notices[-1][2]
    await session.prompt(say("/tasks stop bg1"))

    assert job.status == "stopped" and host.notices[-1][:2] == ("info", "Stopped")
    assert ("warning", "Background agent was stopped: count the files") in [
        n[:2] for n in host.notices
    ]
    await session.close()


async def _asking(host: RecordingHost) -> None:
    """Wait until a background subagent is asking to run its command."""
    for _ in range(200):
        if host.requests:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the subagent never asked")


async def test_a_message_reaches_a_subagent_that_is_still_working(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if is_main(self):
            if "send" in prompt and not results:
                arguments = {"task_id": "bg1", "message": "Count the tests folder too."}
                return tool_call("task_send", call_id="s1", arguments=arguments)
            if "send" in prompt:
                assert results[-1] == "Sent to bg1. It reads the message after the step it is on."
                return text("Told it.")
            return text("Started.") if results else start(subagent_type="general")
        if not results:
            # A command that changes something, so that it asks first.
            command = "echo 1 file | tee count.txt"
            return tool_call("bash", call_id="b1", arguments={"command": command})
        read.append(results[-1])
        return text("1 file under src, and no tests folder.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    host.gate = asyncio.Event()  # the subagent's command waits for an answer
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "task_send" in session._tool_names
    await session.prompt(say("count in the background"))
    (job,) = session.jobs.all()
    await _asking(host)

    result = await session.prompt(say("send it one more thing"))
    assert result.text == "Told it." and job.running and len(job.inbox) == 1
    host.gate.set()
    await asyncio.wait_for(job.done.wait(), 10)

    assert job.status == "done" and job.result == "1 file under src, and no tests folder."
    (result_read,) = read
    assert result_read.startswith("exit 0\n1 file\n\n[A message from the agent that started you")
    assert result_read.endswith("- Count the tests folder too.]")
    assert "A message from the agent that started you" in result_read
    assert len(job.inbox) == 0, "it was read once"
    await session.close()


async def test_a_message_that_comes_after_the_last_step_is_a_turn_of_its_own(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    release = asyncio.Event()

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if is_main(self):
            return text("Started.") if results else start()
        asked.append(prompt)
        return text("Two files." if "arrived as you were finishing" in prompt else "One file.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=StayingHost(), model="demo:coder")
    send = background.Subagent.send

    async def slow(self: Any, prompt: str, **more: Any) -> Any:
        # The first answer is held until the message is in the inbox: it then
        # arrived while the subagent gave its last answer, read by nobody.
        if not asked:
            await release.wait()
        return await send(self, prompt, **more)

    monkeypatch.setattr(background.Subagent, "send", slow)
    await session.prompt(say("count in the background"))
    (job,) = session.jobs.all()

    await session.prompt(say("/tasks tell bg1 look again, src has two files now"))
    release.set()
    await asyncio.wait_for(job.done.wait(), 10)

    assert job.status == "done" and job.result == "Two files."
    assert len(asked) == 2 and "- look again, src has two files now" in asked[1]
    await session.close()


async def test_a_finished_subagent_starts_again_on_a_message(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if is_main(self):
            return text("Started.") if results else start()
        asked.append(sent(self))
        return text("Now with the tests: two." if len(asked) > 1 else "One file.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("count in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)
    assert job.result == "One file."

    await session.prompt(say("/tasks tell bg1 count the tests as well"))

    assert host.notices[-1][1] == "bg1 had ended (done). It is working again, on your message."
    await asyncio.wait_for(job.done.wait(), 10)
    assert job.status == "done" and job.result == "Now with the tests: two."
    assert not job.collected, "the new answer has not been read"
    assert "One file." in asked[1] and "count the tests as well" in asked[1], "same conversation"
    await session.close()


async def test_a_message_needs_a_known_subagent_and_some_text(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("One file.")
        return text("Started.") if results else start()

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/tasks tell bg1 hello"))
    assert host.notices[-1][1:] == (
        "Usage: /tasks tell <id> <message>",
        "Background agents: none has been started.",
    )
    await session.prompt(say("count in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)
    await session.prompt(say("/tasks tell bg1"))
    assert host.notices[-1][2] == "Background agents: bg1."

    tell = next(t for t in session.agent.config.tools if t.name == "task_send")
    assert await tell.fn(task_id="bg9", message="hello") == (
        "No background subagent 'bg9'. Known: bg1."
    )
    assert await tell.fn(task_id="bg1", message="  ") == "Nothing was sent: the message is empty."
    long = "x" * (background.MESSAGE_CHARS + 1)
    assert "longer than 4000 characters" in await tell.fn(task_id="bg1", message=long)
    await session.close()


async def test_a_subagent_cannot_message_other_subagents(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    offered_to: dict[str, set[str]] = {}

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        offered_to["main" if is_main(self) else "sub"] = set(offered)
        if not is_main(self):
            return text("One file.")
        return text("Started.") if results else start(subagent_type="general")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=StayingHost(), model="demo:coder")
    await session.prompt(say("count in the background"))
    (job,) = session.jobs.all()
    await asyncio.wait_for(job.done.wait(), 10)

    assert {"task_send", "task_output", "task_stop", "list_agents"} <= offered_to["main"]
    assert not {"task_send", "task_output", "task_stop", "list_agents"} & offered_to["sub"]
    await session.close()


async def test_list_agents_names_the_kinds_of_subagent(project: Path) -> None:
    agents = project / ".locus" / "agents"
    agents.mkdir(parents=True)
    (agents / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews a change for defects.\n"
        "tools: [read, grep]\n---\nYou review code.\n",
        encoding="utf-8",
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    listing = next(t for t in session.agent.config.tools if t.name == "list_agents")

    said = await listing.fn()

    assert "explore: Read-only research across the codebase" in said
    assert "  tools: read, ls, glob, grep, skill_file, locus_docs" in said
    assert "general: A self-contained sub-task" in said
    assert "reviewer: Reviews a change for defects.\n  tools: read, grep" in said
    assert "reviewer.md" in said
    await session.close()


async def test_stopping_the_turn_does_not_stop_a_background_subagent(session: Session) -> None:
    read = next(t for t in session.harness.tools if t.name == "read")
    session.gate.halted = True  # the person pressed Esc

    assert await read.fn(path="README.md") == STOPPED_REFUSAL

    context = contextvars.Context()
    context.run(IN_BACKGROUND.set, True)
    result = await asyncio.get_running_loop().create_task(
        read.fn(path="README.md"), context=context
    )
    assert "# Demo project" in result


async def test_wait_shell_returns_at_the_line_it_waits_for_and_then_at_the_exit(
    session: Session,
) -> None:
    wait = background.make_wait_shell(session.backend).fn
    job = session.backend.start_background("echo starting; sleep 0.3; echo ready; sleep 0.3")

    first = await wait(job.handle, 10, "^ready")
    assert first.startswith(f"{job.handle} printed a line matching `until`: ready")
    assert "starting\nready" in first

    second = await wait(job.handle, 10)
    assert second.startswith(f"{job.handle} exited with code 0")
    assert "starting" not in second, "only what was printed since the last wait"

    assert (await wait("sh99", 1)).startswith("Error:")
    assert "not a regular expression" in await wait(job.handle, 1, "(")


async def test_wait_shell_gives_up_after_the_time_it_was_given(session: Session) -> None:
    wait = background.make_wait_shell(session.backend).fn
    job = session.backend.start_background("sleep 5")

    answer = await wait(job.handle, 1)

    assert answer.startswith(f"{job.handle} is still running after the wait")
    session.backend.kill_background(job.handle)


async def test_a_command_that_exits_while_nobody_works_is_told_to_both(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_mod, "WATCH_SECONDS", 0.05)
    seen: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if "and now?" in prompt:
            seen.append(sent(self))
            return text("It exited.")
        if results:
            return text("Started the build.")
        return tool_call(
            "bash", call_id="b1", arguments={"command": "sleep 0.4; exit 3", "background": True}
        )

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("build in the background"))

    for _ in range(100):
        if any(title.startswith("Background command exited") for _, title, _ in host.notices):
            break
        await asyncio.sleep(0.05)
    assert ("warning", "Background command exited with code 3") in [n[:2] for n in host.notices]

    await session.prompt(say("and now?"))

    assert "The background command sh1 (sleep 0.4; exit 3) exited with code 3" in seen[0]
    await session.close()


async def test_the_agent_can_put_itself_in_plan_mode(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if results:
            told.append(results[-1])
            return text("Reading the module first.")
        return tool_call("enter_plan_mode", call_id="p1", arguments={"reason": "a large change"})

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(say("rework the module"))

    assert session.mode == "plan" and host.modes == ["plan"]
    assert told[0].startswith("Plan mode is on: nothing can be changed until")
    (view,) = host.by_tool("enter_plan_mode")
    assert view.title == "Plan mode(a large change)"
    await session.close()


async def test_a_run_nobody_attends_is_not_put_in_plan_mode(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if results:
            return text(results[-1])
        return tool_call("enter_plan_mode", call_id="p1", arguments={})

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    host.can_approve = False
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    result = await session.prompt(say("rework the module"))

    assert session.mode == "auto" and result.text.startswith("Nobody is attending this run")
    await session.close()


async def test_export_writes_the_conversation_as_markdown(
    project: Path, session: Session, host: RecordingHost
) -> None:
    await session.prompt(say("/export"))
    assert host.notices[-1][:2] == ("info", "Nothing to export yet")

    await session.prompt(
        say('json {"tool": "write", "args": {"path": "a.txt", "content": "x\\n"}}')
    )
    await session.prompt(say("/export notes/talk.md"))

    assert host.notices[-1][1] == "Exported"
    written = (project / "notes" / "talk.md").read_text()
    assert written.startswith("# json {")
    assert "## You" in written and "## Locus Code" in written
    assert "- **Write(a.txt)**" in written and "+x" in written, "the call and its diff"
    assert f"- Session: {session.id}" in written

    await session.prompt(say("/export notes/talk.md"))
    assert host.notices[-1][:2] == ("warning", "Not exported"), "an existing file is kept"

    await session.prompt(say("/export"))
    (made,) = list(project.glob("locus-code-*.md"))
    assert made.read_text().startswith("# json {")
