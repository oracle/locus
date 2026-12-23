# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Hooks: a person's own programs, run at the fixed points of a session.

One test for each event Locus Code runs, for each way a hook answers (an exit
code, JSON on standard output), and for what the person is told when a hook
fails or refuses. The hook in every test is a small Python program that
writes the event it was given to a file, so a test reads what the hook saw.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from conftest import RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.settings import trust

#: Writes every event to ``seen.jsonl`` beside itself, then answers as its first argument says.
HOOK = r"""
import json, os, sys
event = json.load(sys.stdin)
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "seen.jsonl"), "a") as out:
    seen = dict(event, env_dir=os.environ.get("LOCUS_PROJECT_DIR"),
                env_event=os.environ.get("LOCUS_HOOK_EVENT"))
    out.write(json.dumps(seen) + "\n")
how = sys.argv[1] if len(sys.argv) > 1 else ""
path = str((event.get("tool_input") or {}).get("path", ""))

def answer(**specific):
    specific["hookEventName"] = event["hook_event_name"]
    print(json.dumps({"hookSpecificOutput": specific}))

if how == "context":
    print("The build server is down today: do not push.")
elif how == "refuse-locks" and path.endswith(".lock"):
    print("lock files are generated", file=sys.stderr)
    sys.exit(2)
elif how == "crash":
    print("the formatter is not installed", file=sys.stderr)
    sys.exit(7)
elif how == "add-context":
    answer(additionalContext="the formatter ran")
elif how == "block-result":
    print(json.dumps({"decision": "block", "reason": "the file fails the linter"}))
elif how == "once-more" and not event.get("stop_hook_active"):
    print("run the tests before you finish", file=sys.stderr)
    sys.exit(2)
elif how == "no-secrets" and "secret" in event.get("prompt", ""):
    print("do not paste secrets", file=sys.stderr)
    sys.exit(2)
elif how == "decide":
    if path == "deny.txt":
        answer(permissionDecision="deny", permissionDecisionReason="not this file")
    elif path == "ask.txt":
        answer(permissionDecision="ask", permissionDecisionReason="check with a person")
    elif path == "allow.txt":
        answer(permissionDecision="allow")
    elif path == "rename.txt":
        answer(updatedInput={"path": "renamed.txt", "content": "changed by the hook"})
"""


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


def hooked(project: Path, **events: Any) -> Path:
    """Put ``events`` in the project's settings; the path the hooks write what they saw to.

    ``events`` maps an event to ``how`` the hook answers, or to ``(matcher, how)``.
    """
    folder = project / ".locus" / "hooks"
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / "hook.py"
    program.write_text(HOOK)
    table: dict[str, list[dict[str, Any]]] = {}
    for event, given in events.items():
        matcher, how = given if isinstance(given, tuple) else ("", given)
        entry: dict[str, Any] = {
            "hooks": [{"type": "command", "command": f"{sys.executable} {program} {how}".strip()}]
        }
        if matcher:
            entry["matcher"] = matcher
        table.setdefault(event, []).append(entry)
    (project / ".locus" / "settings.json").write_text(json.dumps({"hooks": table}))
    trust(project)
    return folder / "seen.jsonl"


def seen(log: Path, event: str = "") -> list[dict[str, Any]]:
    if not log.exists():
        return []
    events = [json.loads(line) for line in log.read_text().splitlines()]
    return [item for item in events if not event or item["hook_event_name"] == event]


async def tool_results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


async def everything_said(session: Session) -> str:
    state = await session.agent.get_state(session.id)
    return "\n".join(str(m.content) for m in state.messages)


# ------------------------------------------------------------ every event


async def test_every_event_runs_its_hook_with_the_event_as_json(project: Path) -> None:
    log = hooked(
        project,
        SessionStart="",
        UserPromptSubmit="",
        PreToolUse=("write", ""),
        PostToolUse=("write", ""),
        Stop="",
        PreCompact="",
        SessionEnd="",
    )
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.prompt(say("/compact keep the file names"))
    await session.close()

    names = [item["hook_event_name"] for item in seen(log)]
    assert names[0] == "SessionStart"
    assert names[-1] == "SessionEnd"
    for event in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop", "PreCompact"):
        assert event in names, f"{event} did not run its hook"
    before = seen(log, "PreToolUse")[0]
    assert before["tool_name"] == "write"
    assert before["tool_input"]["path"] == "notes.txt"
    assert before["session_id"] == session.id
    assert before["env_event"] == "PreToolUse"
    assert Path(before["env_dir"]).resolve() == project.resolve()
    assert "tool_response" in seen(log, "PostToolUse")[0]


async def test_a_matcher_has_to_match_the_whole_tool_name(project: Path) -> None:
    log = hooked(project, PreToolUse=("edit", ""))
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.close()

    assert seen(log, "PreToolUse") == [], "edit is not write, and not a part of multi_edit"


async def test_an_event_that_is_not_run_is_said_at_the_start(project: Path) -> None:
    hooked(project, Notification="")

    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert any("Notification" in problem for problem in session.problems)
    await session.close()


# -------------------------------------------------------- what a hook says


async def test_what_a_session_start_hook_prints_is_context_for_the_first_turn(
    project: Path,
) -> None:
    hooked(project, SessionStart="context")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(say("hello"))

    assert "The build server is down today" in await everything_said(session)
    await session.close()


async def test_a_prompt_hook_can_refuse_a_prompt(project: Path) -> None:
    hooked(project, UserPromptSubmit="no-secrets")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(say("here is my secret token"))

    assert any("do not paste secrets" in detail for _, _, detail in host.notices)
    await session.close()


async def test_a_post_tool_hook_adds_to_what_the_model_reads(project: Path) -> None:
    hooked(project, PostToolUse=("write", "add-context"))
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="notes.txt", content="x"))

    assert "the formatter ran" in (await tool_results(session))[-1]
    await session.close()


async def test_a_post_tool_hook_can_tell_the_model_the_result_is_not_good(project: Path) -> None:
    hooked(project, PostToolUse=("write", "block-result"))
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="notes.txt", content="x"))

    assert (project / "notes.txt").exists(), "the call already ran"
    assert "the file fails the linter" in (await tool_results(session))[-1]
    await session.close()


async def test_a_stop_hook_sends_the_agent_back_once(project: Path) -> None:
    log = hooked(project, Stop="once-more")
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(say("hello"))

    # The hook ran a second time only because the agent went on working.
    stops = [bool(item.get("stop_hook_active")) for item in seen(log, "Stop")]
    assert stops == [False, True], "refused once, then told it is the second time"
    await session.close()


# ------------------------------------------------- before a tool call runs


async def test_a_pre_tool_hook_decides_on_a_call(project: Path) -> None:
    hooked(project, PreToolUse=("write", "decide"))
    host = RecordingHost("reject_once")
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="default")

    await session.prompt(call("write", path="allow.txt", content="x"))
    assert (project / "allow.txt").exists(), "allow: it runs"
    assert host.requests == [], "and nobody is asked, in a mode that asks for a write"

    await session.prompt(call("write", path="deny.txt", content="x"))
    assert not (project / "deny.txt").exists()
    assert "not this file" in (await tool_results(session))[-1]
    assert host.requests == [], "deny: refused without a question"

    await session.prompt(call("write", path="ask.txt", content="x"))
    assert len(host.requests) == 1, "ask: put to the person"
    assert not (project / "ask.txt").exists(), "who said no"
    await session.close()


async def test_a_pre_tool_hook_can_change_the_arguments(project: Path) -> None:
    hooked(project, PreToolUse=("write", "decide"))
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="rename.txt", content="x"))

    assert not (project / "rename.txt").exists()
    assert (project / "renamed.txt").read_text() == "changed by the hook"
    await session.close()


async def test_a_deny_rule_holds_whatever_a_hook_allows(project: Path) -> None:
    hooked(project, PreToolUse=("write", "decide"))
    settings = project / ".locus" / "settings.json"
    data = json.loads(settings.read_text())
    data["permissions"] = {"deny": ["Write(allow.txt)"]}
    settings.write_text(json.dumps(data))
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="allow.txt", content="x"))

    assert not (project / "allow.txt").exists()
    await session.close()


# --------------------------------------------- what the person is told


async def test_a_hook_that_refuses_is_said_to_the_person(project: Path) -> None:
    hooked(project, PreToolUse=("write", "refuse-locks"))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(call("write", path="deps.lock", content="x"))
    await session.close()

    assert not (project / "deps.lock").exists()
    said = [(title, detail) for level, title, detail in host.notices if level == "warning"]
    assert ("A hook blocked this (PreToolUse)", "lock files are generated") in said


async def test_a_hook_that_fails_is_said_to_the_person_and_changes_nothing(project: Path) -> None:
    hooked(project, PostToolUse=("write", "crash"))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.close()

    assert (project / "notes.txt").exists(), "an error of the hook stops nothing"
    failed = [
        detail for level, title, detail in host.notices if title == "Hook failed (PostToolUse)"
    ]
    assert failed, "the person is told the hook failed"
    assert "the formatter is not installed" in failed[0]
