# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine as a process, spoken to in raw protocol lines.

These tests are the contract in ``docs/code/protocol.md``, checked against the real
``python -m locus_code.engine`` over its standard input and output.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from conftest import Wire, WireError


async def new_session(wire: Wire, project: Path, **meta: str) -> dict:
    params: dict = {"cwd": str(project), "mcpServers": []}
    if meta:
        params["_meta"] = {"locus": meta}
    return await wire.request("session/new", params)


async def test_handshake_declares_what_the_engine_can_do(wire: Wire) -> None:
    result = await wire.initialize()

    assert result["protocolVersion"] == 1
    assert result["agentInfo"]["name"] == "locus-code"
    capabilities = result["agentCapabilities"]
    assert capabilities["loadSession"] is True
    assert capabilities["promptCapabilities"] == {"image": True, "embeddedContext": True}
    assert set(capabilities["sessionCapabilities"]) == {"list", "resume", "close"}
    assert set(capabilities["_meta"]["locus"]) == {"engine", "sdk"}


async def test_new_session_describes_modes_model_and_status(wire: Wire, project: Path) -> None:
    await wire.initialize()
    result = await new_session(wire, project)

    assert len(result["sessionId"]) == 32
    assert result["modes"]["currentModeId"] == "default"
    assert [m["id"] for m in result["modes"]["availableModes"]] == [
        "default",
        "accept-edits",
        "plan",
        "auto",
    ]
    option, suggestions = result["configOptions"]
    assert (option["id"], option["category"], option["type"]) == ("model", "model", "select")
    assert option["currentValue"] == "demo:coder"
    # Off until the person chooses the model that guesses the next message.
    assert (suggestions["id"], suggestions["currentValue"]) == ("suggestions", "off")
    status = result["_meta"]["locus"]
    assert status["model"] == "demo:coder" and status["mode"] == "default"
    assert status["cwd"] == str(project.resolve())
    assert {"read", "bash", "task", "ask_user"} <= set(status["tools"])

    await wire.until(lambda: bool(wire.of("available_commands_update")))
    names = [c["name"] for c in wire.of("available_commands_update")[0]["availableCommands"]]
    assert names == [
        "artifacts",
        "autofix-pr",
        "budget",
        "compact",
        "effort",
        "export",
        "fork",
        "goal",
        "init",
        "learn",
        "locus",
        "login",
        "logout",
        "mcp",
        "memory",
        "remember",
        "rename",
        "review",
        "rewind",
        "sandbox",
        "skills",
        "suggest",
        "swarm",
        "tasks",
        "team",
        "workflow",
    ]


async def test_a_turn_streams_chunks_and_answers_with_usage(wire: Wire, project: Path) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    result = await wire.prompt(session_id, "hello")

    assert result["stopReason"] == "end_turn"
    usage = result["usage"]
    assert usage["totalTokens"] == usage["inputTokens"] + usage["outputTokens"] > 0
    chunks = wire.of("agent_message_chunk")
    assert len(chunks) > 5, "the answer arrives in pieces"
    assert len({c["messageId"] for c in chunks}) == 1
    assert "offline demo model" in wire.said()
    last = wire.of("usage_update")[-1]
    assert last["used"] > 0 and last["size"] == 200_000
    assert last["_meta"]["locus"]["tokens"]["total"] == usage["totalTokens"]
    assert wire.of("session_info_update")[-1]["title"] == "hello"


async def test_a_change_asks_first_and_the_diff_rides_in_the_request(
    wire: Wire, project: Path
) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    await wire.prompt(session_id, "edit src/calc.py")

    ((method, request),) = wire.requests
    assert method == "session/request_permission"
    call = request["toolCall"]
    assert (call["kind"], call["title"]) == ("edit", "Edit(src/calc.py)")
    assert call["_meta"]["locus"] == {"tool": "edit", "reason": "changes a file"}
    (diff,) = call["content"]
    assert diff["type"] == "diff" and diff["path"] == str(project.resolve() / "src" / "calc.py")
    assert diff["oldText"].startswith("def add") and diff["newText"].startswith("# Edited")
    assert [(o["optionId"], o["kind"]) for o in request["options"]] == [
        ("allow_once", "allow_once"),
        ("allow_always", "allow_always"),
        ("reject_once", "reject_once"),
    ]

    edit = [u for u in wire.updates if u.get("toolCallId") == call["toolCallId"]]
    assert [u["sessionUpdate"] for u in edit] == [
        "tool_call",
        "tool_call_update",
        "tool_call_update",
    ]
    assert [u["status"] for u in edit] == ["pending", "in_progress", "completed"]
    assert edit[-1]["_meta"]["locus"]["summary"] == "+1 −0"
    assert edit[-1]["content"][0]["type"] == "diff"
    assert (project / "src" / "calc.py").read_text().startswith("# Edited")


async def test_a_rejection_with_feedback_reaches_the_agent(wire: Wire, project: Path) -> None:
    wire.handlers["session/request_permission"] = lambda p: {
        "outcome": {"outcome": "selected", "optionId": "reject_once"},
        "_meta": {"locus": {"feedback": "keep it as it is"}},
    }
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    result = await wire.prompt(session_id, "edit src/calc.py")

    assert result["stopReason"] == "end_turn"
    assert "unchanged" in wire.said()
    failed = [u for u in wire.of("tool_call_update") if u.get("status") == "failed"]
    assert failed[-1]["_meta"]["locus"]["summary"] == "Declined"
    assert failed[-1]["_meta"]["locus"]["isError"] is True
    assert (project / "src" / "calc.py").read_text().startswith("def add")


async def test_a_dismissed_request_stops_the_turn(wire: Wire, project: Path) -> None:
    wire.handlers["session/request_permission"] = lambda p: {"outcome": {"outcome": "cancelled"}}
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    result = await wire.prompt(session_id, "write notes.txt")

    assert result["stopReason"] == "cancelled"
    assert not (project / "notes.txt").exists()


async def test_cancel_ends_a_running_turn(wire: Wire, project: Path) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]
    turn = asyncio.create_task(wire.prompt(session_id, "slow"))
    await wire.until(
        lambda: any(
            u.get("status") == "in_progress" and u["_meta"]["locus"]["tool"] == "bash"
            for u in wire.of("tool_call_update")
        )
    )
    # A sleep is not asked about, so the command is starting already.
    assert wire.requests == []
    await asyncio.sleep(0.4)

    started = time.monotonic()
    await wire.notify("session/cancel", {"sessionId": session_id})
    result = await asyncio.wait_for(turn, 10)

    assert result["stopReason"] == "cancelled"
    assert time.monotonic() - started < 4
    # The engine keeps serving: the next turn works.
    assert (await wire.prompt(session_id, "hello"))["stopReason"] == "end_turn"


async def test_requests_are_served_while_a_turn_runs(wire: Wire, project: Path) -> None:
    held = asyncio.Event()

    async def hold(params: dict) -> dict:
        await held.wait()
        return {"outcome": {"outcome": "selected", "optionId": "allow_once"}}

    wire.handlers["session/request_permission"] = hold
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]
    turn = asyncio.create_task(wire.prompt(session_id, "write notes.txt"))
    await wire.until(lambda: len(wire.requests) == 1)

    status = await wire.request("_locus/status", {"sessionId": session_id}, timeout=5)
    files = await wire.request("_locus/files", {"sessionId": session_id, "query": "calc"}, 5)
    assert status["mode"] == "default" and files == {"files": ["src/calc.py"]}

    held.set()
    assert (await turn)["stopReason"] == "end_turn"
    assert (project / "notes.txt").is_file()


async def test_a_failed_turn_carries_its_error(wire: Wire, project: Path) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    result = await wire.prompt(session_id, "crash")

    assert result["stopReason"] == "end_turn"
    assert result["_meta"]["locus"]["error"] == "the demo model was asked to fail"
    notice = wire.of("notice")[-1]
    assert (notice["severity"], notice["title"]) == ("error", "The turn failed")


async def test_mode_and_model_can_be_changed(wire: Wire, project: Path) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    assert await wire.request("session/set_mode", {"sessionId": session_id, "modeId": "plan"}) == {}
    await wire.until(lambda: bool(wire.of("current_mode_update")))
    assert wire.of("current_mode_update")[-1]["currentModeId"] == "plan"

    result = await wire.request(
        "session/set_config_option",
        {"sessionId": session_id, "configId": "model", "value": "demo:other"},
    )
    assert result["configOptions"][0]["currentValue"] == "demo:other"
    await wire.until(lambda: bool(wire.of("config_option_update")))

    with pytest.raises(WireError) as bad_mode:
        await wire.request("session/set_mode", {"sessionId": session_id, "modeId": "yolo"})
    assert bad_mode.value.code == -32602
    with pytest.raises(WireError) as bad_model:
        await wire.request(
            "session/set_config_option",
            {"sessionId": session_id, "configId": "model", "value": "nope:x"},
        )
    assert "Unknown model provider" in str(bad_model.value)


async def test_the_plan_is_presented_for_approval(wire: Wire, project: Path) -> None:
    wire.handlers["session/request_permission"] = lambda p: {
        "outcome": {
            "outcome": "selected",
            "optionId": "plan_accept_edits"
            if p["toolCall"]["kind"] == "switch_mode"
            else "allow_once",
        }
    }
    await wire.initialize()
    session_id = (await new_session(wire, project, mode="plan"))["sessionId"]

    await wire.prompt(session_id, "do the thing")

    _, request = wire.requests[0]
    assert request["toolCall"]["kind"] == "switch_mode"
    assert request["toolCall"]["_meta"]["locus"]["tool"] == "exit_plan_mode"
    assert "## Plan" in request["toolCall"]["content"][0]["content"]["text"]
    assert [o["optionId"] for o in request["options"]] == [
        "plan_accept_edits",
        "plan_default",
        "plan_keep",
    ]
    assert wire.of("current_mode_update")[-1]["currentModeId"] == "accept-edits"
    assert len(wire.requests) == 1, "with edits accepted the write does not ask"
    assert (project / "PLAN_DEMO.md").is_file()


async def test_ask_user_is_an_engine_request(wire: Wire, project: Path) -> None:
    wire.handlers["_locus/ask_user"] = lambda p: {"answers": ["vitest"]}
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    await wire.prompt(session_id, "ask")

    ((method, request),) = wire.requests
    assert method == "_locus/ask_user"
    assert request["sessionId"] == session_id and request["toolCallId"]
    (question,) = request["questions"]
    assert set(question) == {"question", "header", "multiSelect", "options"}
    assert "vitest" in wire.said()


async def test_a_client_that_cannot_ask_is_never_asked(wire: Wire, project: Path) -> None:
    await wire.initialize(ask_user=False)
    result = await new_session(wire, project)
    assert "ask_user" not in result["_meta"]["locus"]["tools"]


async def test_sessions_are_listed_loaded_and_resumed(home: Path, project: Path) -> None:
    first = await Wire.start(home, "--model", "demo:coder")
    await first.initialize()
    session_id = (await new_session(first, project))["sessionId"]
    await first.prompt(session_id, "read README.md")
    await first.close()

    second = await Wire.start(home, "--model", "demo:coder")
    await second.initialize()
    listed = await second.request("session/list", {"cwd": str(project)})
    (entry,) = listed["sessions"]
    assert entry["sessionId"] == session_id and entry["title"] == "read README.md"
    assert entry["_meta"]["locus"] == {"model": "demo:coder", "turns": 1}

    loaded = await second.request(
        "session/load", {"sessionId": session_id, "cwd": str(project), "mcpServers": []}
    )
    assert loaded["modes"]["currentModeId"] == "default"
    assert [u["content"]["text"] for u in second.of("user_message_chunk")] == ["read README.md"]
    assert "3 lines" in second.said()
    (replayed,) = second.of("tool_call")
    assert (replayed["title"], replayed["status"]) == ("Read(README.md)", "completed")
    assert replayed["_meta"]["locus"]["summary"] == "3 lines"

    assert (await second.prompt(session_id, "hello"))["stopReason"] == "end_turn"
    assert await second.request("session/close", {"sessionId": session_id}) == {}
    with pytest.raises(WireError):
        await second.prompt(session_id, "hello")
    await second.close()

    third = await Wire.start(home, "--model", "demo:coder")
    await third.initialize()
    resumed = await third.request("session/resume", {"sessionId": session_id, "cwd": str(project)})
    assert resumed["_meta"]["locus"]["title"] == "read README.md"
    assert third.of("user_message_chunk") == [], "resume does not replay"
    with pytest.raises(WireError) as missing:
        await third.request("session/resume", {"sessionId": "0" * 32, "cwd": str(project)})
    assert missing.value.code == -32002
    await third.close()


async def test_extension_methods(wire: Wire, project: Path) -> None:
    await wire.initialize()
    session_id = (await new_session(wire, project))["sessionId"]

    shell = await wire.request(
        "_locus/shell", {"sessionId": session_id, "command": "echo hi; exit 3"}
    )
    assert shell == {"exitCode": 3, "output": "hi\n", "timedOut": False}

    await wire.prompt(session_id, "read README.md")
    audit = await wire.request("_locus/audit", {"sessionId": session_id})
    assert audit["verified"] is True and len(audit["records"]) == 1
    assert Path(audit["path"]).is_file()

    with pytest.raises(WireError) as unknown:
        await wire.request("_locus/nope", {"sessionId": session_id})
    assert unknown.value.code == -32601
    with pytest.raises(WireError) as other:
        await wire.request("_other/thing", {})
    assert other.value.code == -32601


async def test_stdout_carries_only_protocol_and_the_engine_exits_cleanly(
    home: Path, project: Path
) -> None:
    client = await Wire.start(home, "--model", "demo:coder")
    await client.initialize()
    session_id = (await new_session(client, project))["sessionId"]
    await client.prompt(session_id, "crash")
    await client.prompt(session_id, "run echo hi")

    code, stderr = await client.close()

    assert code == 0
    assert "Traceback" not in stderr


async def test_no_model_configured_is_a_readable_error(
    home: Path, project: Path, monkeypatch
) -> None:
    monkeypatch.setenv("OCI_CONFIG_FILE", str(home / "no-such-oci-config"))
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OCI_RESOURCE_PRINCIPAL_VERSION"):
        monkeypatch.delenv(name, raising=False)
    client = await Wire.start(home)
    await client.initialize()

    with pytest.raises(WireError) as failure:
        await new_session(client, project)

    assert "No model is connected yet" in str(failure.value)
    assert "locus login" in str(failure.value)
    await client.close()
