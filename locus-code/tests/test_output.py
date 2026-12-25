# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An answer in a shape the caller names: ``--json-schema``."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import headless
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session

SRC = Path(__file__).resolve().parents[1] / "src"

VERDICT = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "failures": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["passed", "failures"],
    "additionalProperties": False,
}


def steps(monkeypatch: pytest.MonkeyPatch, *replies: Any) -> list[list[str]]:
    """Script the model: one reply per call, in order. Returns what it was sent each time."""
    seen: list[list[str]] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        seen.append([str(m.content or "") for m in self.received_messages[-1]])
        return replies[min(len(seen), len(replies)) - 1]

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


def deliver(call_id: str = "o1", **arguments: Any) -> Any:
    return tool_call("structured_output", call_id=call_id, arguments=arguments)


async def asked_for(project: Path, schema: dict[str, Any]) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", output_schema=schema)
    return session, host


def run(home: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
    )
    env.pop("LOCUS_CODE_MODEL", None)
    return subprocess.run(
        [sys.executable, "-m", "locus_code", *args],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


# --------------------------------------------------------- the session --


async def test_the_answer_arrives_as_a_value_that_matches_the_schema(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, deliver(passed=False, failures=["test_add"]), text("Reported."))
    session, host = await asked_for(project, VERDICT)

    result = await session.prompt(say("run the tests and report"))

    assert result.has_output
    assert result.output == {"passed": False, "failures": ["test_add"]}
    assert result.text == "Reported."
    assert result.error is None
    (view,) = host.by_tool("structured_output")
    assert view.status == "completed" and not view.is_error
    assert host.requests == [], "delivering an answer changes nothing, so nobody is asked"
    await session.close()


async def test_the_agent_is_told_how_to_finish_and_its_subagents_are_not(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = steps(monkeypatch, deliver(passed=True, failures=[]), text("Done."))
    session, _ = await asked_for(project, VERDICT)

    assert "structured_output" in session._tool_names
    assert "deliver your final answer by calling the `structured_output` tool" in (
        session.system_prompt
    )
    await session.prompt(say("report"))
    assert seen, "the model was called"
    await session.close()


async def test_a_subagent_is_not_asked_for_the_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    offers: dict[str, set[str]] = {}

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if "structured_output" not in offered:
            offers["subagent"] = set(offered)
            return text("Looked around: one module.")
        offers.setdefault("main", set(offered))
        if not results:
            return tool_call(
                "task",
                call_id="t1",
                arguments={
                    "description": "look around",
                    "prompt": "Look around the project.",
                    "subagent_type": "general",
                },
            )
        if len(results) == 1:
            return deliver(passed=True, failures=[])
        return text("Reported.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto", output_schema=VERDICT
    )

    result = await session.prompt(say("look around, then report"))

    assert result.output == {"passed": True, "failures": []}
    assert "structured_output" in offers["main"]
    assert {"read", "grep", "bash"} <= offers["subagent"], "it has the working tools"
    await session.close()


async def test_a_session_without_a_schema_has_no_such_tool(project: Path) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert session.output is None
    assert "structured_output" not in session._tool_names
    assert "structured_output" not in session.system_prompt
    await session.close()


async def test_a_reply_that_is_not_the_answer_is_sent_back(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = steps(
        monkeypatch,
        text("All tests pass."),
        deliver(passed=True, failures=[]),
        text("Reported."),
    )
    session, _ = await asked_for(project, VERDICT)

    result = await session.prompt(say("run the tests and report"))

    assert result.output == {"passed": True, "failures": []}
    assert any("You have not delivered the result" in said for said in seen[1])
    assert any("structured_output tool" in said for said in seen[1])
    await session.close()


async def test_an_answer_that_does_not_match_is_refused_and_corrected(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = steps(
        monkeypatch,
        deliver("o1", passed="yes", failures=[]),
        deliver("o2", passed=True, failures=[]),
        text("Reported."),
    )
    session, host = await asked_for(project, VERDICT)

    result = await session.prompt(say("report"))

    assert result.output == {"passed": True, "failures": []}
    first, second = host.by_tool("structured_output")
    assert first.is_error and not second.is_error
    assert any("does not match the schema" in said for said in seen[1])
    await session.close()


async def test_a_turn_that_never_delivers_ends_without_an_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = steps(monkeypatch, text("All tests pass."))
    session, _ = await asked_for(project, VERDICT)

    result = await session.prompt(say("report"))

    assert not result.has_output and result.output is None
    assert result.error is None, "the turn itself did not fail: the caller decides what it means"
    assert 2 <= len(seen) <= 5, "it was sent back a few times, not forever"
    await session.close()


async def test_an_answer_that_is_not_an_object_comes_back_as_it_is(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, deliver(value=["a.py", "b.py"]), text("Listed."))
    session, _ = await asked_for(project, {"type": "array", "items": {"type": "string"}})

    result = await session.prompt(say("list the files"))

    assert result.output == ["a.py", "b.py"]
    await session.close()


async def test_every_property_of_the_answer_is_kept(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema = {
        "type": "object",
        "properties": {"context": {"type": "string"}, "ctx": {"type": "integer"}},
        "required": ["context", "ctx"],
    }
    # The SDK keeps the name ``ctx`` for itself, so such an answer travels in a box.
    steps(monkeypatch, deliver(value={"context": "the parser", "ctx": 3}), text("Done."))
    session, _ = await asked_for(project, schema)

    result = await session.prompt(say("report"))

    assert result.output == {"context": "the parser", "ctx": 3}
    await session.close()


async def test_a_property_named_context_needs_no_box(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    schema = {
        "type": "object",
        "properties": {"context": {"type": "string"}},
        "required": ["context"],
    }
    steps(monkeypatch, deliver(context="the parser"), text("Done."))
    session, _ = await asked_for(project, schema)

    result = await session.prompt(say("report"))

    assert result.output == {"context": "the parser"}
    await session.close()


async def test_each_turn_needs_its_own_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, deliver(passed=True, failures=[]), text("Reported."), text("Nothing new."))
    session, _ = await asked_for(project, VERDICT)

    first = await session.prompt(say("report"))
    second = await session.prompt(say("and again"))

    assert first.has_output
    assert not second.has_output, "the answer of an earlier turn does not count for this one"
    await session.close()


# -------------------------------------------------- without the interface --


async def headless_run(
    project: Path, fmt: str, schema: dict[str, Any] | None
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = await headless.run_headless(
        "report", cwd=project, model="demo:coder", fmt=fmt, schema=schema, out=out, err=err
    )
    return code, out.getvalue(), err.getvalue()


async def test_the_text_format_prints_the_answer_alone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, deliver(passed=False, failures=["test_add"]), text("Reported."))

    code, out, _ = await headless_run(project, "text", VERDICT)

    assert code == 0
    assert json.loads(out) == {"passed": False, "failures": ["test_add"]}
    assert "Reported." not in out, "only the value: a script reads standard output as JSON"


async def test_the_result_object_carries_the_answer(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, deliver(passed=True, failures=[]), text("Reported."))

    code, out, _ = await headless_run(project, "json", VERDICT)

    result = json.loads(out)
    assert code == 0
    assert result["structuredOutput"] == {"passed": True, "failures": []}
    assert result["result"] == "Reported." and result["isError"] is False


async def test_a_run_without_a_schema_has_no_such_field(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, text("Hello."))

    code, out, _ = await headless_run(project, "json", None)

    assert code == 0
    assert "structuredOutput" not in json.loads(out)


async def test_a_run_that_ends_without_the_answer_has_failed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps(monkeypatch, text("All tests pass."))

    code, out, _ = await headless_run(project, "json", VERDICT)

    result = json.loads(out)
    assert code == 1
    assert result["isError"] is True
    assert result["error"] == "the agent ended without an answer that matches the schema"
    assert result["structuredOutput"] is None

    steps(monkeypatch, text("All tests pass."))
    code, out, err = await headless_run(project, "text", VERDICT)
    assert code == 1 and out == ""
    assert "the agent ended without an answer that matches the schema" in err


# ---------------------------------------------------- the command line --

ANSWER = '{"type": "object", "properties": {"answer": {"type": "integer"}}, "required": ["answer"]}'
CALL = 'json {"tool": "structured_output", "args": {"answer": 42}}'


def test_the_schema_is_given_inline_or_as_a_file(home: Path, project: Path) -> None:
    inline = run(home, project, "-p", "-m", "demo:coder", "--json-schema", ANSWER, CALL)
    assert inline.returncode == 0, inline.stderr
    assert json.loads(inline.stdout) == {"answer": 42}

    (project / "answer.schema.json").write_text(ANSWER, encoding="utf-8")
    from_file = run(
        home, project, "-p", "-m", "demo:coder", "--output-format", "json",
        "--json-schema", "answer.schema.json", CALL,
    )  # fmt: skip
    assert from_file.returncode == 0, from_file.stderr
    assert json.loads(from_file.stdout)["structuredOutput"] == {"answer": 42}


def test_a_schema_that_cannot_be_used_is_refused_before_anything_runs(
    home: Path, project: Path
) -> None:
    broken = run(home, project, "-p", "-m", "demo:coder", "--json-schema", '{"type": ', "hello")
    assert broken.returncode == 2
    assert "--json-schema: schema is not valid JSON" in broken.stderr

    missing = run(home, project, "-p", "-m", "demo:coder", "--json-schema", "nope.json", "hello")
    assert missing.returncode == 2
    assert "--json-schema: cannot read schema file" in missing.stderr
    assert broken.stdout == missing.stdout == ""


def test_the_option_is_for_runs_without_the_interface(home: Path, project: Path) -> None:
    done = run(home, project, "-m", "demo:coder", "--json-schema", ANSWER, "hello")

    assert done.returncode == 2
    assert "--json-schema is for a run without the interface: add -p" in done.stderr
