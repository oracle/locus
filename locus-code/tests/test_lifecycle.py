# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session's life: opened twice, opened damaged, its hooks, its end."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC, RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.store import SessionStore, list_sessions

HOLD = (
    "import sys, time; sys.path.insert(0, sys.argv[1]);"
    "from pathlib import Path; from locus_code.engine.store import SessionStore;"
    "store = SessionStore(Path(sys.argv[2]), sys.argv[3]); print(store.claim(), flush=True);"
    "time.sleep(60)"
)


def project_settings(project: Path, *, trusted: bool = True, **data: Any) -> None:
    (project / ".locus").mkdir(exist_ok=True)
    (project / ".locus" / "settings.json").write_text(json.dumps(data))
    if trusted:
        trust(project)


async def saved(project: Path, *prompts: str) -> SessionStore:
    """A session with these turns, closed."""
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    for prompt in prompts:
        await session.prompt(say(prompt))
    await session.close()
    return SessionStore(project.resolve(), session.id)


async def reopened(store: SessionStore) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.open(store=store, host=host)
    await session.replay()
    await session.announce()
    return session, host


def titles(host: RecordingHost) -> list[str]:
    return [title for _, title, _ in host.notices]


# ------------------------------------------------------- open in two places --


async def test_a_session_open_in_another_process_is_said_so(project: Path) -> None:
    store = await saved(project, "echo one")
    other = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(SRC), str(project.resolve()), store.session_id],
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ.copy(),
    )
    try:
        assert other.stdout is not None and other.stdout.readline().strip() == "None"

        session, host = await reopened(store)

        (notice,) = [n for n in host.notices if n[1].startswith("This session is open in another")]
        assert notice[0] == "warning" and f"process {other.pid}" in notice[2]
        # It is told, not stopped: the conversation still works here.
        result = await session.prompt(say("echo two"))
        assert result.stop_reason == "end_turn" and result.error is None
        await session.close()
    finally:
        other.kill()
        other.wait()

    # The mark goes with the process that held it: nothing is left to clean up.
    session, host = await reopened(store)
    assert not [t for t in titles(host) if t.startswith("This session is open")]
    await session.close()


async def test_closing_a_session_lets_another_process_open_it_quietly(project: Path) -> None:
    store = await saved(project, "echo one")
    session, _ = await reopened(store)
    probe = [sys.executable, "-c", HOLD.replace("time.sleep(60)", "pass")]
    args = [str(SRC), str(project.resolve()), store.session_id]

    held = subprocess.run([*probe, *args], capture_output=True, text=True, check=True)
    assert held.stdout.strip() == str(os.getpid()), "while it is open here, another process is told"

    await session.close()
    free = subprocess.run([*probe, *args], capture_output=True, text=True, check=True)
    assert free.stdout.strip() == "None"


# --------------------------------------------------------- opened damaged --


async def test_a_session_whose_saved_state_is_gone_says_the_model_forgot(project: Path) -> None:
    store = await saved(project, "echo remember this", "echo and this")
    shutil.rmtree(store.checkpoints_dir)

    session, host = await reopened(store)

    assert host.user == ["echo remember this", "echo and this"], "the record is still shown"
    (notice,) = [n for n in host.notices if n[1] == "The model no longer has this conversation"]
    assert notice[0] == "warning" and "record only" in notice[2]
    # Said once for this opening.
    await session.announce()
    assert titles(host).count("The model no longer has this conversation") == 1
    result = await session.prompt(say("echo fresh start"))
    assert result.error is None
    await session.close()


async def test_a_healthy_session_opens_without_warnings(project: Path) -> None:
    store = await saved(project, "echo one")

    session, host = await reopened(store)

    assert host.notices == []
    await session.close()


@pytest.mark.parametrize("damage", ["bytes", "directory"])
async def test_an_audit_log_that_cannot_be_read_is_kept_aside_and_does_not_verify(
    project: Path, damage: str
) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    await session.prompt(say("run true"))
    assert session.audit()["verified"] is True and session.audit()["records"]
    await session.close()
    store = SessionStore(project.resolve(), session.id)
    if damage == "bytes":
        with store.audit_path.open("ab") as handle:
            handle.write(b"\xff\xfe not text\n")
    else:
        store.audit_path.unlink()
        store.audit_path.mkdir()

    again, _ = await reopened(store)

    (problem,) = [p for p in again.problems if p.startswith("The audit log could not be read")]
    assert "audit.damaged-1.jsonl" in problem and "no longer verify" in problem
    assert (store.dir / "audit.damaged-1.jsonl").exists(), "the damaged log is kept"
    report = again.audit()
    assert report["verified"] is False and report["damaged"] == ["audit.damaged-1.jsonl"]
    # Decisions are recorded again from here.
    await again.set_mode("auto")
    await again.prompt(say("run true"))
    assert again.audit()["records"] and again.audit()["verified"] is False
    await again.close()


async def test_a_transcript_with_lines_of_any_shape_still_replays(project: Path) -> None:
    store = await saved(project, "read README.md", "todo")
    odd = [
        {"kind": "tool", "view": 5},
        {"kind": "tool", "view": {"id": "x", "tool": "read", "diffs": [1, "two"]}},
        {"kind": "plan", "items": [1, "two", {"content": "kept", "status": "pending"}]},
        {"kind": "plan", "items": "not a list"},
        {"kind": "user", "text": 7},
        {"kind": "notice"},
        {"kind": 3},
    ]
    with store.transcript_path.open("a", encoding="utf-8") as handle:
        for entry in odd:
            handle.write(json.dumps(entry) + "\n")

    session, host = await reopened(store)

    assert host.user[:2] == ["read README.md", "todo"] and "7" in host.user
    assert [item.content for item in host.plans[-2]] == ["kept"]
    await session.close()


# ------------------------------------------------------------------ hooks --


async def test_the_session_hooks_fire_at_its_start_its_stop_its_compaction_and_its_end(
    project: Path,
) -> None:
    log = project / "hooks.log"
    record = project / "record.py"
    record.write_text(
        "import json, sys\n"
        "event = json.load(sys.stdin)\n"
        "name = event.get('hook_event_name')\n"
        f"open({str(log)!r}, 'a').write(name + ' ' + str(event.get('source') or "
        "event.get('trigger') or event.get('reason') or '') + '\\n')\n"
        "if name == 'SessionStart':\n"
        "    print('the release branch is frozen until Friday')\n"
    )
    run = {"hooks": [{"type": "command", "command": f"{sys.executable} {record}"}]}
    project_settings(
        project,
        hooks={"SessionStart": [run], "Stop": [run], "PreCompact": [run], "SessionEnd": [run]},
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(say("echo hello"))
    state = await session.agent.get_state(session.id)
    first = next(m.content for m in state.messages if m.role.value == "user")
    assert "the release branch is frozen until Friday" in first, "its context reaches the model"
    for n in range(4):
        await session.prompt(say(f"echo turn {n}"))
    await session.prompt(say("/compact"))
    await session.close()

    fired = log.read_text().split("\n")
    assert fired[0] == "SessionStart startup"
    assert fired.count("Stop ") >= 5, "once for each answer"
    assert "PreCompact manual" in fired
    assert fired[-2] == "SessionEnd exit"

    # Opened again, the start is a resume.
    again = await Session.open(
        store=SessionStore(project.resolve(), session.id), host=RecordingHost()
    )
    await again.close()
    assert "SessionStart resume" in log.read_text()


async def test_a_stop_hook_that_blocks_sends_the_model_back_to_work(project: Path) -> None:
    guard = project / "guard.py"
    guard.write_text(
        "import json, sys\n"
        "event = json.load(sys.stdin)\n"
        "if not event.get('stop_hook_active'):\n"
        "    print(json.dumps({'decision': 'block', 'reason': 'run the checks first'}))\n"
    )
    project_settings(
        project,
        hooks={"Stop": [{"hooks": [{"type": "command", "command": f"{sys.executable} {guard}"}]}]},
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("echo done"))

    assert result.error is None
    asked = session.agent.model.received_messages
    assert len(asked) >= 2, "the model was called again after the hook refused the first answer"
    again = "".join(m.content or "" for m in asked[-1])
    assert "run the checks first" in again
    await session.close()


# -------------------------------------------------------------------- trust --


async def test_trusting_before_anything_was_said_takes_the_folders_model(
    project: Path, home: Path
) -> None:
    (home / "settings.json").write_text(json.dumps({"model": "demo:coder"}))
    project_settings(project, trusted=False, model="demo:from-project")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host)  # nobody named a model
    assert session.model == "demo:coder"

    await session.prompt(say("/trust"))

    assert session.model == "demo:from-project" and host.models == ["demo:from-project"]
    assert "stays on" not in host.notices[-1][2]
    await session.close()


async def test_trusting_keeps_a_model_the_person_named(project: Path) -> None:
    project_settings(project, trusted=False, model="demo:from-project")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/trust"))

    assert session.model == "demo:coder"
    assert "stays on demo:coder" in host.notices[-1][2]
    await session.close()


async def test_trusting_mid_conversation_keeps_its_model(project: Path, home: Path) -> None:
    (home / "settings.json").write_text(json.dumps({"model": "demo:coder"}))
    project_settings(project, trusted=False, model="demo:from-project")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host)
    await session.prompt(say("echo hello"))

    await session.prompt(say("/trust"))

    assert session.model == "demo:coder"
    assert "stays on demo:coder" in host.notices[-1][2]
    await session.close()


# ------------------------------------------------------------------ signals --


@pytest.mark.skipif(
    not (shutil.which("pgrep") and shutil.which("ps")),
    reason="pgrep and ps look for the command that should be gone",
)
@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
async def test_a_signal_ends_the_engine_and_the_command_it_was_running(
    project: Path, home: Path, signum: signal.Signals
) -> None:
    env = {**os.environ, "PYTHONPATH": str(SRC), "LOCUS_CODE_HOME": str(home)}
    engine = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "locus_code.engine",
        "--model",
        "demo:coder",
        "--mode",
        "auto",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
        cwd=project,
    )
    assert engine.stdin is not None and engine.stdout is not None

    async def send(number: int, method: str, params: dict[str, Any]) -> None:
        line = json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        engine.stdin.write(line.encode() + b"\n")
        await engine.stdin.drain()

    async def answer(number: int) -> dict[str, Any]:
        while True:
            message = json.loads(await asyncio.wait_for(engine.stdout.readline(), 30))
            if message.get("id") == number and "method" not in message:
                return message

    try:
        await send(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}})
        await answer(1)
        await send(2, "session/new", {"cwd": str(project), "mcpServers": []})
        session_id = (await answer(2))["result"]["sessionId"]
        marker = project / "started.txt"
        command = f"touch {marker}; sleep 60; touch {project / 'finished.txt'}"
        prompt = "json " + json.dumps({"tool": "bash", "args": {"command": command}})
        await send(
            3,
            "session/prompt",
            {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt}]},
        )
        for _ in range(200):
            if marker.exists():
                break
            await asyncio.sleep(0.05)
        assert marker.exists(), "the command is running"

        engine.send_signal(signum)
        code = await asyncio.wait_for(engine.wait(), 15)

        assert code == 128 + signum
        await asyncio.sleep(0.3)
        running = subprocess.run(["pgrep", "-f", "sleep 60"], capture_output=True, text=True)
        mine = [
            pid
            for pid in running.stdout.split()
            if str(project)
            in subprocess.run(
                ["ps", "-o", "command=", "-p", pid], capture_output=True, text=True
            ).stdout
        ]
        assert mine == [], "nothing the engine started is left running"
        assert not (project / "finished.txt").exists()
    finally:
        if engine.returncode is None:
            engine.kill()
            await engine.wait()


# ---------------------------------------------------------------- in circles --


async def test_a_model_going_round_the_same_calls_is_stopped(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine import prompt as prompt_mod
    from locus_code.engine import session as session_mod
    from locus_code.engine.demo_model import DemoModel

    # Five different reads, round and round: longer than the cycles the SDK looks for.
    rounds = [
        ("ls", {"path": "."}),
        ("ls", {"path": "src"}),
        ("read", {"path": "README.md"}),
        ("read", {"path": "src/calc.py"}),
        ("grep", {"pattern": "def"}),
    ]

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if "circles" not in prompt:
            return text("ok")
        name, arguments = rounds[len(results) % len(rounds)]
        return tool_call(name, call_id=f"round-{len(results)}", arguments=arguments)

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("go in circles"))

    made = len(host.tools)
    assert len(rounds) + session_mod.REPEATS_BEFORE_STOP <= made <= 30, made
    assert result.error is None
    (notice,) = [n for n in host.notices if n[1] == "The model was going in circles"]
    assert notice[0] == "warning" and "repeated earlier ones" in notice[2]

    # The next turn is told why the last one ended.
    await session.prompt(say("carry on"))
    state = await session.agent.get_state(session.id)
    last = [m.content for m in state.messages if m.role.value == "user"][-1]
    assert prompt_mod.LOOPED_NOTE in last
    await session.close()


async def test_reads_that_keep_finding_something_new_are_not_a_circle(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine.demo_model import DemoModel

    for number in range(40):
        (project / f"note{number}.txt").write_text(f"note {number}\n")

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if "read them all" not in prompt or len(results) >= 40:
            return text("done")
        return tool_call(
            "read", call_id=f"r{len(results)}", arguments={"path": f"note{len(results)}.txt"}
        )

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("read them all"))

    assert len(host.by_tool("read")) == 40
    assert not [n for n in host.notices if "circles" in n[1]]
    await session.close()


# ------------------------------------------------------- a plan written as text --


async def test_a_plan_written_as_a_reply_is_sent_back_to_be_presented(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine import prompt as prompt_mod
    from locus_code.engine.demo_model import DemoModel

    calls: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent = "".join(m.content or "" for m in self.received_messages[-1])
        if results:
            return text("Done as planned.")
        if prompt_mod.PLAN_AS_TEXT in sent:
            calls.append("presented")
            return tool_call("exit_plan_mode", call_id="p1", arguments={"plan": "1. add subtract"})
        calls.append("as text")
        return text("Plan:\n\n- add subtract\n\nI am ready to proceed once you approve this plan.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost("plan_default")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    await session.prompt(say("add a subtract function"))

    assert calls == ["as text", "presented"]
    (request,) = host.requests
    assert request.view.tool == "exit_plan_mode", "the person was asked to approve the plan"
    assert session.mode == "default", "and approving it left plan mode"
    await session.close()


async def test_an_approved_plan_that_is_not_started_is_sent_back_to_be_carried_out(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine import prompt as prompt_mod
    from locus_code.engine.demo_model import DemoModel

    calls: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent = "".join(m.content or "" for m in self.received_messages[-1])
        if "carried out" in calls:
            return text("Wrote docs/guide.md.")
        if prompt_mod.PLAN_APPROVED_NOT_STARTED in sent:
            calls.append("carried out")
            return tool_call(
                "write", call_id="w1", arguments={"path": "docs/guide.md", "content": "# Guide\n"}
            )
        if results:
            calls.append("stopped")
            return text("I checked the pages and can now create `docs/guide.md` as requested.")
        calls.append("presented")
        return tool_call("exit_plan_mode", call_id="p1", arguments={"plan": "1. write the guide"})

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost("plan_accept_edits")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    result = await session.prompt(say("write the guide"))

    assert calls == ["presented", "stopped", "carried out"]
    assert (project / "docs" / "guide.md").read_text() == "# Guide\n"
    assert result.text == "Wrote docs/guide.md." and session.mode == "accept-edits"
    await session.close()


async def test_a_reply_that_only_announces_the_work_is_sent_back_to_do_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text, tool_call

    from locus_code.engine import prompt as prompt_mod
    from locus_code.engine.demo_model import DemoModel

    calls: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent = "".join(m.content or "" for m in self.received_messages[-1])
        if results:
            return text("Wrote docs/guide.md.")
        if prompt_mod.PROMISE_NOT_KEPT in sent:
            calls.append("did it")
            return tool_call(
                "write", call_id="w1", arguments={"path": "docs/guide.md", "content": "# Guide\n"}
            )
        calls.append("announced")
        return text("Got it. I\u2019ll create `docs/guide.md` now with that short guide.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    result = await session.prompt(say("write the guide"))

    assert calls == ["announced", "did it"]
    assert (project / "docs" / "guide.md").read_text() == "# Guide\n"
    assert result.text == "Wrote docs/guide.md."
    await session.close()


def test_a_report_or_a_question_is_not_taken_for_a_promise() -> None:
    from locus_code.engine import prompt as prompt_mod

    for promise in (
        "Got it. I\u2019ll create `docs/guide.md` now with that short guide.",
        "Let me check the tests first.",
        "Understood. I will go ahead and update the three files",
        "Now I'll run the build\u2026",
    ):
        assert prompt_mod.promises_work(promise), promise
    for answer in (
        "Wrote docs/guide.md and ran the tests: 12 passed.",
        "The parser is in `src/parse.py:40`.",
        "I'll leave the tests as they are; nothing else needed changing.",
        "Should I go ahead and update the three files?",
        "Done. " + "The change is described below. " * 30 + "I'll add the docs next week.",
        "I can't open that page: it needs a sign-in. Tell me which account to use.",
        "I'll check the logs. They show nothing unusual.",
        "The fix is in. Let me know if you'd like me to add tests.",
        "Done. I'll be happy to add a changelog entry if you want one.",
    ):
        assert not prompt_mod.promises_work(answer), answer


async def test_an_answer_in_plan_mode_that_is_no_plan_is_left_alone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text

    from locus_code.engine.demo_model import DemoModel

    asked: list[int] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        asked.append(1)
        return text("calc.py defines add and mul; the tests use plain asserts.")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="plan")

    result = await session.prompt(say("what is in this project?"))

    assert len(asked) == 1 and host.requests == []
    assert result.text == "calc.py defines add and mul; the tests use plain asserts."
    await session.close()


async def test_outside_plan_mode_a_reply_that_reads_like_a_plan_is_left_alone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus.testing import text

    from locus_code.engine.demo_model import DemoModel

    asked: list[int] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        asked.append(1)
        return text("Plan:\n- step one\n\nShall I proceed?")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(say("how would you do it?"))

    assert len(asked) == 1
    await session.close()


# ------------------------------------------------------------- a rejected sign-in --


def test_a_rejected_sign_in_says_what_to_do(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from locus_code.engine import models
    from locus_code.engine.settings import load_settings

    settings = load_settings(project)
    expired = "Error code: 401 - {'code': '401', 'message': 'Authentication failed.'}"

    oci = models.sign_in_hint("oci:openai.gpt-4.1", expired, settings)
    assert "session has expired" in oci and "/login oci" in oci
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key-0000")
    assert "ANTHROPIC_API_KEY" in models.sign_in_hint(
        "anthropic:claude-opus-5-5", expired, settings
    )
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert "/login anthropic" in models.sign_in_hint("anthropic:claude-opus-5-5", expired, settings)
    assert models.sign_in_hint("oci:openai.gpt-4.1", "429 Too Many Requests", settings) == ""
    assert models.sign_in_hint("demo:coder", expired, settings) == ""


# ------------------------------------------------- renamed, and forked --


async def test_a_session_is_listed_under_the_title_it_was_given(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("echo first words"))

    result = await session.prompt(say("/rename   the  parser   rewrite "))

    assert result.stop_reason == "end_turn" and result.error is None
    assert host.titles[-1] == "the parser rewrite"
    assert session.meta.turns == 1, "naming a session is not a turn of the conversation"
    # With nothing after it, it says the title and changes nothing.
    await session.prompt(say("/rename"))
    (asked,) = [n for n in host.notices if n[1] == "Name the session"]
    assert "the parser rewrite" in asked[2]
    # A later turn does not put the first words back.
    await session.prompt(say("echo more"))
    await session.close()
    (meta,) = list_sessions(project.resolve())
    assert meta.title == "the parser rewrite"


async def test_a_fork_is_a_second_session_that_remembers_the_first(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("echo one"))
    await session.prompt(say("run echo two"))
    assert session.audit()["records"], "a command was allowed, and that is on record"

    result = await session.prompt(say("/fork try the other design"))

    assert result.error is None
    (notice,) = [n for n in host.notices if n[1] == "Forked"]
    listed = {meta.session_id: meta for meta in list_sessions(project.resolve())}
    assert set(listed) > {session.id} and len(listed) == 2
    (copy_id,) = set(listed) - {session.id}
    assert copy_id in notice[2] and listed[copy_id].title == "try the other design"
    assert listed[copy_id].turns == 2

    # The first session goes on, and what it says next is not in the copy.
    await session.prompt(say("echo three"))
    await session.close()

    copy, seen = await reopened(SessionStore(project.resolve(), copy_id))
    assert seen.user == ["echo one", "run echo two"]
    assert seen.by_tool("bash"), "the copy shows the command the first session ran"
    assert not [t for t in titles(seen) if t.startswith("The model no longer has")]
    state = await copy.agent.get_state(copy_id)
    said = [m.content for m in state.messages if m.role == "user"]
    assert len(said) == 2 and "run echo two" in said[1], "the model's copy came along, and only it"
    assert copy.audit()["records"] == [], "what was decided stays with the first session"
    further = await copy.prompt(say("echo four"))
    assert further.error is None
    await copy.close()

    first, shown = await reopened(SessionStore(project.resolve(), session.id))
    assert shown.user == ["echo one", "run echo two", "echo three"]
    assert first.audit()["records"] and first.audit()["verified"] is True
    await first.close()


async def test_a_fork_with_no_title_is_named_after_its_session(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt(say("echo one"))

    made = await session.fork()

    assert made.title == "echo one (fork)" and made.session_id != session.id
    await session.close()


async def test_there_is_nothing_to_fork_before_the_conversation_starts(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/fork"))

    assert "Nothing to fork yet" in titles(host)
    assert [meta.session_id for meta in list_sessions(project.resolve())] in ([], [session.id])
    await session.close()


# ------------------------------------------------------ cannot be saved --


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs file permissions")
async def test_a_session_that_cannot_be_saved_says_so_once(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("echo one"))
    assert "This session is not being saved" not in titles(host)
    session.store.dir.chmod(0o500)
    session.store.meta_path.chmod(0o400)
    session.store.transcript_path.chmod(0o400)
    try:
        first = await session.prompt(say("echo two"))
        second = await session.prompt(say("echo three"))
    finally:
        session.store.dir.chmod(0o700)
        session.store.meta_path.chmod(0o600)
        session.store.transcript_path.chmod(0o600)

    assert first.error is None and second.error is None, "the conversation goes on"
    assert titles(host).count("This session is not being saved") == 1
    await session.close()


async def test_a_turn_whose_state_cannot_be_saved_says_what_that_means(project: Path) -> None:
    store = await saved(project, "echo one")
    shutil.rmtree(store.checkpoints_dir)
    store.checkpoints_dir.write_text("not a folder")

    session, host = await reopened(store)
    result = await session.prompt(say("echo two"))

    assert "The turn failed" in titles(host)
    assert result.error is not None
    assert result.error.startswith("The conversation could not be saved")
    assert str(store.dir) in result.error
    await session.close()
