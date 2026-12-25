# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``locus`` command: one prompt without the interface, the subcommands, the shared name."""

from __future__ import annotations

import json
import os
import re
import shlex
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


def test_a_command_that_only_reports_prints_what_it_reported(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "/mcp list", "-m", "demo:coder")

    assert done.returncode == 0, done.stderr
    assert done.stdout == "MCP servers\nNone is set. /mcp add adds one.\n"
    assert done.stderr == "", "the answer of the command is not also a note"


def test_quiet_still_prints_what_a_command_reported(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "/skills", "-m", "demo:coder", "--quiet")

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("Skills: "), "it is the answer, and the answer is never left out"


def test_the_result_object_carries_what_a_command_reported(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "/mcp list", "-m", "demo:coder", "--output-format", "json")

    result = json.loads(done.stdout)
    assert done.returncode == 0, done.stderr
    assert result["result"] == "MCP servers\nNone is set. /mcp add adds one."
    assert result["isError"] is False


def test_the_event_stream_has_the_notice_and_the_result_has_its_text(
    home: Path, project: Path
) -> None:
    done = run(
        home, project, "-p", "/mcp list", "-m", "demo:coder", "--output-format", "stream-json"
    )

    events = [json.loads(line) for line in done.stdout.splitlines()]
    notices = [event for event in events if event["type"] == "notice"]
    assert [notice["title"] for notice in notices] == ["MCP servers"]
    assert events[-1]["result"] == "MCP servers\nNone is set. /mcp add adds one."


def test_a_warning_from_a_command_is_not_its_answer(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "/nosuch", "-m", "demo:coder")

    assert done.stdout == "", "a pipe is not handed a warning as if it were the answer"
    assert "Unknown command /nosuch" in done.stderr


def test_a_command_that_is_a_prompt_prints_the_agent_s_answer_alone(
    home: Path, project: Path
) -> None:
    (home / "commands").mkdir()
    (home / "commands" / "lines.md").write_text("read README.md\n", encoding="utf-8")

    done = run(home, project, "-p", "/lines", "-m", "demo:coder", "--quiet")

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().startswith("`README.md` has 3 lines")


def test_what_the_session_says_while_the_agent_works_is_not_the_answer(
    home: Path, project: Path
) -> None:
    done = run(home, project, "-p", "/goal read README.md", "-m", "demo:coder", "--quiet")

    assert "Goal" not in done.stdout, "the notice that the goal is set stays out of the answer"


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
    assert re.fullmatch(r"Locus Code \d\S+ \(Locus SDK \d\S+\)", done.stdout.strip())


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
    assert set(cli.COMMANDS) & theirs == set(cli.SHARED) | set(cli.SHADOWED)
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
    assert re.match(r"Locus Code \d", capsys.readouterr().out)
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

    text = (SRC.parent / "pyproject.toml").read_text(encoding="utf-8")
    scripts = tomllib.loads(text)["project"]["scripts"]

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
    # On Windows it is the terminal naming itself that decides, not the locale.
    for name in mark.NAMED_ON_WINDOWS:
        monkeypatch.delenv(name, raising=False)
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
    monkeypatch.delenv("TERM")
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


@pytest.mark.parametrize(
    ("version", "kept"),
    [
        ((22, 0), False),
        ((22, 16), False),
        ((22, 17), True),
        ((22, 24), True),
        ((23, 11), False),
        ((24, 0), False),
        ((24, 2), True),
        ((25, 0), True),
        (None, True),
    ],
)
def test_a_node_that_loses_keys_in_a_windows_console_is_told_apart(
    version: tuple[int, int] | None, kept: bool
) -> None:
    from locus_code.cli import node

    assert node.keeps_keys(version) is kept


def test_on_windows_a_node_that_loses_keys_does_not_start_the_interface(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from locus_code.cli import node

    client = tmp_path / "cli.js"
    client.write_text("")
    monkeypatch.setenv("LOCUS_CODE_CLIENT", str(client))
    monkeypatch.setattr(node, "find_node", lambda: ("node", 22))
    monkeypatch.setattr(node, "node_version", lambda _: (22, 12))
    # Elsewhere the terminal hands the keys over itself.
    monkeypatch.setattr(node.sys, "platform", "darwin")
    assert node.interface() == ("node", "")
    monkeypatch.setattr(node.sys, "platform", "win32")
    found, why = node.interface()
    assert found == "" and "Node.js 22.12" in why and "22.17" in why and "locus -p" in why
    monkeypatch.setattr(node, "node_version", lambda _: (22, 17))
    assert node.interface() == ("node", "")


def test_the_debugger_signal_is_turned_off_where_node_can() -> None:
    assert cli.node_flags(None) == []
    assert cli.node_flags((22, 13)) == []
    assert cli.node_flags((22, 14)) == ["--disable-sigusr1"]
    assert cli.node_flags((23, 6)) == []
    assert cli.node_flags((23, 7)) == ["--disable-sigusr1"]
    assert cli.node_flags((24, 0)) == ["--disable-sigusr1"]


# ------------------------------------------------ every option, by its name --


def test_the_long_spellings_do_what_the_short_ones_do(home: Path, project: Path) -> None:
    as_json = ("--output-format", "json")
    first = run(home, project, "--print", "read README.md", "--model", "demo:coder", *as_json)
    again = run(home, project, "--print", "echo again", "--continue", *as_json)

    assert first.returncode == 0, first.stderr
    result = json.loads(first.stdout)
    assert result["model"] == "demo:coder"
    assert "`README.md` has 3 lines" in result["result"]
    assert json.loads(again.stdout)["sessionId"] == result["sessionId"]


@pytest.mark.parametrize("option", ["-r", "--resume"])
def test_resume_goes_on_with_the_session_that_is_named(
    home: Path, project: Path, tmp_path: Path, option: str
) -> None:
    first = run(
        home, project, "-p", "read README.md", "-m", "demo:coder", "--output-format", "json"
    )
    run(home, project, "-p", "echo a later one", "-m", "demo:coder")
    wanted = json.loads(first.stdout)["sessionId"]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    # By the start of its id, and from another folder: a session knows its own.
    again = run(home, elsewhere, "-p", "echo again", option, wanted[:8], "--output-format", "json")

    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout)["sessionId"] == wanted
    listed = json.loads(run(home, project, "sessions", "--json").stdout)
    assert {s["sessionId"]: s["turns"] for s in listed}[wanted] == 2


def test_resume_of_a_session_that_was_never_saved_is_refused(home: Path, project: Path) -> None:
    done = run(home, project, "-p", "echo hi", "-m", "demo:coder", "--resume", "deadbeef")

    assert done.returncode == 2
    assert done.stderr.strip() == "locus: no saved session deadbeef"
    assert done.stdout == ""


def test_cwd_names_the_folder_to_work_in(home: Path, project: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    done = run(home, elsewhere, "-p", "read README.md", "-m", "demo:coder", "--cwd", str(project))

    assert done.returncode == 0, done.stderr
    assert "`README.md` has 3 lines" in done.stdout
    (saved,) = json.loads(run(home, project, "sessions", "--json").stdout)
    assert saved["cwd"] == str(project.resolve())
    assert json.loads(run(home, elsewhere, "sessions", "--json").stdout) == []


def test_a_cwd_that_is_not_a_folder_is_refused(home: Path, project: Path) -> None:
    done = run(
        home, project, "-p", "echo hi", "-m", "demo:coder", "--cwd", str(project / "README.md")
    )

    assert done.returncode == 2
    assert done.stderr.strip() == f"locus: {(project / 'README.md').resolve()} is not a directory"


def test_debug_puts_the_log_of_a_run_on_standard_error(home: Path, project: Path) -> None:
    plain = run(home, project, "-p", "echo hi", "-m", "demo:coder", "--quiet")
    logged = run(home, project, "-p", "echo hi", "-m", "demo:coder", "--quiet", "--debug")

    assert plain.stderr == ""
    assert logged.returncode == 0 and logged.stdout == plain.stdout
    assert re.search(r"^\d{4}-\d\d-\d\d \S+ DEBUG \S+: ", logged.stderr, re.MULTILINE)


def test_the_short_spellings_of_version_and_help(home: Path, project: Path) -> None:
    assert run(home, project, "-v").stdout == run(home, project, "--version").stdout

    short, long = run(home, project, "-h"), run(home, project, "--help")
    assert short.returncode == 0 and short.stdout == long.stdout
    assert short.stdout.startswith("usage: locus ")
    for option in ("--print", "--model", "--mode", "--effort", "--resume", "--worktree", "--cwd"):
        assert option in short.stdout
    assert "'locus login' signs in to a model provider" in short.stdout


def test_skipping_permissions_lets_a_change_through_with_nobody_to_ask(
    home: Path, project: Path
) -> None:
    done = run(
        home, project, "-p", "write notes.txt", "-m", "demo:coder", "--dangerously-skip-permissions"
    )

    assert done.returncode == 0, done.stderr
    assert (project / "notes.txt").is_file()
    assert "Bypass permissions is on" in done.stderr, "said, where it is not asked"
    (saved,) = json.loads(run(home, project, "sessions", "--json").stdout)
    assert saved["mode"] == "bypass"


def test_sessions_lists_this_folder_s_and_all_lists_every_project_s(
    home: Path, project: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    assert run(home, project, "sessions").stdout == "No saved sessions for this directory.\n"
    assert run(home, project, "sessions", "--all").stdout == "No saved sessions.\n"
    here = run(home, project, "-p", "read README.md", "-m", "demo:coder", "--output-format", "json")
    there = run(home, other, "-p", "echo over there", "-m", "demo:coder", "--output-format", "json")
    here_id, there_id = (json.loads(done.stdout)["sessionId"] for done in (here, there))

    mine = run(home, project, "sessions").stdout.splitlines()
    assert len(mine) == 3 and mine[1:] == ["", "Resume one with:  locus --resume <id>"]
    assert re.fullmatch(rf"{here_id[:8]}  \S+Z    1 turns  read README.md", mine[0])

    every = run(home, project, "sessions", "--all").stdout
    assert f"read README.md  {project.resolve()}" in every
    assert f"echo over there  {other.resolve()}" in every
    listed = json.loads(run(home, project, "sessions", "--all", "--json").stdout)
    assert {s["sessionId"]: s["cwd"] for s in listed} == {
        here_id: str(project.resolve()),
        there_id: str(other.resolve()),
    }


async def test_acp_is_the_engine_on_standard_input_and_output(home: Path, project: Path) -> None:
    import asyncio

    from conftest import Wire

    env = dict(
        os.environ,
        LOCUS_CODE_HOME=str(home),
        LOCUS_CODE_DEMO_DELAY="0",
        LOCUS_CODE_OFFLINE="1",
        PYTHONPATH=str(SRC),
    )
    proc = await asyncio.create_subprocess_exec(
        *(sys.executable, "-m", "locus_code", "acp"),
        *("--model", "demo:coder", "--mode", "plan", "--effort", "high"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        limit=2**24,
    )
    wire = Wire(proc)
    try:
        hello = await wire.initialize()
        made = await wire.request("session/new", {"cwd": str(project), "mcpServers": []})
    finally:
        code, _ = await wire.close()

    assert hello["agentInfo"]["name"] == "locus-code"
    assert made["modes"]["currentModeId"] == "plan"
    status = made["_meta"]["locus"]
    assert (status["model"], status["mode"]) == ("demo:coder", "plan")
    assert code == 0


def test_acp_says_which_engine_it_is(home: Path, project: Path) -> None:
    done = run(home, project, "acp", "--version")

    assert done.returncode == 0
    assert re.fullmatch(r"locus-code engine \d\S+", done.stdout.strip())


@pytest.mark.parametrize(
    "command", ["acp", "sessions", "doctor", "login", "logout", "worktree", "eval", "upgrade"]
)
@pytest.mark.parametrize("option", ["-h", "--help"])
def test_every_command_explains_itself_and_does_nothing_else(
    home: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
    option: str,
) -> None:
    monkeypatch.chdir(project)

    with pytest.raises(SystemExit) as stopped:
        cli.main([command, option])

    said = capsys.readouterr()
    assert stopped.value.code == 0 and said.err == ""
    # Under the name it is typed by: ``locus acp``, not the module that answers.
    assert said.out.startswith("usage: locus ") and "\noptions:\n  -h, --help" in said.out
    assert list(home.iterdir()) == [] and sorted(p.name for p in project.iterdir()) == [
        "README.md",
        "src",
    ]


# --------------------------------------- the command line the client gets --


class Started(Exception):
    """The interface was started with this command line."""


def launch(monkeypatch: pytest.MonkeyPatch, project: Path, tmp_path: Path, *argv: str) -> list[str]:
    """The command line ``locus <argv>`` starts the terminal client with."""
    client = tmp_path / "client.js"
    client.write_text("", encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.setenv("LOCUS_CODE_CLIENT", str(client))
    monkeypatch.setattr(entry, "interface", lambda: ("/usr/bin/node", ""))
    monkeypatch.setattr(entry, "node_version", lambda node: (24, 0))
    monkeypatch.setattr(entry, "_nothing_connected", lambda cwd: False)

    def become(program: str, command: list[str]) -> None:
        assert program == command[0]
        raise Started(command)

    monkeypatch.setattr(entry.os, "execv", become)
    # Windows cannot become the client: there the same command line is run and waited for.
    monkeypatch.setattr(entry, "_wait_for_client", lambda command: become(command[0], command))
    with pytest.raises(Started) as started:
        cli.main(list(argv))
    command: list[str] = started.value.args[0]
    assert command[:3] == ["/usr/bin/node", "--disable-sigusr1", str(client)]
    return command[3:]


def engine_line(*options: str) -> str:
    """The engine's command line as one word: a path of Windows is quoted in it."""
    return shlex.join([sys.executable, "-P", "-m", "locus_code.engine", *options])


def test_the_interface_is_started_on_the_engine_of_this_install(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = launch(monkeypatch, project, tmp_path)

    assert given == ["--engine", engine_line(), "--cwd", str(project.resolve())]


def test_the_interface_is_given_every_option_of_the_command_line(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = launch(
        monkeypatch,
        project,
        tmp_path,
        *("-m", "demo:coder", "--mode", "plan", "--effort", "high"),
        *("--continue", "--debug", "fix", "the", "tests"),
    )

    engine = engine_line("--model", "demo:coder", "--mode", "plan", "--effort", "high")
    assert given == [
        *("--engine", engine),
        *("--cwd", str(project.resolve())),
        *("--model", "demo:coder"),
        *("--mode", "plan"),
        "--continue",
        "--debug",
        *("--", "fix the tests"),
    ]


def test_the_interface_is_told_which_session_to_resume_or_to_ask(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here = ["--cwd", str(project.resolve())]

    named = launch(monkeypatch, project, tmp_path, "-m", "demo:coder", "--resume", "abc123")
    assert named[2:] == [*here, "--model", "demo:coder", "--resume", "abc123"]

    asked = launch(monkeypatch, project, tmp_path, "-m", "demo:coder", "-r")
    assert asked[2:] == [*here, "--model", "demo:coder", "--resume"]


def test_the_interface_starts_in_bypass_when_permissions_are_skipped(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = launch(monkeypatch, project, tmp_path, "--dangerously-skip-permissions")

    assert given[:2] == ["--engine", engine_line("--mode", "bypass")]
    assert given[-2:] == ["--mode", "bypass"]


def test_the_interface_works_in_the_folder_named_by_cwd(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "other"
    other.mkdir()

    given = launch(monkeypatch, project, tmp_path, "--cwd", str(other))

    assert given[2:] == ["--cwd", str(other.resolve())]


def test_a_worktree_of_the_interface_is_finished_when_the_client_closes(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from conftest import git_init

    git_init(project)
    subprocess.run(["git", "add", "-A"], cwd=project, check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "start"],
        cwd=project,
        check=True,
    )

    given = launch(monkeypatch, project, tmp_path, "-m", "demo:coder", "-w", "try-it")

    made = Path(given[given.index("--cwd") + 1])
    assert made.is_dir() and made.name == "try-it" and made != project.resolve()
    assert given[-2] == "--at-exit"
    finish = [sys.executable, "-P", "-m", "locus_code", "worktree", "finish", str(made)]
    assert given[-1] == shlex.join(finish)
