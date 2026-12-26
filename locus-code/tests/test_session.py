# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session, driven through a recording host with the offline model."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import models
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import session as session_mod
from locus_code.engine.session import Session, _tokens
from locus_code.engine.settings import load_settings
from locus_code.engine.store import SessionStore, list_sessions
from locus_code.engine.views import PermissionReply, TurnResult


async def test_a_plain_answer_streams_as_one_message(session: Session, host: RecordingHost) -> None:
    result = await session.prompt(say("hello"))

    assert result.stop_reason == "end_turn"
    assert result.error is None
    assert len(host.texts) == 1
    assert "offline demo model" in host.text
    assert result.text == host.text
    assert result.tokens.input > 0 and result.tokens.output > 0
    assert host.usages[-1].used > 0
    assert host.usages[-1].size == 200_000
    assert host.titles[-1] == "hello"


async def test_a_read_shows_a_call_that_completes(session: Session, host: RecordingHost) -> None:
    await session.prompt(say("read README.md"))

    (view,) = host.by_tool("read")
    assert view.title == "Read(README.md)"
    assert view.kind == "read"
    assert view.status == "completed"
    assert view.summary == "3 lines"
    assert view.locations == [str(session.cwd / "README.md")]
    assert "# Demo project" in (view.text or "")
    assert [status for _, status, _ in host.tool_events] == ["pending", "in_progress", "completed"]
    assert host.requests == [], "a read must not ask"
    assert "3 lines" in host.text


async def test_an_edit_asks_with_the_diff_then_changes_the_file(
    session: Session, host: RecordingHost, project: Path
) -> None:
    await session.prompt(say("edit src/calc.py"))

    (request,) = host.requests
    assert request.view.tool == "edit"
    assert request.reason == "changes a file"
    assert [o.id for o in request.options] == ["allow_once", "allow_always", "reject_once"]
    (diff,) = request.view.diffs
    assert diff.path == str(project / "src" / "calc.py")
    assert diff.old == "def add(a, b):\n    return a + b\n"
    assert diff.new.startswith("# Edited by the Locus Code demo model.\ndef add")

    (view,) = host.by_tool("edit")
    assert view.status == "completed"
    assert view.summary == "+1 −0"
    assert view.diffs[0].new == diff.new
    assert (project / "src" / "calc.py").read_text().startswith("# Edited by")


async def test_declining_leaves_the_file_alone_and_ends_the_turn(
    project: Path,
) -> None:
    host = RecordingHost(answer="reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    before = (project / "src" / "calc.py").read_text()

    result = await session.prompt(say("edit src/calc.py"))

    assert (project / "src" / "calc.py").read_text() == before
    (view,) = host.by_tool("edit")
    assert view.status == "failed"
    assert view.summary == "Declined"
    assert result.stop_reason == "cancelled", "a bare no stops the turn"
    await session.close()


async def test_declining_with_a_reason_lets_the_agent_carry_on(project: Path) -> None:
    host = RecordingHost(
        answer=lambda request: PermissionReply(option="reject_once", feedback="leave calc alone")
    )
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    before = (project / "src" / "calc.py").read_text()

    result = await session.prompt(say("edit src/calc.py"))

    assert (project / "src" / "calc.py").read_text() == before
    assert result.stop_reason == "end_turn"
    assert "unchanged" in host.text
    state = await session.agent.get_state(session.id)
    refusal = next(
        m.content
        for m in state.messages
        if m.role.value == "tool" and "declined" in (m.content or "")
    )
    assert "leave calc alone" in refusal
    await session.close()


async def test_dont_ask_again_for_edits_switches_the_mode(project: Path) -> None:
    host = RecordingHost(answer="allow_always")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("edit src/calc.py"))
    assert session.mode == "accept-edits"
    assert host.modes == ["accept-edits"]

    await session.prompt(say("write notes.txt"))
    assert len(host.requests) == 1, "the second change must not ask"
    assert (project / "notes.txt").is_file()
    await session.close()


async def test_dont_ask_again_for_a_command_covers_that_program_only(project: Path) -> None:
    host = RecordingHost(answer="allow_always")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("run touch one.txt"))
    assert host.requests[0].rule == "Bash(touch:*)"
    await session.prompt(say("run touch two.txt"))
    assert len(host.requests) == 1
    await session.prompt(say("run mkdir made"))
    assert len(host.requests) == 2, "another program still asks"
    assert (project / "two.txt").is_file() and (project / "made").is_dir()
    await session.close()


async def test_a_task_list_is_published_as_a_plan(session: Session, host: RecordingHost) -> None:
    await session.prompt(say("todo"))

    assert len(host.plans) == 3
    assert [item.status for item in host.plans[0]] == ["in_progress", "pending", "pending"]
    assert [item.status for item in host.plans[-1]] == ["completed"] * 3
    assert "1 Python file" in host.text


async def test_a_subagents_calls_belong_to_the_task_call(
    session: Session, host: RecordingHost
) -> None:
    await session.prompt(say("explore"))

    (task,) = host.by_tool("task")
    (child,) = host.by_tool("read")
    assert task.status == "completed"
    assert child.parent_id == task.id
    assert child.status == "completed"
    assert "task_id=" not in (task.text or ""), "bookkeeping for the model is not shown"


async def test_what_a_subagents_call_wrote_is_reported_on_that_call(
    project: Path, host: RecordingHost
) -> None:
    """The client shows a subagent's changes under its calls: each change comes with its call."""
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    steps = [
        {"tool": "write", "args": {"path": "notes.txt", "content": "one\ntwo\n"}},
        {"tool": "read", "args": {"path": "notes.txt"}},
    ]
    asked = {"description": "Take notes", "prompt": "json " + json.dumps(steps)}

    await session.prompt(
        say("json " + json.dumps({"tool": "task", "args": {**asked, "subagent_type": "general"}}))
    )

    (task,) = host.by_tool("task")
    (wrote,) = host.by_tool("write")
    (read,) = host.by_tool("read")
    assert task.status == "completed"
    assert wrote.parent_id == task.id and read.parent_id == task.id, "made one after the other"
    assert [(Path(d.path).name, d.old, d.new) for d in wrote.diffs] == [
        ("notes.txt", None, "one\ntwo\n")
    ]
    assert not read.diffs
    await session.close()


async def test_ask_user_reaches_the_host_and_returns_the_answer(
    session: Session, host: RecordingHost
) -> None:
    await session.prompt(say("ask"))

    ((question,),) = host.questions
    assert question.question.endswith("?")
    assert [o["label"] for o in question.options] == ["pytest", "vitest"]
    assert "pytest" in host.text
    (view,) = host.by_tool("ask_user")
    assert view.summary == "pytest"


async def test_a_host_that_cannot_ask_gets_no_ask_tool(project: Path) -> None:
    host = RecordingHost()
    host.can_ask = False
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "ask_user" not in session.status()["tools"]
    await session.close()


async def test_a_failing_model_ends_the_turn_with_an_error(
    session: Session, host: RecordingHost
) -> None:
    result = await session.prompt(say("crash"))

    assert result.stop_reason == "end_turn"
    assert result.error == "the demo model was asked to fail"
    assert ("error", "The turn failed", "the demo model was asked to fail") in host.notices
    again = await session.prompt(say("hello"))
    assert again.error is None, "the session survives a failed turn"


async def test_cancel_stops_a_running_command_quickly(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    turn = asyncio.create_task(session.prompt(say("slow")))
    while not any(v.status == "in_progress" and v.tool == "bash" for v in host.tools.values()):
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.3)  # the command is running now

    started = time.monotonic()
    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    assert result.stop_reason == "cancelled"
    assert time.monotonic() - started < 4
    (view,) = host.by_tool("bash")
    assert view.status == "failed"
    assert view.summary.startswith("Interrupted"), "stopped by the person, not a failure"
    assert "finished" not in (view.text or ""), "the command must not have run to its end"
    again = await session.prompt(say("hello"))
    assert again.stop_reason == "end_turn", "the session is usable after a cancel"
    await session.close()


async def test_the_turn_after_an_interrupt_is_told_about_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[list[str]] = []
    real = prompt_mod.turn_prompt

    def recording(text: str, *, attachments: list[str], notes: list[str]) -> str:
        told.append(list(notes))
        return real(text, attachments=attachments, notes=notes)

    monkeypatch.setattr(prompt_mod, "turn_prompt", recording)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    turn = asyncio.create_task(session.prompt(say("slow")))
    while not any(v.status == "in_progress" and v.tool == "bash" for v in host.tools.values()):
        await asyncio.sleep(0.02)
    session.cancel()
    await asyncio.wait_for(turn, 10)

    await session.prompt(say("hello"))
    await session.prompt(say("hello again"))

    assert told[0] == []
    assert len(told[1]) == 1 and told[1][0].startswith("The user interrupted your previous turn")
    assert told[2] == [], "said once, not on every turn after"
    await session.close()


def test_the_interrupt_note_repeats_the_reply_that_was_cut() -> None:
    assert "began" not in prompt_mod.interrupted_note("  ")
    note = prompt_mod.interrupted_note("Half a reply")
    assert note.endswith("began:\nHalf a reply")
    long = prompt_mod.interrupted_note("x" * 5000)
    assert long.endswith("x…") and len(long) < 2400


async def test_cancel_while_a_permission_is_pending_refuses_it(project: Path) -> None:
    host = RecordingHost()
    host.gate = asyncio.Event()  # never released: the person is looking at the prompt
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    turn = asyncio.create_task(session.prompt(say("write notes.txt")))
    while not host.requests:
        await asyncio.sleep(0.02)

    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    assert result.stop_reason == "cancelled"
    assert not (project / "notes.txt").exists()
    await session.close()


async def test_a_stop_at_the_start_of_a_turn_ends_it_and_the_session_goes_on(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    real = session._mark_turn
    reached = asyncio.Event()

    async def slow_mark(number: int, text: str) -> None:
        # Writing the start of a turn takes a moment in a long session.
        reached.set()
        await asyncio.sleep(30)
        await real(number, text)

    monkeypatch.setattr(session, "_mark_turn", slow_mark)
    turn = asyncio.create_task(session.prompt(say("hello")))
    await asyncio.wait_for(reached.wait(), 10)

    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    # The turn ended as stopped: the request was not cancelled under the client.
    assert result.stop_reason == "cancelled"
    monkeypatch.setattr(session, "_mark_turn", real)
    again = await session.prompt(say("hello"))
    assert again.stop_reason == "end_turn", "no turn was left marked as running"
    await session.close()


async def test_the_cut_of_a_stop_does_not_reach_the_work_after_the_turn(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_mod.turns, "STOP_GRACE_SECONDS", 0.3)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    real = session._settle
    settled: list[int] = []

    async def slow_settle(turn: Any) -> None:
        # Closing a turn outlasts the grace period of the stop that ended it.
        await asyncio.sleep(0.8)
        await real(turn)
        settled.append(turn.number)

    monkeypatch.setattr(session, "_settle", slow_settle)
    turn = asyncio.create_task(session.prompt(say("slow")))
    while not any(v.status == "in_progress" and v.tool == "bash" for v in host.tools.values()):
        await asyncio.sleep(0.02)

    session.cancel()
    result = await asyncio.wait_for(turn, 10)

    assert result.stop_reason == "cancelled"
    assert settled == [1], "the turn was closed in full"
    await session.close()


async def test_the_cut_of_a_stop_does_not_reach_the_next_turn(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_mod.turns, "STOP_GRACE_SECONDS", 0.4)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    real = session._mark_turn

    async def slow_mark(number: int, text: str) -> None:
        if number > 1:
            await asyncio.sleep(0.8)  # the next turn starts while the stop's timer runs
        await real(number, text)

    monkeypatch.setattr(session, "_mark_turn", slow_mark)

    async def one_after_the_other() -> tuple[TurnResult, TurnResult]:
        # One task sends both, as a script does: the message that waited goes at once.
        stopped = await session.prompt(say("slow"))
        return stopped, await session.prompt(say("hello"))

    both = asyncio.create_task(one_after_the_other())
    while not any(v.status == "in_progress" and v.tool == "bash" for v in host.tools.values()):
        await asyncio.sleep(0.02)
    session.cancel()
    stopped, following = await asyncio.wait_for(both, 15)

    assert stopped.stop_reason == "cancelled"
    assert following.stop_reason == "end_turn", "the stop was for the turn before"
    await session.close()


async def test_a_turn_that_fails_as_it_starts_is_a_failed_turn_and_not_a_stuck_one(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    real = session._record_start

    async def broken(*args: Any) -> None:
        raise OSError("the disk is full")

    monkeypatch.setattr(session, "_record_start", broken)
    failed = await session.prompt(say("hello"))
    assert failed.error and "the disk is full" in failed.error

    monkeypatch.setattr(session, "_record_start", real)
    again = await session.prompt(say("hello"))
    assert again.stop_reason == "end_turn" and again.error is None
    await session.close()


async def test_plan_mode_refuses_changes_and_approval_leaves_it(project: Path) -> None:
    host = RecordingHost(answer="plan_default")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    await session.prompt(say("write the plan"))

    (request, change) = host.requests
    assert request.view.tool == "exit_plan_mode"
    assert request.view.kind == "switch_mode"
    assert "## Plan" in (request.view.text or "")
    assert [o.id for o in request.options] == ["plan_accept_edits", "plan_default", "plan_keep"]
    assert session.mode == "default"
    assert host.modes == ["default"]
    assert change.view.tool == "write", "after approval the change asks like any other"
    await session.close()


async def test_plan_mode_refuses_a_write_before_approval(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    await session.prompt(say('json {"tool": "write", "args": {"path": "x.txt", "content": "x"}}'))

    assert host.requests == [], "plan mode refuses without asking"
    assert not (project / "x.txt").exists()
    (view,) = host.by_tool("write")
    assert view.status == "failed" and view.summary == "Plan mode"
    await session.close()


async def test_a_session_is_saved_listed_and_replayed(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("read README.md"))
    await session.prompt(say("todo"))
    session_id = session.id
    await session.close()

    (meta,) = list_sessions(project)
    assert meta.session_id == session_id
    assert meta.title == "read README.md"
    assert meta.turns == 2

    again = RecordingHost()
    reopened = await Session.open(store=SessionStore(project.resolve(), session_id), host=again)
    await reopened.replay()

    assert again.user == ["read README.md", "todo"]
    assert "3 lines" in again.text
    assert [v.title for v in again.by_tool("read")] == ["Read(README.md)"]
    assert again.plans, "the task list comes back"
    assert reopened.tokens.total == session.tokens.total

    # The model's own memory came back too: it is the same conversation.
    await reopened.prompt(say("hello"))
    state = await reopened.agent.get_state(session_id)
    prompts = [m.content for m in state.messages if m.role.value == "user"]
    assert prompts[0].startswith("read README.md") and prompts[-1] == "hello"
    await reopened.close()


async def test_an_empty_session_is_not_offered_for_resume(session: Session, project: Path) -> None:
    assert list_sessions(project) == []


async def test_a_mentioned_file_is_attached_and_marked_as_read(
    session: Session, host: RecordingHost, project: Path
) -> None:
    await session.prompt(
        [
            {"type": "text", "text": "echo look at"},
            {"type": "file", "path": str(project / "src" / "calc.py"), "name": "src/calc.py"},
        ]
    )

    state = await session.agent.get_state(session.id)
    prompt = next(m.content for m in state.messages if m.role.value == "user")
    assert prompt.startswith("echo look at @src/calc.py")
    assert '<attached-file path="src/calc.py">' in prompt
    assert "def add(a, b):" in prompt


async def test_the_users_own_shell_command_is_told_to_the_agent(
    session: Session, host: RecordingHost
) -> None:
    result = await session.shell("echo from-the-user")
    assert result == {"exitCode": 0, "output": "from-the-user\n", "timedOut": False}

    await session.prompt(say("hello"))
    state = await session.agent.get_state(session.id)
    prompt = next(m.content for m in state.messages if m.role.value == "user")
    assert "$ echo from-the-user" in prompt and "from-the-user" in prompt
    assert "<system-reminder>" in prompt


async def test_file_search_ranks_the_name_match_first(session: Session, project: Path) -> None:
    (project / "docs").mkdir()
    (project / "docs" / "calculus.md").write_text("x")
    assert session.files("calc")[:2] == ["src/calc.py", "docs/calculus.md"]
    assert session.files("rdme") == ["README.md"]
    assert session.files("zzz") == []


async def test_an_unknown_slash_command_is_reported_not_sent(
    session: Session, host: RecordingHost
) -> None:
    result = await session.prompt(say("/nope please"))
    assert result.stop_reason == "end_turn"
    assert host.notices[-1][1] == "Unknown command /nope"
    assert host.texts == {}


async def test_a_project_command_expands_with_its_arguments(project: Path) -> None:
    commands = project / ".locus" / "commands"
    commands.mkdir(parents=True)
    (commands / "shout.md").write_text(
        "---\ndescription: Say it loudly\nargument-hint: [words]\n---\necho LOUD $ARGUMENTS\n"
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.announce()

    assert "shout" in host.command_names and {"init", "review", "compact"} <= set(
        host.command_names
    )
    await session.prompt(say("/shout hello there"))
    assert host.text == "LOUD hello there"
    await session.close()


def sent_to_the_model(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every prompt the model is sent from now on; it answers ``ok`` to each."""
    from locus.testing import text

    from locus_code.engine.demo_model import DemoModel

    sent: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent.append(prompt)
        return text("ok")

    monkeypatch.setattr(DemoModel, "_script", script)
    return sent


async def test_init_asks_for_an_instructions_file_written_from_the_repository(
    session: Session, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = sent_to_the_model(monkeypatch)

    await session.prompt(say("/init keep it under a page"))

    (prompt,) = sent
    assert prompt.startswith("Analyze this codebase and write an AGENTS.md file at the workspace")
    assert "how to build, lint, type-check and test it" in prompt
    assert "If AGENTS.md already exists, improve it in place" in prompt
    assert prompt.endswith("keep it under a page") and "$ARGUMENTS" not in prompt
    typed = [e.get("text") for e in session.store.transcript() if e.get("kind") == "user"]
    assert typed == ["/init keep it under a page"], "the record keeps what the person typed"
    assert host.text == "ok"


async def test_swarm_makes_the_agent_the_lead_of_subagents_on_the_goal(
    session: Session, host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = sent_to_the_model(monkeypatch)

    await session.prompt(say("/swarm add type hints to every module"))

    (prompt,) = sent
    assert prompt.startswith("Work on the goal below as the lead of a team of subagents.")
    assert "Start one subagent per part, all in one step (several task calls together)" in prompt
    assert "No two subagents may change the same file." in prompt
    assert prompt.endswith("Goal: add type hints to every module")
    assert "task" in session.agent.model.offered_tools[-1], "the tool the prompt tells it to use"
    listed = {c.name: c for c in session.command_infos()}
    assert listed["swarm"].hint == "<goal>"


async def test_switching_the_model_keeps_the_conversation(
    session: Session, host: RecordingHost
) -> None:
    await session.prompt(say("echo first"))
    await session.set_model("demo:other")

    assert session.model == "demo:other" and host.models == ["demo:other"]
    await session.prompt(say("echo second"))
    state = await session.agent.get_state(session.id)
    assert [m.content for m in state.messages if m.role.value == "user"] == [
        "echo first",
        "echo second",
    ]


async def test_compact_replaces_old_turns_with_a_summary(
    session: Session, host: RecordingHost
) -> None:
    padding = " lorem ipsum" * 300
    for word in ("one", "two", "three", "four", "five"):
        await session.prompt(say(f"echo {word}{padding}"))
    before = await session.agent.get_state(session.id)

    counts = await session.compact("keep the numbers")

    after = await session.agent.get_state(session.id)
    assert len(after.messages) < len(before.messages)
    assert counts["after"] < counts["before"]
    texts = [m.content or "" for m in after.messages]
    assert any("Context compacted" in t for t in texts), "the summary is in the conversation"
    assert texts[-1].startswith("five lorem"), "the latest turn is kept word for word"
    assert after.messages[0].role.value == "system"

    # The conversation continues on top of the summary.
    result = await session.prompt(say("echo six"))
    assert result.stop_reason == "end_turn" and host.text.endswith("six")


async def test_compacting_a_short_conversation_is_an_answer_not_a_failure(
    session: Session, host: RecordingHost
) -> None:
    result = await session.prompt(say("/compact"))

    assert result.stop_reason == "end_turn"
    assert result.error is None
    assert host.notices[-1][:2] == ("info", "Nothing to compact")
    assert "not enough conversation" in host.notices[-1][2]

    counts = await session.compact()
    assert counts["compacted"] is False
    assert counts["before"] == counts["after"]


def test_models_that_need_the_responses_endpoint_get_it(home: Path, project: Path) -> None:
    settings = load_settings(project)

    for name in ("oci:openai.gpt-5.3-codex", "oci:openai.gpt-5.5-pro", "oci:openai.gpt-6.3-astra"):
        kwargs = models.provider_kwargs(name, settings)
        assert kwargs["transport"] == "responses" and kwargs["store"] is False, name
    for name in ("oci:openai.gpt-4.1", "oci:openai.gpt-5.5", "oci:google.gemini-2.5-flash"):
        assert "transport" not in models.provider_kwargs(name, settings), name
    assert not models.needs_responses("openai:gpt-5.3-codex"), "only OCI has the two endpoints"


def test_a_claude_session_caches_its_prompt_and_leaves_room_to_think(
    home: Path, project: Path
) -> None:
    settings = load_settings(project)
    assert models.provider_kwargs("anthropic:claude-opus-5-5", settings)["prompt_cache"] is True
    assert "prompt_cache" not in models.provider_kwargs("oci:openai.gpt-4.1", settings)

    (home / "settings.json").write_text(
        json.dumps({"providers": {"anthropic": {"prompt_cache": False}}})
    )
    told = models.provider_kwargs("anthropic:claude-opus-5-5", load_settings(project))
    assert told["prompt_cache"] is False, "the settings have the last word"

    # Thinking counts toward a Claude model's reply cap.
    assert models.reply_cap(models.info("anthropic:claude-opus-5-5")) == 64_000
    assert models.reply_cap(models.info("oci:openai.gpt-4.1")) == models.MAX_REPLY_TOKENS
    # A member of the family is known by its name where the SDK has no numbers yet.
    for name in ("anthropic:claude-fable-5-2", "anthropic:claude-haiku-5-5"):
        details = models.info(name)
        assert details.context_window == 1_000_000 and models.reply_cap(details) == 64_000, name
    assert models.detect_default.__doc__ and models.PROVIDER_DEFAULTS["anthropic"].endswith(
        "claude-opus-5-5"
    )


def test_a_cached_prompt_counts_in_full_whichever_way_the_provider_reports_it() -> None:
    # Claude reports what it read from and wrote to the cache next to the rest.
    claude = _tokens(
        {
            "prompt_tokens": 14,
            "completion_tokens": 100,
            "cache_creation_input_tokens": 900,
            "cache_read_input_tokens": 9_000,
        }
    )
    assert (claude.input, claude.output, claude.cached) == (9_914, 100, 9_000)

    # OpenAI-style usage has the cached part inside the prompt.
    openai = _tokens({"prompt_tokens": 10_000, "completion_tokens": 100, "cached_tokens": 9_000})
    assert (openai.input, openai.output, openai.cached) == (10_000, 100, 9_000)


async def test_commands_do_not_inherit_the_model_credentials(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("TEAM_SETTING", "kept")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    seen = await asyncio.to_thread(
        session.backend.run, "echo [${ANTHROPIC_API_KEY}] [${TEAM_SETTING}]", timeout=20
    )

    assert b"[] [kept]" in seen.output
    await session.close()
