# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Traces of a session at a collector the person names.

The collector in these tests is an exporter that keeps what it is handed
(``collector``): what a real one would receive, without the network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("opentelemetry.sdk")

from opentelemetry import trace
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from conftest import RecordingHost, say
from locus_code.engine import installed, telemetry
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings

ENDPOINT = "http://collector.example:4318"


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


def turned_on(home: Path, **more: Any) -> None:
    said = {"telemetry": {"otlpEndpoint": ENDPOINT, **more}}
    (home / "settings.json").write_text(json.dumps(said), encoding="utf-8")


@pytest.fixture
def collector(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    """What the collector received, once the session that sends to it has closed."""
    received = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "_exporter", lambda config: received)
    return received


def everything_on(spans: Any) -> str:
    """Every word a collector could read off ``spans``."""
    said = []
    for span in spans:
        said += [span.name, str(dict(span.attributes or {})), str(span.status.description)]
        said += [f"{event.name} {dict(event.attributes or {})}" for event in span.events]
    return "\n".join(said)


def notices(host: RecordingHost, title: str) -> list[str]:
    return [detail for _, said, detail in host.notices if said == title]


# ------------------------------------------------------------ the settings --


def test_nothing_is_sent_unless_a_collector_is_named() -> None:
    settings = Settings()
    problems: list[str] = []
    assert not telemetry.read(settings, problems).on

    settings.telemetry = {"content": True, "serviceName": "mine"}
    assert not telemetry.read(settings, problems).on, "options name no collector"

    settings.telemetry = {"otlpEndpoint": f"{ENDPOINT}/", "serviceName": " build agents "}
    config = telemetry.read(settings, problems)
    assert (config.endpoint, config.service, config.content) == (ENDPOINT, "build agents", False)
    assert config.on and config.where == ENDPOINT and problems == []

    settings.telemetry = {"otlpEndpoint": ENDPOINT, "enabled": False}
    assert not telemetry.read(settings, problems).on

    settings.telemetry = {"ociApm": True}
    apm = telemetry.read(settings, problems)
    assert apm.on and apm.where == "OCI Application Performance Monitoring"


def test_an_address_that_is_not_one_sends_nothing_and_is_said() -> None:
    settings = Settings()
    problems: list[str] = []

    settings.telemetry = {"otlpEndpoint": "collector.example:4318"}
    assert not telemetry.read(settings, problems).on
    assert "is an http or https address" in problems[-1]


async def test_a_session_without_the_setting_traces_nothing(
    project: Path, collector: InMemorySpanExporter
) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await session.prompt(say("hello"))

    assert session.status()["telemetry"] == "" and session._tracing is None
    await session.close()
    assert collector.get_finished_spans() == ()


# ------------------------------------------------------------- what is sent --


async def test_a_turn_is_a_trace_of_its_model_calls_and_tool_calls(
    project: Path, home: Path, collector: InMemorySpanExporter
) -> None:
    turned_on(home)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    assert session.status()["telemetry"] == (
        f"traces to {ENDPOINT} · names, timings and token counts only"
    )

    await session.prompt(call("write", path="notes.txt", content="the launch code is 4471\n"))
    await session.close()

    spans = collector.get_finished_spans()
    names = [span.name for span in spans]
    assert "invoke_agent locus-code" in names and "execute_tool write" in names
    assert sum(name.startswith("chat ") for name in names) == 2, "one span for each model call"
    assert len({span.context.trace_id for span in spans}) == 1, "one turn, one trace"
    assert {span.resource.attributes["service.name"] for span in spans} == {"locus-code"}
    chat = next(span for span in spans if span.name.startswith("chat "))
    assert chat.attributes["gen_ai.usage.input_tokens"] > 0

    # Names, timings and counts: nothing the person or a tool said.
    said = everything_on(spans)
    assert "4471" not in said and "notes.txt" not in said and "launch code" not in said


def test_what_a_failed_call_said_is_taken_off_before_it_leaves() -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.trace.status import Status, StatusCode

    def sent_by(content: bool) -> Any:
        received = InMemorySpanExporter()
        sending: Any = telemetry.Sending(received, content=content, failed=lambda: None)
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(sending))
        # A tool call that failed, as the SDK's hook records one.
        span = provider.get_tracer("test").start_span(
            "execute_tool read", attributes={"gen_ai.tool.name": "read"}
        )
        span.set_status(Status(StatusCode.ERROR, "no such file: secret-plan.txt"))
        span.record_exception(ValueError("secret-plan.txt is not there"))
        span.end()
        (left,) = received.get_finished_spans()
        return left

    bare = sent_by(content=False)
    assert bare.name == "execute_tool read" and bare.attributes["gen_ai.tool.name"] == "read"
    assert not bare.status.is_ok, "that it failed is said"
    assert bare.status.description is None and bare.events == ()
    assert "secret-plan" not in everything_on([bare])

    whole = sent_by(content=True)
    assert whole.status.description == "no such file: secret-plan.txt" and len(whole.events) == 1


async def test_content_is_recorded_only_where_it_is_asked_for(
    project: Path, home: Path, collector: InMemorySpanExporter
) -> None:
    turned_on(home, content=True, serviceName="build agents")
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    assert session.status()["telemetry"].endswith("with prompts, answers and tool results")

    await session.prompt(call("write", path="notes.txt", content="the launch code is 4471\n"))
    await session.close()

    spans = collector.get_finished_spans()
    assert "4471" in everything_on(spans) and "notes.txt" in everything_on(spans)
    assert {span.resource.attributes["service.name"] for span in spans} == {"build agents"}


async def test_a_subagents_work_is_under_the_call_that_started_it(
    project: Path, home: Path, collector: InMemorySpanExporter
) -> None:
    turned_on(home)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(say("explore the project"))
    await session.close()

    spans = collector.get_finished_spans()
    by_id = {span.context.span_id: span for span in spans}
    task = next(span for span in spans if span.name == "execute_tool task")
    runs = {span.name: span for span in spans if span.name.startswith("invoke_agent ")}
    assert sorted(runs) == ["invoke_agent explore", "invoke_agent locus-code"]
    assert runs["invoke_agent locus-code"].parent is None
    inner = runs["invoke_agent explore"]
    above = by_id.get(inner.parent.span_id)
    while above is not None and above is not task and above.parent is not None:
        above = by_id.get(above.parent.span_id)
    assert above is task, "the subagent's run hangs under the task call"
    assert len({span.context.trace_id for span in spans}) == 1
    # Each model call is traced once: the subagent's are not also the agent's.
    chats = [span for span in spans if span.name.startswith("chat ")]
    assert len(chats) == len({span.context.span_id for span in chats}) >= 4


# ---------------------------------------------------------- when it fails --


class Down:
    """A collector that takes nothing."""

    def __init__(self) -> None:
        self.asked = 0

    def export(self, spans: Any) -> SpanExportResult:
        self.asked += 1
        return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        pass

    def force_flush(self, timeout_millis: int = 0) -> bool:
        return True


async def test_a_collector_that_is_down_costs_the_turn_nothing_and_is_said_once(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turned_on(home)
    down = Down()
    monkeypatch.setattr(telemetry, "_exporter", lambda config: down)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    first = await session.prompt(call("write", path="notes.txt", content="x"))
    assert session._tracing is not None
    session._tracing._provider.force_flush(2000)
    second = await session.prompt(say("hello"))
    session._tracing._provider.force_flush(2000)
    await session.close()

    assert first.error is None and second.error is None
    assert (project / "notes.txt").read_text() == "x"
    assert down.asked >= 2, "it was tried each time"
    said = [problem for problem in session.problems if problem.startswith("telemetry: ")]
    assert said == [
        f"telemetry: traces could not be sent to {ENDPOINT}. The session goes on; nothing "
        "waits for the collector."
    ]


def test_oci_apm_is_reached_as_its_own_variables_say(monkeypatch: pytest.MonkeyPatch) -> None:
    apm = telemetry.Config(oci_apm=True)
    monkeypatch.delenv("OCI_APM_DATA_UPLOAD_ENDPOINT", raising=False)
    monkeypatch.delenv("OCI_APM_PRIVATE_DATA_KEY", raising=False)
    problems: list[str] = []

    # Without the two variables nothing is sent, and the session is told no more than that.
    assert telemetry.start(apm, "demo:coder", problems, lambda: None) is None
    assert len(problems) == 1 and problems[0].startswith("telemetry: no trace is sent (")

    monkeypatch.setenv("OCI_APM_DATA_UPLOAD_ENDPOINT", "https://apm.example.oraclecloud.com")
    monkeypatch.setenv("OCI_APM_PRIVATE_DATA_KEY", "not-a-real-data-key")
    tracing = telemetry.start(apm, "demo:coder", problems, lambda: None)
    assert tracing is not None and len(problems) == 1
    assert tracing.config.where == "OCI Application Performance Monitoring"
    assert "not-a-real-data-key" not in repr(tracing.config)
    tracing._provider.shutdown()


async def test_without_the_packages_the_session_starts_and_says_how_to_get_them(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turned_on(home)

    def missing(*given: Any, **more: Any) -> Any:
        raise ImportError("No module named 'opentelemetry'")

    monkeypatch.setattr(telemetry, "Tracing", missing)
    monkeypatch.setattr(installed, "install_kind", lambda: "pip")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.error is None and session.status()["telemetry"] == ""
    assert any("pip install 'locus-code[telemetry]'" in said for said in session.problems)
    await session.close()


async def test_the_sessions_traces_are_its_own_and_not_the_programs(
    project: Path, home: Path, collector: InMemorySpanExporter
) -> None:
    before = trace.get_tracer_provider()
    turned_on(home)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert session._tracing is not None

    assert trace.get_tracer_provider() is before, "the process-wide provider is left alone"
    assert session._tracing._provider is not before
    # A rebuilt agent traces to the same place: one provider for the session.
    held = session._tracing
    await session.set_model("demo:backup")
    assert session._tracing is held
    await session.close()
    assert session._tracing is None
