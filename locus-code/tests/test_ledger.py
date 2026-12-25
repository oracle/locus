# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session produced: artifacts, sources and the findings of a review."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import headless, ledger, render
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

SERIOUS = {
    "path": "src/calc.py",
    "line": 2,
    "severity": "serious",
    "problem": "add() concatenates when both arguments are strings.",
    "trigger": 'add("1", "2") returns "12".',
}
MINOR = {"path": "README.md", "severity": "minor", "problem": "The sample has no usage section."}


def tools_for(tmp_path: Path, cwd: Path) -> tuple[ledger.Ledger, dict[str, Any]]:
    kept = ledger.Ledger(tmp_path / "session" / "produced.json")
    return kept, {tool.name: tool.fn for tool in ledger.make_tools(kept, lambda: cwd)}


def script_of(steps: list[Any]) -> Any:
    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        return steps[min(len(results), len(steps) - 1)]

    return script


# -------------------------------------------------------------- the tools --


async def test_an_artifact_is_a_file_that_exists_recorded_once(
    tmp_path: Path, project: Path
) -> None:
    kept, tools = tools_for(tmp_path, project)
    (project / "report.md").write_text("# Report\n", encoding="utf-8")

    said = await tools["record_artifact"]("report.md", "Migration report", "What moves, and when")
    assert said.startswith('Recorded "Migration report" (') and "report.md" in said
    again = await tools["record_artifact"]("report.md", "Migration report, final")
    assert again.startswith('Updated the record of "Migration report, final"')

    (artifact,) = kept.produced.artifacts
    assert artifact.path == str((project / "report.md").resolve())
    assert artifact.title == "Migration report, final"
    missing = await tools["record_artifact"]("nowhere.md", "Nothing")
    assert missing == "Error: there is no file at nowhere.md. Write it first, then record it."
    assert (await tools["record_artifact"]("src", "A folder")) == "Error: src is not a file."
    assert (await tools["record_artifact"]("report.md", "  ")).startswith("Error: an artifact")
    assert len(kept.produced.artifacts) == 1


async def test_a_source_is_kept_by_where_it_is(tmp_path: Path, project: Path) -> None:
    kept, tools = tools_for(tmp_path, project)

    await tools["record_source"]("https://example.com/spec", "The spec", "The retry rule, §4")
    await tools["record_source"]("https://example.com/spec", "The spec (v2)")
    await tools["record_source"]("docs/design.md", "Design note")

    assert [(s.where, s.title) for s in kept.produced.sources] == [
        ("https://example.com/spec", "The spec (v2)"),
        ("docs/design.md", "Design note"),
    ]
    assert (await tools["record_source"]("", "x")).startswith("Error: a source needs")


async def test_a_report_of_findings_replaces_the_one_before(tmp_path: Path, project: Path) -> None:
    kept, tools = tools_for(tmp_path, project)

    said = await tools["report_findings"]([SERIOUS, MINOR])
    assert said.startswith("Reported 2 findings: 1 serious, 1 minor.\n1. serious  src/calc.py:2")
    assert '   When: add("1", "2") returns "12".' in said
    assert "2. minor  README.md\n" in said, "a finding about a whole file has no line"

    fixed = await tools["report_findings"]([{**SERIOUS, "outcome": "fixed"}])
    assert fixed.startswith("Reported 1 finding: 1 serious; 1 fixed.\n1. serious [fixed]")
    assert [f.outcome for f in kept.produced.findings] == ["fixed"]

    assert await tools["report_findings"]([]) == "Reported: no findings. The user sees the report."
    assert kept.produced.findings == [] and kept.produced.reviewed
    assert bool(kept.produced), "a review that found nothing is still a review"

    bad = await tools["report_findings"]([{"path": "a.py", "severity": "huge", "problem": "x"}])
    assert bad.startswith("Error: a finding could not be read")
    assert (await tools["report_findings"]([{**MINOR, "problem": " "}])).startswith("Error: every")


def test_what_was_produced_is_read_back_and_survives_a_damaged_file(tmp_path: Path) -> None:
    path = tmp_path / "produced.json"
    kept = ledger.Ledger(path)
    kept.artifact(ledger.Artifact("/tmp/a.md", "A"))
    kept.report([ledger.Finding("a.py", 3, "moderate", "Off by one")])

    back = ledger.Ledger(path)
    assert back.produced.artifacts == [ledger.Artifact("/tmp/a.md", "A")]
    assert back.produced.findings[0].place() == "a.py:3" and back.produced.reviewed
    assert back.as_dict().keys() == {"artifacts", "findings"}

    path.write_text('{"artifacts": [{"title": "no path"}, 7], "findings": "x"}', encoding="utf-8")
    assert not ledger.Ledger(path).produced
    path.write_text("{not json", encoding="utf-8")
    assert not ledger.Ledger(path).produced


def test_the_listing_for_the_person() -> None:
    produced = ledger.Produced(
        artifacts=[ledger.Artifact("/w/report.md", "Report", "What moves")],
        sources=[ledger.Source("https://example.com", "The spec", "§4")],
        findings=[ledger.Finding("a.py", 3, "serious", "Off by one", "n == 0")],
        reviewed=True,
    )
    shown = ledger.shown(produced, lambda path: path.removeprefix("/w/"))
    assert shown == (
        "Artifacts\n  report.md  Report\n    What moves\n\n"
        "Findings (1 finding: 1 serious)\n  1. serious  a.py:3\n     Off by one\n"
        "     When: n == 0\n\n"
        "Sources\n  The spec  https://example.com\n    §4"
    )
    assert ledger.counted([]) == "No findings"


def test_the_calls_are_shown_by_what_they_recorded() -> None:
    reported = "Reported 2 findings: 1 serious, 1 minor.\n1. serious  a.py:3\n   Off by one"
    assert render.summarize("report_findings", {}, reported, [], None) == (
        "2 findings: 1 serious, 1 minor"
    )
    assert render.shown_text("report_findings", reported, []) == (
        "1. serious  a.py:3\n   Off by one"
    )
    none = "Reported: no findings. The user sees the report."
    assert render.summarize("report_findings", {}, none, [], None) == "No findings"
    assert render.display_name("record_artifact") == "Artifact"
    assert render.shown_text("record_artifact", 'Recorded "A" (/w/a.md).', []) is None


# ------------------------------------------------------------ the session --


async def test_a_review_ends_with_findings_the_person_can_list(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    (project / "notes.md").write_text("# Notes\n", encoding="utf-8")
    monkeypatch.setattr(
        DemoModel,
        "_script",
        script_of(
            [
                tool_call("report_findings", call_id="f1", arguments={"findings": [SERIOUS]}),
                tool_call(
                    "record_artifact",
                    call_id="a1",
                    arguments={"path": "notes.md", "title": "Review notes"},
                ),
                text("One serious problem in add()."),
            ]
        ),
    )
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert {"record_artifact", "record_source", "report_findings"} <= set(session._tool_names)
    assert "artifacts" in host.command_names or "artifacts" in [
        c.name for c in session.command_infos()
    ]

    await session.prompt(say("/artifacts"))
    assert host.notices[-1][1] == "Nothing recorded yet"

    await session.prompt(say("/review"))

    (view,) = host.by_tool("report_findings")
    assert view.summary == "1 finding: 1 serious" and view.status == "completed"
    assert view.text is not None and view.text.startswith("1. serious  src/calc.py:2")

    await session.prompt(say("/artifacts"))
    _, title, detail = host.notices[-1]
    assert title == "Produced: 1 artifact, 1 finding: 1 serious"
    assert "Artifacts\n  notes.md  Review notes" in detail
    assert "Findings (1 finding: 1 serious)\n  1. serious  src/calc.py:2" in detail

    await session.prompt(say("/export out.md"))
    exported = (project / "out.md").read_text(encoding="utf-8")
    assert "## Produced" in exported and "  notes.md  Review notes" in exported
    assert "  1. serious  src/calc.py:2" in exported

    await session.close()
    reopened = await Session.open(store=SessionStore(project, session.id), host=RecordingHost())
    assert reopened.ledger.produced.findings[0].problem.startswith("add() concatenates")
    await reopened.close()


async def test_the_review_prompt_asks_for_the_report(
    project: Path, monkeypatch: pytest.MonkeyPatch, host: RecordingHost
) -> None:
    sent: list[str] = []

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        sent.append(prompt)
        return text("Nothing wrong.")

    monkeypatch.setattr(DemoModel, "_script", script)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("/review the parser only"))
    assert "end the review by calling it once with the problems" in sent[0]
    assert sent[0].rstrip().endswith("the parser only") or "the parser only" in sent[0]
    await session.close()


async def test_a_subagent_does_not_report_for_the_session(
    project: Path, host: RecordingHost
) -> None:
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    offered = {tool.name for tool in session._subagent_pool}
    assert not offered & set(ledger.NAMES)
    await session.close()


async def test_a_run_nobody_attends_hands_over_what_it_produced(
    project: Path, monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    monkeypatch.setattr(
        DemoModel,
        "_script",
        script_of(
            [
                tool_call(
                    "report_findings", call_id="f1", arguments={"findings": [SERIOUS, MINOR]}
                ),
                text("Two problems."),
            ]
        ),
    )
    out, err = io.StringIO(), io.StringIO()

    code = await headless.run_headless(
        "/review", cwd=project, model="demo:coder", fmt="json", out=out, err=err
    )

    assert code == 0
    payload = json.loads(out.getvalue().strip().splitlines()[-1])
    assert [f["severity"] for f in payload["produced"]["findings"]] == ["serious", "minor"]
    assert payload["produced"]["findings"][0]["trigger"].startswith('add("1", "2")')
    assert "artifacts" not in payload["produced"]
