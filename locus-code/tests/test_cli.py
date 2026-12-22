# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus`` command: one prompt without the interface, the subcommands, the shared name."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import SRC
from locus_code import cli, mark
from locus_code.cli import entry, firstrun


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
    assert re.fullmatch(r"Locus Code 0\.\S+ \(Locus SDK \d\S+\)", done.stdout.strip())


# ------------------------------------------------- one name, two programs --
#
# The Locus SDK installs a `locus` command of its own. Locus Code shares the
# name: the SDK's subcommands stay the SDK's, everything else is Locus Code.


def test_a_line_is_locus_code_unless_it_starts_with_a_command_of_the_sdk() -> None:
    assert cli.route([]) == ("code", [])
    assert cli.route(["-p", "what is here"]) == ("code", ["-p", "what is here"])
    assert cli.route(["--model", "demo:coder"]) == ("code", ["--model", "demo:coder"])
    assert cli.route(["fix the failing test"]) == ("code", ["fix the failing test"])
    # A prompt written without quotes, whose first word is no command of anyone.
    assert cli.route(["fix", "the", "test"]) == ("code", ["fix", "the", "test"])
    for own in ("login", "logout", "sessions", "worktree", "doctor", "acp"):
        assert cli.route([own, "x"]) == ("code", [own, "x"])

    for theirs in ("run", "serve", "codex", "deploy", "approvals"):
        assert cli.route([theirs, "x"]) == ("sdk", [theirs, "x"])


def test_eval_is_the_sdk_s_and_locus_code_s_own_is_reached_through_code() -> None:
    assert cli.route(["eval", "suite.yaml"]) == ("sdk", ["eval", "suite.yaml"])
    assert cli.route(["code", "eval", "locus-sdk"]) == ("code", ["eval", "locus-sdk"])
    assert cli.route(["code"]) == ("code", [])
    assert cli.route(["code", "run the tests"]) == ("code", ["run the tests"])


def test_the_two_programs_share_no_other_word() -> None:
    # A command added to either side that the other already has would be
    # hidden by the routing: it has to be named in SHARED, on purpose.
    theirs = cli.sdk_commands()
    assert {"run", "serve", "eval"} <= theirs, "the SDK's commands are read from its own parser"
    assert set(cli.COMMANDS) & theirs == set(cli.SHARED)
    assert cli.OWN not in theirs and cli.OWN not in cli.COMMANDS


def test_the_sdk_s_commands_are_handed_to_the_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    import locus.cli as sdk

    seen: list[list[str]] = []

    def sdk_main(argv: list[str]) -> int:
        seen.append(list(argv))
        return 7

    monkeypatch.setattr(sdk, "main", sdk_main)

    assert cli.locus(["policy", "lint", "policy.yaml"]) == 7
    assert seen == [["policy", "lint", "policy.yaml"]]


def test_everything_else_under_the_name_is_locus_code(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)

    assert cli.locus(["code", "doctor"]) in (0, 1)
    assert capsys.readouterr().out.startswith("Locus Code 0.")
    assert cli.locus(["sessions"]) == 0
    capsys.readouterr()

    with pytest.raises(SystemExit) as stopped:
        cli.locus(["--help"])
    said = " ".join(capsys.readouterr().out.split())
    assert stopped.value.code == 0
    assert said.startswith("usage: locus ")
    # The help of the shared name says the SDK's commands are there too.
    assert "The Locus SDK's own commands are here too" in said and "serve" in said

    # The same program under its other name knows nothing of the sharing.
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "The Locus SDK's own commands" not in " ".join(capsys.readouterr().out.split())
    assert cli.main(["code", "sessions"]) == 0


def test_both_names_are_installed_by_the_package() -> None:
    import tomllib

    scripts = tomllib.loads((SRC.parent / "pyproject.toml").read_text())["project"]["scripts"]

    assert scripts == {"locus": "locus_code.cli:locus", "locus-code": "locus_code.cli:main"}


# ------------------------------------------------------------- a first run --


class Tty:
    """A stream that says it is a terminal."""

    def isatty(self) -> bool:
        return True

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None


def first_run(monkeypatch: pytest.MonkeyPatch, endings: list[str]) -> list[list[str]]:
    """Make the sign-in end the way ``endings`` say, one after another."""
    asked: list[list[str]] = []

    def sign_in(argv: list[str], *, back: bool = False) -> tuple[int, str]:
        assert back, "in a first run, a question left empty goes back to the providers"
        asked.append(argv)
        ended = endings[min(len(asked), len(endings)) - 1]
        return (0 if ended == "done" else 1), ended

    monkeypatch.setattr(firstrun, "_sign_in", sign_in)
    return asked


def test_a_first_run_welcomes_and_goes_on_once_signed_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = first_run(monkeypatch, ["done"])

    assert cli._first_run() == 0

    said = capsys.readouterr().out
    assert "Welcome to Locus Code" in said and "connect a model" in said
    assert said.index("Welcome to Locus Code") < said.index("You are set")
    assert "/init" in said and "Shift+Tab" in said
    assert asked == [[]]


def test_a_sign_in_that_fails_is_tried_again_and_does_not_end_the_program(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A profile that does not exist, a browser sign-in that was closed: the
    # person is back at the choice, not back at the shell.
    asked = first_run(monkeypatch, ["failed", "failed", "done"])

    assert cli._first_run() == 0

    said = capsys.readouterr().out
    assert len(asked) == 3 and said.count("That did not work") == 2 and "You are set" in said


def test_a_provider_left_half_way_offers_the_providers_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # The wrong provider was chosen and its key question left empty: that is a
    # step back, not the end of the first run.
    asked = first_run(monkeypatch, ["left", "done"])

    assert cli._first_run() == 0

    said = capsys.readouterr().out
    assert len(asked) == 2 and "You are set" in said
    assert said.count("Choose another way to connect, or leave empty to stop.") == 1
    assert "That did not work" not in said


def test_a_cancelled_first_run_says_how_to_come_back(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = first_run(monkeypatch, ["failed", "cancelled"])

    assert cli._first_run() == 2

    said = capsys.readouterr().out
    assert len(asked) == 2 and "You are set" not in said
    assert "Run `locus` again" in said and "locus --model demo:coder" in said


def test_a_first_run_does_not_ask_for_ever(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = first_run(monkeypatch, ["failed"])

    assert cli._first_run() == 2
    assert len(asked) == cli.FIRST_RUN_TRIES
    capsys.readouterr()


def test_the_welcome_and_the_banner_give_the_same_official_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    banner = (SRC.parent / "client" / "src" / "ui" / "banner.ts").read_text(encoding="utf-8")
    assert f'OFFICIAL_NAME = "{cli.OFFICIAL}"' in banner
    assert cli.OFFICIAL == "Oracle Generative AI \u2013 Multi-Agent Locus SDK"

    monkeypatch.setenv("NO_COLOR", "1")
    cli._welcome()
    said = [line.strip() for line in capsys.readouterr().out.splitlines()]
    # The name first, and the official name on the line under it.
    name = next(index for index, line in enumerate(said) if line.endswith("Welcome to Locus Code"))
    assert said[name + 1].endswith(cli.OFFICIAL)


def test_the_welcome_draws_the_mark_where_the_terminal_can(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_CTYPE", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(firstrun.shutil, "get_terminal_size", lambda: os.terminal_size((100, 30)))

    cli._welcome()
    wide = capsys.readouterr().out
    assert all(row.rstrip() in wide for row, _ in mark.ROWS) and "\x1b[" not in wide

    monkeypatch.setattr(firstrun.shutil, "get_terminal_size", lambda: os.terminal_size((40, 30)))
    cli._welcome()
    narrow = capsys.readouterr().out
    assert "Welcome to Locus Code" in narrow and mark.ROWS[2][0] not in narrow

    monkeypatch.setenv("LANG", "C")
    monkeypatch.setattr(firstrun.shutil, "get_terminal_size", lambda: os.terminal_size((100, 30)))
    cli._welcome()
    assert mark.ROWS[2][0] not in capsys.readouterr().out


def test_the_mark_is_the_one_of_the_terminal_client() -> None:
    source = (SRC.parent / "client" / "src" / "render" / "mark.ts").read_text(encoding="utf-8")
    rows = re.findall(r'\{ text: "([^"]*)", colour: "([^"]*)" \}', source)

    assert tuple(rows) == mark.ROWS
    assert all(len(text) == len(colour) == mark.WIDTH for text, colour in mark.ROWS)
    assert mark.lines(colour=False) == [text for text, _ in mark.ROWS]
    red = mark.lines(colour=True)
    assert red[0] == mark.ROWS[0][0], "a row with no red cell carries no colour code"
    assert mark.RED in red[2] and mark.RESET in red[2]
    assert red[2].replace(mark.RED, "").replace(mark.RESET, "") == mark.ROWS[2][0]


def test_an_interface_that_cannot_start_is_said_before_any_question(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Node.js missing: said first. A person does not sign in to learn it after.
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "stdin", Tty())
    monkeypatch.setattr(sys, "stdout", Tty())
    monkeypatch.setattr(entry, "_nothing_connected", lambda cwd: True)
    monkeypatch.setattr(entry, "interface", lambda: ("", "locus: Node.js 22 or newer is needed"))

    def never() -> int:
        raise AssertionError("the sign-in was started")

    monkeypatch.setattr(entry, "_first_run", never)

    assert cli.main([]) == 2
    assert "Node.js 22 or newer" in capsys.readouterr().err


def test_a_first_run_that_ends_signed_in_starts_the_interface(
    home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)
    monkeypatch.setattr(sys, "stdin", Tty())
    monkeypatch.setattr(sys, "stdout", Tty())
    monkeypatch.setattr(entry, "_nothing_connected", lambda cwd: True)
    monkeypatch.setattr(entry, "interface", lambda: ("/usr/bin/node", ""))
    started: list[Any] = []
    monkeypatch.setattr(entry, "_interactive", lambda *given: started.append(given) or 0)

    monkeypatch.setattr(entry, "_first_run", lambda: 2)
    assert cli.main([]) == 2 and started == []

    monkeypatch.setattr(entry, "_first_run", lambda: 0)
    assert cli.main([]) == 0 and len(started) == 1


def test_the_debugger_signal_is_turned_off_where_node_can() -> None:
    assert cli.node_flags(None) == []
    assert cli.node_flags((22, 13)) == []
    assert cli.node_flags((22, 14)) == ["--disable-sigusr1"]
    assert cli.node_flags((23, 6)) == []
    assert cli.node_flags((23, 7)) == ["--disable-sigusr1"]
    assert cli.node_flags((24, 0)) == ["--disable-sigusr1"]
