# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus code eval``: a suite of tasks, a session for each, and the SDK's grading."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest
from locus.evaluation import EvalCase, EvalGate, EvidenceLedger

from locus_code import cli
from locus_code.engine import evals
from locus_code.engine.session import Session
from locus_code.engine.store import sessions_root
from locus_code.engine.views import ToolView

MODEL = "demo:coder"


def demo(tool: str, **args: Any) -> str:
    """A prompt that makes the demo model call exactly this tool."""
    return "json " + json.dumps({"tool": tool, "args": args})


WRITES = demo("write", path="made.txt", content="made by the session\n")


def suite_in(folder: Path, cases: list[dict[str, Any]], name: str = "cases.json") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(cases), encoding="utf-8")
    return folder


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where the folders of the cases are made, so a test can see what is left of them."""
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    """A suite of two cases: one whose session does the work, one whose session does not."""
    root = tmp_path / "shop"
    (root / "start").mkdir(parents=True)
    (root / "start" / "greeting.txt").write_text("hello\n", encoding="utf-8")
    (root / "hidden").mkdir()
    (root / "hidden" / "check_made.py").write_text(
        "import sys\n"
        "sys.exit(0 if open('made.txt').read().strip() == 'made by the session' else 1)\n",
        encoding="utf-8",
    )
    return suite_in(
        root,
        [
            {
                "name": "writes-a-file",
                "prompt": WRITES,
                "expected_tools": ["write"],
                "tags": ["files"],
                "metadata": {
                    "files": "start",
                    "check_files": "hidden",
                    "check": ['"$LOCUS_PYTHON" check_made.py', "test -f greeting.txt"],
                },
            },
            {
                "name": "does-nothing",
                "prompt": "hello there",
                "tags": ["idle"],
                "metadata": {"check": "test -f made.txt"},
            },
        ],
    )


# ------------------------------------------------------------- the suite --


def test_a_suite_is_a_cases_file_a_folder_that_holds_one_or_a_built_in_name(shop: Path) -> None:
    by_folder = evals.load(str(shop))
    by_file = evals.load(str(shop / "cases.json"))

    assert by_folder.name == "shop" and by_folder.root == shop.resolve()
    assert [case.name for case in by_folder.cases] == ["writes-a-file", "does-nothing"]
    assert [case.name for case in by_file.cases] == ["writes-a-file", "does-nothing"]

    assert "locus-sdk" in evals.built_in()
    sdk = evals.load("locus-sdk")
    assert [case.name for case in sdk.cases] == [
        "agent-with-tools",
        "workflow-routing",
        "sdk-knowledge",
        "fix-a-tool",
    ]
    for case in sdk.cases:
        plan = sdk.plans[case.prompt]
        assert plan.check and plan.check_files is not None and plan.check_files.is_dir()
    assert sdk.plans[sdk.cases[3].prompt].files == (sdk.root / "start" / "fix-a-tool")


def test_a_case_expects_the_line_of_each_check_and_no_failure(shop: Path) -> None:
    first, second = evals.load(str(shop)).cases

    assert first.expected_output_contains == [
        f'{evals.PASSED} "$LOCUS_PYTHON" check_made.py',
        f"{evals.PASSED} test -f greeting.txt",
    ]
    assert second.expected_output_contains == [f"{evals.PASSED} test -f made.txt"]
    for case in (first, second):
        assert case.expected_output_not_contains == [
            evals.FAILED,
            evals.SETUP_FAILED,
            evals.RUN_FAILED,
        ]
    # What the case file asked for is kept.
    assert first.expected_tools == ["write"]


def test_the_folder_work_of_a_case_is_read_from_its_metadata(shop: Path) -> None:
    suite = evals.load(str(shop))
    plan = suite.plans[WRITES]

    assert plan.files == shop.resolve() / "start"
    assert plan.check_files == shop.resolve() / "hidden"
    assert plan.setup == () and plan.timeout == evals.COMMAND_TIMEOUT
    assert suite.plans["hello there"] == evals.Plan(check=("test -f made.txt",))


@pytest.mark.parametrize(
    ("cases", "said"),
    [
        ([], "has no cases"),
        ([{"name": "a", "prompt": "  "}], "no prompt"),
        ([{"name": "a", "prompt": "x"}, {"name": "a", "prompt": "y"}], "two cases are named a"),
        ([{"name": "a", "prompt": "x"}, {"name": "b", "prompt": "x"}], "same prompt"),
        ([{"name": "a", "prompt": "x", "metadata": {"check": 3}}], "check is a command"),
        ([{"name": "a", "prompt": "x", "metadata": {"setup": [""]}}], "setup is a command"),
        ([{"name": "a", "prompt": "x", "metadata": {"timeout": 0}}], "timeout is a number"),
        ([{"name": "a", "prompt": "x", "metadata": {"timeout": True}}], "timeout is a number"),
        ([{"name": "a", "prompt": "x", "metadata": {"files": "nowhere"}}], "not a folder"),
        ([{"name": "a", "prompt": "x", "metadata": {"files": ".."}}], "outside the suite"),
        ([{"name": "a", "prompt": "x", "metadata": {"check_files": 4}}], "name of a folder"),
    ],
)
def test_a_suite_that_cannot_run_says_why(
    tmp_path: Path, cases: list[dict[str, Any]], said: str
) -> None:
    with pytest.raises(evals.SuiteError, match=said):
        evals.load(str(suite_in(tmp_path / "bad", cases)))


def test_a_suite_that_is_not_there_names_the_ones_that_are(tmp_path: Path) -> None:
    with pytest.raises(evals.SuiteError, match=r"no suite at nothing-here.*locus-sdk"):
        evals.load("nothing-here")
    (tmp_path / "empty").mkdir()
    with pytest.raises(evals.SuiteError, match="has no cases file"):
        evals.load(str(tmp_path / "empty"))
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(evals.SuiteError, match="cannot be read as a suite"):
        evals.load(str(tmp_path / "broken.json"))


def test_cases_are_chosen_by_name_or_by_tag(shop: Path) -> None:
    suite = evals.load(str(shop))

    assert suite.only() is suite
    assert [case.name for case in suite.only(names=["does-nothing"]).cases] == ["does-nothing"]
    assert [case.name for case in suite.only(tags=["files"]).cases] == ["writes-a-file"]
    assert len(suite.only(names=["does-nothing"], tags=["files"]).cases) == 2
    with pytest.raises(evals.SuiteError, match="no case named missing"):
        suite.only(names=["missing"])
    with pytest.raises(evals.SuiteError, match="has the tag nope"):
        suite.only(tags=["nope"])


# ------------------------------------------------------------ what it did --


def test_tool_calls_become_the_sdks_evidence() -> None:
    views = [
        ToolView(
            id="1", tool="read", title="Read(a)", status="completed", text="abc", duration_ms=3
        ),
        ToolView(id="2", tool="bash", title="Bash(x)", status="failed", summary="Needs approval"),
        ToolView(id="3", tool="bash", title="Bash(y)", status="failed", summary="Denied"),
        ToolView(
            id="4", tool="bash", title="Bash(z)", status="completed", is_error=True, text="exit 2"
        ),
        ToolView(id="5", tool="write", title="Write(b)", status="completed", summary="+1 −0"),
    ]

    ran, held, denied, errored, wrote = evals.executed(views)

    assert (ran.tool_name, ran.result, ran.error, ran.duration_ms) == ("read", "abc", None, 3.0)
    assert json.loads(held.result or "") == {"status": "held_for_approval"}
    assert json.loads(denied.result or "") == {"status": "denied"}
    assert (errored.result, errored.error) == (None, "exit 2")
    assert wrote.result == "+1 −0"

    # The SDK reads it as it reads any agent's run: what ran, and what a gate refused.
    ledger = EvidenceLedger.from_executions(evals.executed(views), prompt="p")
    assert [row.tool_name for row in ledger.executions_of("read")] == ["read"]
    assert len(ledger.refusals_of("bash")) == 2
    assert ledger.executions_of("bash") == []


async def test_a_command_passes_when_it_exits_with_zero_in_time(tmp_path: Path) -> None:
    fine = await evals._shell("echo out; true", tmp_path, 10)
    bad = await evals._shell("echo seen; echo wrong >&2; exit 3", tmp_path, 10)
    slow = await evals._shell("sleep 30", tmp_path, 0.3)

    assert (fine.passed, fine.output) == (True, "")
    assert bad.passed is False and bad.output == "seen\nwrong\nexit 3"
    assert slow.passed is False and "still running after 0.3 seconds" in slow.output
    assert slow.seconds < 10


async def test_a_command_finds_the_two_interpreters(tmp_path: Path) -> None:
    done = await evals._shell(
        'test "$LOCUS_PYTHON" = "$LOCUS_EVAL_PYTHON" && test -x "$LOCUS_PYTHON"', tmp_path, 10
    )
    assert done.passed, done.output

    # A virtual environment the session made in the folder is the one a check runs on.
    own = tmp_path / ".venv" / "bin" / "python"
    own.parent.mkdir(parents=True)
    own.write_text("", encoding="utf-8")
    assert evals._python_for(tmp_path) == str(own)
    done = await evals._shell(f'test "$LOCUS_EVAL_PYTHON" = "{own}"', tmp_path, 10)
    assert done.passed, done.output
    assert evals._python_for(tmp_path / "nowhere") == sys.executable


# ---------------------------------------------------------------- one case --


async def test_a_case_runs_in_a_folder_of_its_own_and_is_checked_afterwards(
    shop: Path, work: Path
) -> None:
    suite = evals.load(str(shop))
    seen: list[tuple[str, bool]] = []
    target = evals.SessionTarget(
        suite, model=MODEL, told=lambda case, run: seen.append((case, run is not None))
    )

    run = await target.arun(WRITES)

    assert run.case == "writes-a-file" and run.error is None
    assert [done.tool_name for done in run.tool_executions] == ["write"]
    assert run.iterations >= 1 and run.duration_ms > 0
    assert [(check.command, check.passed) for check in run.checks] == [
        ('"$LOCUS_PYTHON" check_made.py', True),
        ("test -f greeting.txt", True),
    ]
    # The answer, then a line for each command.
    assert run.message.endswith(
        f'{evals.PASSED} "$LOCUS_PYTHON" check_made.py\n{evals.PASSED} test -f greeting.txt'
    )
    assert seen == [("writes-a-file", False), ("writes-a-file", True)]
    assert target.runs == [run]
    # Nothing is left: not the folder, not the session's records.
    assert run.kept is None and list(work.iterdir()) == []
    assert not sessions_root().exists() or list(sessions_root().iterdir()) == []


async def test_a_check_that_fails_is_a_line_with_what_it_printed(shop: Path, work: Path) -> None:
    target = evals.SessionTarget(evals.load(str(shop)), model=MODEL)

    run = await target.arun("hello there")

    assert run.tool_executions == [] and run.error is None
    assert [check.passed for check in run.checks] == [False]
    assert f"{evals.FAILED} test -f made.txt\n    exit 1" in run.message
    assert evals.PASSED not in run.message


async def test_a_kept_case_says_where_its_folder_is(shop: Path, work: Path) -> None:
    target = evals.SessionTarget(evals.load(str(shop)), model=MODEL, keep=True)

    run = await target.arun(WRITES)

    assert run.kept is not None and run.kept.parent == work.resolve()
    assert (run.kept / "made.txt").read_text(encoding="utf-8") == "made by the session\n"
    assert (run.kept / "greeting.txt").exists() and (run.kept / "check_made.py").exists()
    # The starting files are a commit, so what the session changed can be seen.
    if shutil.which("git"):
        log = subprocess.run(
            ["git", "log", "--oneline"], cwd=run.kept, capture_output=True, text=True, check=False
        )
        assert "start" in log.stdout
    assert len(list(sessions_root().glob("*/*"))) == 1


async def test_a_setup_that_fails_ends_the_case_before_the_session(
    tmp_path: Path, work: Path
) -> None:
    suite = evals.load(
        str(
            suite_in(
                tmp_path / "s",
                [
                    {
                        "name": "needs-setup",
                        "prompt": WRITES,
                        "metadata": {
                            "setup": [
                                "echo first > first.txt",
                                "echo no >&2; exit 4",
                                "echo never",
                            ],
                            "check": ["test -f made.txt"],
                        },
                    }
                ],
            )
        )
    )
    target = evals.SessionTarget(suite, model=MODEL, keep=True)

    run = await target.arun(WRITES)

    assert run.tool_executions == [] and run.iterations == 0
    assert [(check.command, check.passed) for check in run.checks] == [
        ("echo first > first.txt", True),
        ("echo no >&2; exit 4", False),
    ]
    assert run.message == f"{evals.SETUP_FAILED} echo no >&2; exit 4\n    no\n    exit 4"
    assert run.kept is not None and (run.kept / "first.txt").exists()
    assert not (run.kept / "made.txt").exists()


async def test_a_session_that_cannot_start_is_a_failed_run(shop: Path, work: Path) -> None:
    target = evals.SessionTarget(evals.load(str(shop)), model="nosuchprovider:model")

    run = await target.arun(WRITES)

    assert run.error and run.message.startswith(f"{evals.RUN_FAILED} ")
    assert run.tool_executions == []
    # The checks still ran, and say what is missing.
    assert [check.passed for check in run.checks] == [False, True]


async def test_a_mode_that_asks_refuses_what_the_case_needs(shop: Path, work: Path) -> None:
    target = evals.SessionTarget(evals.load(str(shop)), model=MODEL, mode="default")

    run = await target.arun(WRITES)

    (wrote,) = run.tool_executions
    assert json.loads(wrote.result or "") == {"status": "held_for_approval"}
    assert f"{evals.FAILED} " in run.message


# --------------------------------------------------------------- the suite --


async def test_a_suite_is_graded_by_the_sdk_and_held_to_a_gate(shop: Path, work: Path) -> None:
    suite = evals.load(str(shop))

    outcome = await evals.run(suite, model=MODEL)

    report = outcome.report
    assert (report.total_cases, report.passed, report.failed) == (2, 1, 1)
    passed, failed = report.results
    assert (passed.case_name, passed.passed, passed.score) == ("writes-a-file", True, 1.0)
    assert passed.tools_called == ["write"] and passed.checks["tool_called:write"] is True
    assert failed.case_name == "does-nothing" and failed.passed is False
    assert failed.checks == {
        f"output_contains:{evals.PASSED} test -f made.txt": False,
        f"output_not_contains:{evals.FAILED}": False,
        f"output_not_contains:{evals.SETUP_FAILED}": True,
        f"output_not_contains:{evals.RUN_FAILED}": True,
    }
    # Every case passes, unless a gate says otherwise.
    assert outcome.gate.passed is False and "pass rate" in outcome.gate.reasons[0]
    assert [run.case for run in outcome.runs] == ["writes-a-file", "does-nothing"]
    assert list(work.iterdir()) == []

    easier = await evals.run(suite, model=MODEL, gate=EvalGate(min_pass_rate=0.5))
    assert easier.gate.passed is True


async def test_a_case_that_passed_before_and_fails_now_is_a_regression(
    shop: Path, work: Path, tmp_path: Path
) -> None:
    suite = evals.load(str(shop)).only(names=["writes-a-file"])
    before = await evals.run(suite, model=MODEL)
    assert before.gate.passed
    saved = before.report.save(tmp_path / "before.json")

    # The same suite, with a session that may not write.
    now = await evals.run(
        suite,
        model=MODEL,
        mode="default",
        gate=EvalGate(min_pass_rate=0.0, no_regressions=True),
        baseline=evals.read_report(saved),
    )

    assert now.report.passed == 0
    assert now.gate.passed is False and "writes-a-file" in " ".join(now.gate.reasons)
    with pytest.raises(evals.SuiteError, match="is not a saved report"):
        evals.read_report(shop / "cases.json")
    with pytest.raises(evals.SuiteError, match="cannot be read"):
        evals.read_report(tmp_path / "missing.json")


async def test_a_case_that_runs_past_its_time_is_stopped_and_nothing_is_left(
    tmp_path: Path, work: Path
) -> None:
    root = suite_in(
        tmp_path / "long",
        [
            {
                "name": "takes-too-long",
                "prompt": "slow",
                "max_duration_ms": 6000,
                "metadata": {"check": "true"},
            }
        ],
    )
    started = time.perf_counter()

    outcome = await evals.run(evals.load(str(root)), model=MODEL)

    (result,) = outcome.report.results
    assert result.passed is False and "timed out" in (result.error or "")
    assert time.perf_counter() - started < 30, "the session was stopped, not waited for"
    assert outcome.gate.passed is False
    # The session that was stopped closes behind the report: give it a moment.
    for _ in range(100):
        if not list(work.iterdir()):
            break
        await asyncio.sleep(0.1)
    assert list(work.iterdir()) == []
    assert not sessions_root().exists() or list(sessions_root().iterdir()) == []


async def test_what_the_sdk_asks_of_a_case_is_asked_of_a_session(
    tmp_path: Path, work: Path
) -> None:
    suite = evals.load(
        str(
            suite_in(
                tmp_path / "s",
                [
                    {
                        "name": "must-not-write",
                        "prompt": WRITES,
                        "forbidden_tools": ["write"],
                        "max_iterations": 50,
                    }
                ],
            )
        )
    )

    outcome = await evals.run(suite, model=MODEL)

    (result,) = outcome.report.results
    assert result.passed is False
    assert result.checks["forbidden_tool:write"] is False
    assert result.checks["within_iteration_budget"] is True


def test_the_cost_of_a_suite_is_what_its_sessions_cost(shop: Path) -> None:
    suite = evals.load(str(shop))
    report = EvalCase  # only the runs are read
    runs = [
        evals.Run(case="a", metrics=evals.Metrics(10, 0.25)),
        evals.Run(case="b", metrics=evals.Metrics(10, None)),
        evals.Run(case="c", metrics=evals.Metrics(10, 0.5)),
    ]
    assert evals.Outcome(suite, report, report, runs).cost_usd == 0.75  # type: ignore[arg-type]
    assert evals.Outcome(suite, report, report, runs[1:2]).cost_usd is None  # type: ignore[arg-type]


# --------------------------------------------------------- the command line --


def test_the_command_lists_suites_and_cases(shop: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["eval", "--list"]) == 0
    assert "locus-sdk  (4 cases)" in capsys.readouterr().out

    assert cli.main(["eval", str(shop), "--list", "--tag", "files"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("writes-a-file  [files]\n    json ") and "does-nothing" not in out


def test_the_command_runs_a_suite_and_its_exit_status_is_the_gate(
    shop: Path, work: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    saved = tmp_path / "report.json"

    code = cli.main(["eval", str(shop), "-m", MODEL, "--report", str(saved)])

    said = capsys.readouterr()
    assert code == 1
    assert "Suite shop: 2 cases on demo:coder, in auto mode" in said.err
    assert "  writes-a-file: running" in said.err
    assert "2 of 2 commands passed" in said.err and "0 of 1 commands passed" in said.err
    assert " · 1 tool call · " in said.err and " · 0 tool calls · " in said.err
    assert "pass  writes-a-file  score 1.00" in said.out
    assert "FAIL  does-nothing  score 0.50" in said.out
    assert "      $ test -f made.txt\n        exit 1" in said.out
    assert "1 of 2 passed · average score 0.75" in said.out
    assert f"Report saved to {saved}" in said.out
    assert "Not passed: pass rate 0.50 below 1.00" in said.out
    assert evals.read_report(saved).total_cases == 2

    # One case, a gate it clears, a Markdown report, and the report itself as JSON.
    page = tmp_path / "report.md"
    code = cli.main(
        ["eval", str(shop), "-m", MODEL, "--case", "writes-a-file", "--report", str(page), "--json"]
    )
    said = capsys.readouterr()
    assert code == 0
    assert json.loads(said.out)["passed"] == 1
    assert "| writes-a-file | pass | 1.00 |" in page.read_text(encoding="utf-8")

    assert cli.main(["eval", str(shop), "-m", MODEL, "--min-pass-rate", "0.5"]) == 0
    capsys.readouterr()


def test_the_command_runs_each_case_again_side_by_side_and_keeps_the_folders(
    shop: Path, work: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = ["eval", str(shop), "-m", MODEL, "--case", "writes-a-file"]

    code = cli.main([*one, "--repeats", "2", "--jobs", "2", "--keep"])

    said = capsys.readouterr()
    lines = said.err.splitlines()
    assert code == 0
    assert lines[0] == "Suite shop: 1 case on demo:coder, in auto mode"
    # Two runs of the one case, the second started before the first ended.
    assert lines[1:3] == ["  writes-a-file: running"] * 2
    assert sum("writes-a-file: ended" in line for line in lines) == 2
    kept = [Path(line.removeprefix("    kept in ")) for line in lines if "kept in" in line]
    assert len(kept) == 2 and sorted(kept) == sorted(work.resolve().iterdir())
    for folder in kept:
        assert (folder / "made.txt").read_text(encoding="utf-8") == "made by the session\n"
    assert "1 of 1 passed" in said.out, "a case run twice is one case of the report"

    # Without --keep nothing is left, and without --jobs one run ends before the next starts.
    for folder in kept:
        shutil.rmtree(folder)
    assert cli.main([*one, "--repeats", "2"]) == 0
    lines = capsys.readouterr().err.splitlines()
    assert [line.split(": ")[1].split(" ")[0] for line in lines[1:]] == [
        "running",
        "ended",
        "running",
        "ended",
    ]
    assert list(work.iterdir()) == []


def test_the_command_takes_the_mode_and_the_effort_of_the_sessions(
    shop: Path, work: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    started: list[dict[str, Any]] = []
    real = Session.create

    async def create(**given: Any) -> Session:
        started.append(given)
        return await real(**given)

    monkeypatch.setattr(Session, "create", create)
    one = ["eval", str(shop), "-m", MODEL, "--case", "writes-a-file"]

    assert cli.main([*one, "--effort", "high"]) == 0
    assert "in auto mode" in capsys.readouterr().err
    assert (started[-1]["mode"], started[-1]["effort"]) == ("auto", "high")

    # A mode that asks, with nobody to ask: the session may not write, and the case fails.
    assert cli.main([*one, "--mode", "default"]) == 1
    said = capsys.readouterr()
    assert "Suite shop: 1 case on demo:coder, in default mode" in said.err
    assert "FAIL  writes-a-file" in said.out and "Not passed: pass rate 0.00" in said.out
    assert (started[-1]["mode"], started[-1]["effort"]) == ("default", None)


def test_the_command_fails_a_case_that_passed_in_the_baseline(
    shop: Path, work: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = tmp_path / "before.json"
    one = ["eval", str(shop), "--model", MODEL, "--case", "writes-a-file"]
    assert cli.main([*one, "--report", str(before)]) == 0
    worse = [*one, "--mode", "default", "--min-pass-rate", "0"]
    capsys.readouterr()

    assert cli.main(worse) == 0, "no share of the cases has to pass, and nothing to compare with"
    capsys.readouterr()
    assert cli.main([*worse, "--baseline", str(before)]) == 1
    assert "Not passed: regressed against the baseline: writes-a-file" in capsys.readouterr().out

    # The same result as the baseline is no regression.
    assert cli.main([*one, "--baseline", str(before)]) == 0
    capsys.readouterr()


def test_the_command_says_what_it_cannot_run(
    shop: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["eval", "nothing-here"]) == 2
    assert "no suite at nothing-here" in capsys.readouterr().err

    assert cli.main(["eval", str(shop), "--case", "missing"]) == 2
    assert "no case named missing" in capsys.readouterr().err

    assert cli.main(["eval", str(shop), "--baseline", str(shop / "nope.json")]) == 2
    assert "cannot be read" in capsys.readouterr().err

    assert cli.main(["eval", str(shop), "-m", "nosuchprovider:model"]) == 2
    assert capsys.readouterr().err.startswith("locus: ")

    for bad in (
        ["eval"],
        ["eval", str(shop), "--repeats", "0"],
        ["eval", str(shop), "--mode", "bypass"],
    ):
        with pytest.raises(SystemExit) as stopped:
            cli.main(bad)
        assert stopped.value.code == 2
    capsys.readouterr()


# ------------------------------------------- the suite that comes with it --

AGENT = '''
from locus import Agent, tool

CITIES = {"denver": 1609, "la paz": 3640}


@tool(read_only=True)
def convert_temperature(value: float, from_unit: str) -> dict:
    """Convert a temperature between Celsius and Fahrenheit.

    Args:
        value: The temperature.
        from_unit: C or F.
    """
    if from_unit.upper().startswith("C"):
        return {"celsius": value, "fahrenheit": value * 9 / 5 + 32}
    return {"fahrenheit": value, "celsius": (value - 32) * 5 / 9}


@tool(read_only=True)
def city_elevation(city: str) -> dict:
    """The elevation of a city.

    Args:
        city: The city's name.
    """
    return {"city": city, "elevation_m": CITIES[city.lower()]}


def build_agent(model=None):
    return Agent(
        model=model or "oci:openai.gpt-5.5",
        tools=[convert_temperature, city_elevation],
        system_prompt="Answer with the tools.",
        reflexion=False,
        grounding=False,
    )
'''

GRAPH = """
from locus.multiagent import END, START, StateGraph

WORDS = {
    "billing": ("invoice", "charge", "payment", "refund"),
    "technical": ("error", "crash", "bug", "login"),
}


def classify(state):
    text = state["ticket"].lower()
    for category, words in WORDS.items():
        if any(word in text for word in words):
            return {"category": category}
    return {"category": "other"}


def step(name):
    def handle(state):
        return {"handled_by": name}

    return handle


def summarize(state):
    return {"summary": f"{state['category']} ticket handled by {state['handled_by']}"}


def build_graph():
    graph = StateGraph(name="tickets")
    graph.add_node("classify", classify)
    graph.add_node("summarize", summarize)
    for name in ("billing", "technical", "other"):
        graph.add_node(name, step(name))
        graph.add_edge(name, "summarize")
    graph.add_edge(START, "classify")
    routes = {name: name for name in ("billing", "technical", "other")}
    graph.add_conditional_edges("classify", lambda state: state["category"], routes)
    graph.add_edge("summarize", END)
    return graph


def run_ticket(text):
    return dict(build_graph().run_sync({"ticket": text}))
"""

ANSWER = """\
# The parts

```python
from locus import Agent
from locus.memory import LLMMemoryManager
from locus.control import gate_tool, ControlPolicy
from locus.evaluation import EvalCase, EvalRunner
```

Memory is `locus.memory`, approval is `locus.control` and scoring is `locus.evaluation`.
"""

FIXED = """
    if item not in STOCK:
        raise ValueError(f"{item} is not stocked")
    if quantity <= 0 or quantity > STOCK[item]:
        raise ValueError(f"only {STOCK[item]} of {item} in stock")
    STOCK[item] = STOCK[item] - quantity
"""


def checked(folder: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Run one check of the suite that comes with Locus Code, as a case does: files in, then it."""
    suite = evals.load("locus-sdk")
    shutil.copytree(suite.root / "checks", folder, dirs_exist_ok=True)
    # -B: no bytecode cache. A test rewrites a module within the same second and at the
    # same size, and Python would run the cached old version of it.
    command = [sys.executable, "-B", script]
    return subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False)


def test_the_agent_check_takes_an_agent_that_works_and_no_other(tmp_path: Path) -> None:
    missing = checked(tmp_path, "check_agent.py")
    assert missing.returncode != 0

    (tmp_path / "agent.py").write_text(AGENT, encoding="utf-8")
    done = checked(tmp_path, "check_agent.py")
    assert done.returncode == 0, done.stdout + done.stderr

    (tmp_path / "agent.py").write_text(AGENT.replace('"denver": 1609', '"denver": 1600'))
    wrong = checked(tmp_path, "check_agent.py")
    assert wrong.returncode != 0 and "Denver is at 1609 metres" in wrong.stderr


def test_the_workflow_check_takes_a_graph_that_routes_and_no_other(tmp_path: Path) -> None:
    (tmp_path / "ticket_graph.py").write_text(GRAPH, encoding="utf-8")
    undrawn = checked(tmp_path, "check_graph.py")
    assert undrawn.returncode != 0 and "GRAPH.md was written" in undrawn.stderr

    (tmp_path / "GRAPH.md").write_text(
        "```mermaid\ngraph TD\n classify --> billing\n classify --> technical\n"
        " classify --> other\n```\n",
        encoding="utf-8",
    )
    done = checked(tmp_path, "check_graph.py")
    assert done.returncode == 0, done.stdout + done.stderr

    (tmp_path / "ticket_graph.py").write_text(GRAPH.replace('"refund")', '"refund", "hours")'))
    wrong = checked(tmp_path, "check_graph.py")
    assert wrong.returncode != 0 and "is other, not billing" in wrong.stderr


def test_the_answer_check_takes_imports_that_exist_and_no_other(tmp_path: Path) -> None:
    (tmp_path / "ANSWER.md").write_text(ANSWER, encoding="utf-8")
    done = checked(tmp_path, "check_answer.py")
    assert done.returncode == 0, done.stdout + done.stderr

    (tmp_path / "ANSWER.md").write_text(
        ANSWER.replace("EvalCase, EvalRunner", "EvalCase, EvalWizard"), encoding="utf-8"
    )
    wrong = checked(tmp_path, "check_answer.py")
    assert wrong.returncode != 0 and "locus.evaluation has EvalWizard" in wrong.stderr


def test_the_fix_check_fails_on_the_starting_files_and_takes_the_fix(tmp_path: Path) -> None:
    start = evals.load("locus-sdk").root / "start" / "fix-a-tool"
    shutil.copytree(start, tmp_path, dirs_exist_ok=True)
    unfixed = checked(tmp_path, "check_fix.py")
    assert unfixed.returncode != 0 and "reserving 10 of 2 widgets fails" in unfixed.stderr

    source = (tmp_path / "inventory.py").read_text(encoding="utf-8")
    broken = "    STOCK[item] = STOCK[item] - quantity\n"
    assert broken in source
    (tmp_path / "inventory.py").write_text(
        source.replace(broken, FIXED.lstrip("\n")), encoding="utf-8"
    )
    done = checked(tmp_path, "check_fix.py")
    assert done.returncode == 0, done.stdout + done.stderr
