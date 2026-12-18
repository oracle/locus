# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus-code`` command: one prompt without the interface, and the subcommands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import SRC
from locus_code import cli


def run(
    home: Path, cwd: Path, *args: str, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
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
        input=stdin,
        stdin=subprocess.DEVNULL if stdin is None else None,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_one_prompt_prints_the_answer_and_the_tool_activity(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "read README.md", "-m", "demo:coder")

    assert done.returncode == 0, done.stderr
    assert "`README.md` has 3 lines" in done.stdout
    assert "Read(README.md)" in done.stderr, "what the agent did goes to standard error"


def test_quiet_keeps_standard_error_empty(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "read README.md", "-m", "demo:coder", "--quiet")

    assert done.returncode == 0
    assert done.stderr == ""


def test_a_change_is_refused_when_nobody_can_approve_it(home: Path, project: Path) -> None:
    done = run(
        home, project, "-p", "write notes.txt", "-m", "demo:coder", "--output-format", "json"
    )

    result = json.loads(done.stdout)
    assert done.returncode == 0
    assert result["type"] == "result"
    assert result["isError"] is False
    assert not (project / "notes.txt").exists()


def test_auto_mode_lets_the_change_through(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "write notes.txt", "-m", "demo:coder", "--mode", "auto")

    assert done.returncode == 0, done.stderr
    assert (project / "notes.txt").is_file()


def test_stream_json_prints_one_event_a_line_and_ends_with_the_result(
    home: Path, project: Path
) -> None:
    done = run(
        home,
        project,
        "-p",
        "read README.md",
        "-m",
        "demo:coder",
        "--output-format",
        "stream-json",
    )

    events = [json.loads(line) for line in done.stdout.splitlines()]
    kinds = {event["type"] for event in events}
    assert {"text", "tool", "result"} <= kinds
    assert events[-1]["type"] == "result"
    assert events[-1]["stopReason"] == "end_turn"


def test_piped_input_alone_is_the_prompt(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "-m", "demo:coder", "--quiet", stdin="echo from the pipe")

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "from the pipe"


def test_piped_input_follows_a_prompt_given_as_an_argument(home: Path, project: Path) -> None:
    done = run(
        home, project, "-p", "echo the request", "-m", "demo:coder", "--quiet", stdin="the diff"
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["the", "request", "the", "diff"]


def test_no_prompt_at_all_is_a_usage_error(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "-m", "demo:coder")

    assert done.returncode == 2
    assert "needs a prompt" in done.stderr


def test_a_failed_run_exits_1_and_says_why_once(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "crash", "-m", "demo:coder")

    assert done.returncode == 1
    assert done.stderr.count("the demo model was asked to fail") == 1


def test_an_unknown_model_is_explained_before_anything_runs(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "hello", "-m", "nowhere:nothing")

    assert done.returncode == 2
    assert "nowhere" in done.stderr


def test_continue_picks_up_the_last_session_of_the_directory(home: Path, project: Path) -> None:
    first = run(
        home, project, "-p", "read README.md", "-m", "demo:coder", "--output-format", "json"
    )
    second = run(home, project, "-p", "echo again", "-c", "--output-format", "json")

    assert json.loads(second.stdout)["sessionId"] == json.loads(first.stdout)["sessionId"]


def test_sessions_lists_what_was_saved(home: Path, project: Path) -> None:
    made = run(home, project, "-p", "read README.md", "-m", "demo:coder", "--output-format", "json")
    listed = run(home, project, "sessions", "--json")

    sessions = json.loads(listed.stdout)
    assert [s["sessionId"] for s in sessions] == [json.loads(made.stdout)["sessionId"]]


def test_the_interface_needs_the_built_client_and_says_how_to_get_it(
    home: Path, project: Path, tmp_path: Path
) -> None:
    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        PYTHONPATH=str(SRC),
        LOCUS_CODE_CLIENT=str(tmp_path / "absent.js"),
    )
    done = subprocess.run(
        [sys.executable, "-m", "locus_code", "-m", "demo:coder"],
        cwd=project,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert done.returncode == 2
    assert "npm run bundle:py" in done.stderr


def test_version(home: Path, project: Path) -> None:
    done = run(home, project, "--version")

    assert done.returncode == 0
    assert done.stdout.strip().startswith("locus-code 0.")


def test_the_debugger_signal_is_turned_off_where_node_can() -> None:
    assert cli.node_flags(None) == []
    assert cli.node_flags((22, 13)) == []
    assert cli.node_flags((22, 14)) == ["--disable-sigusr1"]
    assert cli.node_flags((23, 6)) == []
    assert cli.node_flags((23, 7)) == ["--disable-sigusr1"]
    assert cli.node_flags((24, 0)) == ["--disable-sigusr1"]
