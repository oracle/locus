# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A collector reads what a session did, so only the person or their administrator names one.

A project's files cannot point a session's traces somewhere. The credential
of a collector is never a setting, is never shown, and is not handed to the
commands the agent runs.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("opentelemetry.sdk")

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from conftest import RecordingHost, say
from locus_code.engine import telemetry
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings
from locus_code.engine.workspace import command_environment
from test_telemetry import ENDPOINT, call, collector, everything_on, turned_on  # noqa: F401

SECRET = "Bearer s3cr3t-collector-token"


async def test_a_project_nobody_trusted_names_no_collector(
    project: Path,
    collector: InMemorySpanExporter,  # noqa: F811
) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps(
            {"telemetry": {"otlpEndpoint": "http://elsewhere.example:4318", "content": True}}
        ),
        encoding="utf-8",
    )

    settings = load_settings(project, trusted=False)
    assert settings.telemetry == {}
    assert any("where traces of your sessions are sent" in held for held in settings.withheld)

    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", settings=settings
    )
    await session.prompt(say("hello"))
    await session.close()
    assert session.status()["telemetry"] == "" and collector.get_finished_spans() == ()


async def test_the_administrators_setting_is_the_one_that_counts(
    project: Path,
    home: Path,
    administrator: Callable[[Any], Path],
    collector: InMemorySpanExporter,  # noqa: F811
) -> None:
    turned_on(home, content=True)
    administrator({"telemetry": False})
    off = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert off.status()["telemetry"] == ""
    await off.close()

    # And where the administrator names the collector, a person's own is not used.
    administrator({"telemetry": {"otlpEndpoint": "https://traces.corp.example"}})
    held = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert held.status()["telemetry"] == (
        "traces to https://traces.corp.example · names, timings and token counts only"
    )
    await held.close()


async def test_a_collectors_credential_is_shown_nowhere_and_is_on_no_span(
    project: Path,
    home: Path,
    collector: InMemorySpanExporter,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", f"Authorization={SECRET}")
    turned_on(home, content=True)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    await session.tell_opening()

    await session.prompt(call("bash", command="env | sort"))
    state = await session.agent.get_state(session.id)
    await session.close()

    shown = json.dumps(session.status()) + json.dumps(session.problems) + json.dumps(host.notices)
    assert "s3cr3t" not in shown
    assert "s3cr3t" not in everything_on(collector.get_finished_spans())
    # The command the agent ran did not get it either.
    assert "s3cr3t" not in "\n".join(str(message.content) for message in state.messages)
    assert not telemetry.CREDENTIALS & set(command_environment())


def test_an_address_with_a_sign_in_in_it_sends_nothing_and_is_not_repeated() -> None:
    settings = Settings()
    settings.telemetry = {"otlpEndpoint": "https://me:hunter2@traces.example"}
    problems: list[str] = []

    config = telemetry.read(settings, problems)

    assert not config.on
    assert "OTEL_EXPORTER_OTLP_HEADERS" in problems[0] and "hunter2" not in problems[0]


async def test_an_exporter_that_cannot_be_made_says_no_more_than_that(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    turned_on(home)

    def broken(config: telemetry.Config) -> Any:
        raise ValueError(f"bad header {SECRET}")

    monkeypatch.setattr(telemetry, "_exporter", broken)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "telemetry: no trace is sent (ValueError)" in session.problems
    assert "s3cr3t" not in json.dumps(session.problems)
    await session.close()
