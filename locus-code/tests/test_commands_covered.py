# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Everything a person can type has a test that runs it.

What can be typed is read from the source, not written down here a second
time: the ``/`` commands of the engine, the ``/`` commands the terminal client
answers itself, the options of ``locus``, its subcommands with their options,
and the options of the client program. The tables below name, for each of
them, the tests that run it and look at what it did.

This file fails when

* something can be typed and no table names a test for it: write the test,
  then add the line;
* a line names a test that is not there, or one that never mentions what it
  is listed for;
* a line is left for something that can no longer be typed.

A test is named ``<file>::<name>``: a test function for a Python file, the
title of an ``it(...)`` for a client test, and the scenario function for the
terminal driver (``client/test/e2e/smoke.py``), which runs the built client
in a pseudo-terminal.
"""

from __future__ import annotations

import argparse
import ast
import functools
import inspect
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from locus_code import cli
from locus_code.engine import commands
from locus_code.engine.session import turns
from locus_code.engine.views import CommandInfo

PACKAGE = Path(__file__).resolve().parents[1]
CLIENT = PACKAGE / "client"
DRIVER = "client/test/e2e/smoke.py"

# ------------------------------------------------- the tests of each thing --

SESSION = "tests/test_session.py"
LIFECYCLE = "tests/test_lifecycle.py"
LEDGER = "tests/test_ledger.py"
LEARN = "tests/test_learn.py"
SKILLS = "tests/test_skills.py"
SUGGEST = "tests/test_suggest.py"
CLI = "tests/test_cli.py"
LOGIN = "tests/test_login.py"
TERMINAL = "tests/test_login_terminal.py"
WORKTREE = "tests/test_worktree.py"
EVALS = "tests/test_evals.py"
EFFORT = "tests/test_effort.py"
BUDGET = "tests/test_budget.py"
UPGRADE = "tests/test_upgrade.py"
APP = "client/test/app.test.tsx"
ARGS = "client/test/args.test.ts"

#: The ``/`` commands of the engine: the ones it answers itself and the prompts it comes with.
ENGINE_COMMANDS: dict[str, list[str]] = {
    "/artifacts": [f"{LEDGER}::test_a_review_ends_with_findings_the_person_can_list"],
    "/autofix-pr": [f"{LEARN}::test_autofix_pr_is_a_prompt_a_schedule_can_run"],
    "/budget": [
        f"{BUDGET}::test_budget_shows_the_limit_raises_it_and_lifts_it",
        f"{BUDGET}::test_the_limit_of_a_session_is_kept_with_it",
        f"{BUDGET}::test_the_administrators_limit_is_not_changed_by_anyone",
    ],
    "/compact": [
        f"{SESSION}::test_compacting_a_short_conversation_is_an_answer_not_a_failure",
        "tests/test_keeper.py::test_compacting_looks_first_at_what_the_summary_would_leave_out",
    ],
    "/effort": [
        f"{EFFORT}::test_a_choice_holds_and_is_kept_for_the_next_session",
        f"{EFFORT}::test_a_word_that_is_not_a_level_changes_nothing",
        f"{APP}::picks an effort level from the list, and shows it from then on",
    ],
    "/export": ["tests/test_background.py::test_export_writes_the_conversation_as_markdown"],
    "/fork": [
        f"{LIFECYCLE}::test_a_fork_is_a_second_session_that_remembers_the_first",
        f"{LIFECYCLE}::test_there_is_nothing_to_fork_before_the_conversation_starts",
    ],
    "/goal": [
        "tests/test_goal.py::test_the_agent_is_sent_on_until_the_goal_is_met",
        "tests/test_goal.py::test_goal_alone_shows_it_and_clear_drops_it",
    ],
    "/init": [f"{SESSION}::test_init_asks_for_an_instructions_file_written_from_the_repository"],
    "/learn": [f"{LEARN}::test_learn_writes_a_skill_that_is_offered_from_the_next_message"],
    "/login": [
        f"{LOGIN}::test_login_inside_a_session_connects_a_provider_and_moves_to_it",
        f"{LOGIN}::test_login_can_be_left_and_can_stay_on_the_current_model",
    ],
    "/logout": [f"{LOGIN}::test_logout_inside_a_session"],
    "/mcp": [
        "tests/test_mcp_command.py::test_mcp_adds_a_program_tries_it_and_its_tools_join_the_session",
        "tests/test_mcp_command.py::test_mcp_alone_offers_the_servers_and_what_can_be_done_with_one",
        "tests/test_mcp_command.py::"
        "test_an_address_that_asks_for_a_sign_in_is_signed_in_to_in_the_browser",
    ],
    "/loop": [
        "tests/test_wake.py::test_a_loop_runs_now_and_again_at_its_interval",
        "tests/test_wake.py::test_loop_lists_and_ends_what_is_scheduled",
    ],
    "/memory": [
        "tests/test_keeper.py::test_memory_save_looks_now_and_says_what_it_found",
        "tests/test_keeper.py::test_memory_tidy_is_work_for_the_agent",
        "tests/test_memory.py::test_remember_has_the_agent_keep_the_note_it_was_given",
    ],
    "/remember": ["tests/test_memory.py::test_remember_has_the_agent_keep_the_note_it_was_given"],
    "/rename": [f"{LIFECYCLE}::test_a_session_is_listed_under_the_title_it_was_given"],
    "/review": [
        f"{LEDGER}::test_a_review_ends_with_findings_the_person_can_list",
        f"{LEDGER}::test_the_review_prompt_asks_for_the_report",
    ],
    "/rewind": [
        "tests/test_rewind.py::test_rewind_puts_back_the_conversation_and_the_files",
        "tests/test_rewind.py::test_a_turn_that_is_not_there_is_refused",
    ],
    "/sandbox": ["tests/test_shellbox.py::test_the_command_shows_it_and_switches_it"],
    "/suggest": [
        f"{SUGGEST}::test_suggest_chooses_the_model_and_later_sessions_keep_it",
        f"{SUGGEST}::test_suggest_alone_says_what_holds_and_what_to_choose",
        f"{SUGGEST}::test_suggest_refuses_a_model_that_cannot_be_used_or_one_a_file_decides",
        f"{APP}::picks the model that suggests the next message, and says what it costs",
    ],
    "/skills": [
        f"{SKILLS}::test_skills_lists_each_skill_with_where_it_comes_from",
        f"{SKILLS}::test_skills_says_so_when_there_are_none",
        f"{SKILLS}::test_a_skill_folder_that_does_not_load_is_listed_with_the_reason",
    ],
    "/swarm": [f"{SESSION}::test_swarm_makes_the_agent_the_lead_of_subagents_on_the_goal"],
    "/tasks": ["tests/test_background.py::test_a_background_subagent_is_stopped_by_name"],
    "/team": ["tests/test_teams.py::test_the_command_lists_runs_and_saves"],
    "/trust": [
        "tests/test_permissions.py::test_trust_puts_the_folders_settings_in_force",
        f"{LIFECYCLE}::test_trusting_mid_conversation_keeps_its_model",
    ],
    "/workflow": ["tests/test_workflows.py::test_the_command_lists_and_saves"],
    "/worktree": [
        f"{WORKTREE}::test_the_session_comes_back_and_keeps_or_removes_the_worktree",
        f"{WORKTREE}::test_moving_twice_and_leaving_what_was_not_entered_are_refused",
    ],
}

#: The ``/`` commands the terminal client answers itself (``client/src/app/commands.ts``).
CLIENT_COMMANDS: dict[str, list[str]] = {
    "/audit": [f"{APP}::counts the records of the audit log"],
    "/clear": [f"{APP}::starts over with /clear"],
    "/compact": [f"{APP}::says so when there is nothing to compact"],
    "/copy": [f"{APP}::copies the last answer with /copy, through the terminal"],
    "/cost": [f"{APP}::shows the tokens and the cost of the session with /cost"],
    "/exit": [f"{APP}::leaves with ctrl+d on an empty composer and with /exit"],
    "/help": [f"{APP}::moves through the menu with the arrows", f"{APP}::lists the key in /help"],
    "/mode": [
        f"{APP}::runs the command that was typed in full, not a longer one that shares its start",
        f"{APP}::sets the mode named after /mode, without a list",
    ],
    "/model": [
        f"{APP}::picks a model from the list",
        f"{APP}::sets the model named after /model, and resumes the session named after /resume",
    ],
    "/new": [f"{APP}::starts over with /new, as /clear does"],
    "/quit": [f"{APP}::leaves with /quit"],
    "/resume": [
        f"{APP}::resumes a session from the picker and replays it",
        f"{APP}::sets the model named after /model, and resumes the session named after /resume",
        "client/test/controller.test.ts::opens the session an id or its only prefix names",
    ],
    "/status": [f"{APP}::completes with tab and runs with enter"],
}

_LAUNCH = f"{CLI}::test_the_interface_is_given_every_option_of_the_command_line"
_LONG = f"{CLI}::test_the_long_spellings_do_what_the_short_ones_do"
_SHORT = f"{CLI}::test_the_short_spellings_of_version_and_help"
_RESUME = f"{CLI}::test_resume_goes_on_with_the_session_that_is_named"
_RESUME_LAUNCH = f"{CLI}::test_the_interface_is_told_which_session_to_resume_or_to_ask"

#: The options of ``locus`` (``locus_code.cli.parser``). ``<prompt>`` is the words after them.
LOCUS_OPTIONS: dict[str, list[str]] = {
    "<prompt>": [f"{CLI}::test_one_prompt_prints_the_answer_and_the_tool_activity", _LAUNCH],
    "-p": [f"{CLI}::test_one_prompt_prints_the_answer_and_the_tool_activity"],
    "--print": [_LONG],
    "-m": [
        f"{CLI}::test_one_prompt_prints_the_answer_and_the_tool_activity",
        f"{CLI}::test_an_unknown_model_is_explained_before_anything_runs",
        _LAUNCH,
    ],
    "--model": [_LONG],
    "--mode": [f"{CLI}::test_auto_mode_lets_the_change_through", _LAUNCH],
    "--effort": [
        f"{EFFORT}::test_the_level_of_the_command_line_reaches_the_session_of_one_prompt",
        _LAUNCH,
    ],
    "--budget": [
        f"{BUDGET}::test_the_limit_of_the_command_line_reaches_the_session_of_one_prompt",
        f"{BUDGET}::test_the_interface_is_started_under_the_limit_of_the_command_line",
        f"{BUDGET}::test_a_limit_nobody_can_read_starts_nothing",
    ],
    "--workspace": [
        "tests/test_remote.py::test_the_workspace_of_the_command_line_reaches_the_session_of_one_prompt",
        "tests/test_remote.py::test_an_address_that_is_not_one_starts_nothing",
    ],
    "--dangerously-skip-permissions": [
        f"{CLI}::test_skipping_permissions_lets_a_change_through_with_nobody_to_ask",
        f"{CLI}::test_the_interface_starts_in_bypass_when_permissions_are_skipped",
    ],
    "-c": [f"{CLI}::test_continue_picks_up_the_last_session_of_the_directory"],
    "--continue": [_LONG, _LAUNCH],
    "-r": [_RESUME, _RESUME_LAUNCH],
    "--resume": [
        _RESUME,
        _RESUME_LAUNCH,
        f"{CLI}::test_resume_of_a_session_that_was_never_saved_is_refused",
    ],
    "--output-format": [
        f"{CLI}::test_stream_json_prints_one_event_a_line_and_ends_with_the_result",
        f"{CLI}::test_a_change_is_refused_when_nobody_can_approve_it",
    ],
    "--quiet": [f"{CLI}::test_quiet_keeps_standard_error_empty"],
    "--json-schema": [
        "tests/test_output.py::test_the_schema_is_given_inline_or_as_a_file",
        "tests/test_output.py::test_the_option_is_for_runs_without_the_interface",
    ],
    "--cwd": [
        f"{CLI}::test_cwd_names_the_folder_to_work_in",
        f"{CLI}::test_a_cwd_that_is_not_a_folder_is_refused",
        f"{CLI}::test_the_interface_works_in_the_folder_named_by_cwd",
    ],
    "-w": [
        f"{WORKTREE}::test_a_run_that_changes_nothing_leaves_no_worktree_behind",
        f"{CLI}::test_a_worktree_of_the_interface_is_finished_when_the_client_closes",
    ],
    "--worktree": [f"{WORKTREE}::test_a_run_that_changes_something_keeps_its_worktree"],
    "--debug": [f"{CLI}::test_debug_puts_the_log_of_a_run_on_standard_error", _LAUNCH],
    "-v": [_SHORT],
    "--version": [f"{CLI}::test_version"],
    "-h": [_SHORT],
    "--help": [_SHORT],
}

_HELP = f"{CLI}::test_every_command_explains_itself_and_does_nothing_else"
_ACP = f"{CLI}::test_acp_is_the_engine_on_standard_input_and_output"
_ACP_LEVEL = f"{EFFORT}::test_the_engine_for_an_editor_is_started_at_the_level_of_its_command_line"
_SCRIPTED = f"{LOGIN}::test_login_from_a_script_takes_the_key_on_standard_input"
_SIGNED = f"{LOGIN}::test_status_logout_and_doctor_on_the_command_line"
_KEPT = f"{WORKTREE}::test_a_run_that_changes_something_keeps_its_worktree"
_FINISH = f"{WORKTREE}::test_the_command_the_client_runs_at_exit_finishes_a_worktree"
_SUITE = f"{EVALS}::test_the_command_runs_a_suite_and_its_exit_status_is_the_gate"
_CASES = f"{EVALS}::test_the_command_lists_suites_and_cases"
_AGAIN = f"{EVALS}::test_the_command_runs_each_case_again_side_by_side_and_keeps_the_folders"
_SESSIONS = f"{EVALS}::test_the_command_takes_the_mode_and_the_effort_of_the_sessions"
_BASELINE = f"{EVALS}::test_the_command_fails_a_case_that_passed_in_the_baseline"

#: The subcommands of ``locus`` and what each takes. ``-h`` and ``--help`` are listed for the
#: subcommand itself, not again for the commands under ``locus worktree``.
SUBCOMMANDS: dict[str, list[str]] = {
    "acp": [_ACP],
    "acp -h": [_HELP],
    "acp --help": [_HELP],
    "acp --model": [_ACP, _ACP_LEVEL],
    "acp --mode": [_ACP, _ACP_LEVEL],
    "acp --effort": [_ACP_LEVEL],
    "acp --port": [
        "tests/test_socket.py::test_a_port_that_cannot_be_listened_on_is_said",
        "tests/test_socket.py::test_without_the_websocket_package_the_engine_says_how_to_add_it",
    ],
    "acp --idle-exit": [
        "tests/test_socket.py::test_an_engine_nobody_uses_ends_by_itself_when_asked_to",
        "tests/test_socket.py::test_a_port_that_cannot_be_listened_on_is_said",
    ],
    "acp --version": [f"{CLI}::test_acp_says_which_engine_it_is"],
    "sessions": [f"{CLI}::test_sessions_lists_this_folder_s_and_all_lists_every_project_s"],
    "sessions -h": [_HELP],
    "sessions --help": [_HELP],
    "sessions --all": [f"{CLI}::test_sessions_lists_this_folder_s_and_all_lists_every_project_s"],
    "sessions --json": [f"{CLI}::test_sessions_lists_what_was_saved"],
    "doctor": [
        _SIGNED,
        "tests/test_managed.py::test_the_doctor_names_the_file_and_fails_on_one_that_cannot_be_used",
    ],
    "doctor -h": [_HELP],
    "doctor --help": [_HELP],
    "login": [
        f"{LOGIN}::test_the_terminal_asks_with_numbers_and_hides_a_key",
        f"{TERMINAL}::test_login_on_a_real_terminal_is_chosen_with_the_arrows",
    ],
    "login -h": [_HELP],
    "login --help": [_HELP],
    "login <provider>": [f"{LOGIN}::test_login_takes_the_provider_as_a_word"],
    "login --url": [_SCRIPTED],
    "login --api": [f"{LOGIN}::test_login_is_told_which_api_an_endpoint_speaks"],
    "login --name": [_SCRIPTED],
    "login --model": [_SCRIPTED],
    "login --key-stdin": [_SCRIPTED],
    "login --no-check": [f"{LOGIN}::test_login_stores_a_key_untried_when_told_not_to_check"],
    "login --status": [_SIGNED],
    "login --all": [f"{LOGIN}::test_login_offers_every_provider_when_asked_for_all_of_them"],
    "logout": [_SIGNED, f"{TERMINAL}::test_logout_asks_which_sign_in_when_several_are_stored"],
    "logout -h": [_HELP],
    "logout --help": [_HELP],
    "logout <name>": [f"{LOGIN}::test_logout_removes_the_sign_in_that_is_named_and_no_other"],
    "logout --all": [_SIGNED],
    "worktree": [_KEPT],
    "worktree -h": [_HELP],
    "worktree --help": [_HELP],
    "worktree list": [_KEPT],
    "worktree remove": [_KEPT],
    "worktree remove <name>": [_KEPT],
    "worktree remove --force": [_KEPT],
    "worktree finish": [_FINISH],
    "worktree finish <path>": [_FINISH],
    "eval": [_SUITE],
    "eval -h": [_HELP],
    "eval --help": [_HELP],
    "eval <suite>": [_SUITE],
    "eval --list": [_CASES],
    "eval -m": [_SUITE],
    "eval --model": [_BASELINE],
    "eval --mode": [_SESSIONS, _BASELINE],
    "eval --effort": [_SESSIONS],
    "eval --case": [_SUITE],
    "eval --tag": [_CASES],
    "eval --repeats": [_AGAIN],
    "eval --jobs": [_AGAIN],
    "upgrade": [f"{UPGRADE}::test_upgrade_runs_the_plan"],
    "upgrade -h": [_HELP],
    "upgrade --help": [_HELP],
    "upgrade --check": [f"{UPGRADE}::test_check_and_up_to_date"],
    "upgrade --version": [f"{UPGRADE}::test_upgrade_to_a_named_version"],
    "eval --report": [_SUITE],
    "eval --baseline": [_BASELINE],
    "eval --min-pass-rate": [_SUITE, _BASELINE],
    "eval --keep": [_AGAIN],
    "eval --json": [_SUITE],
}

_BUILT = f"{DRIVER}::mock_options_flow"

#: The options of the client program (``client/src/args.ts``), which ``locus`` starts. Each is
#: run on the built client by the terminal driver; the parser is tested next to it.
CLIENT_OPTIONS: dict[str, list[str]] = {
    "--engine": [_BUILT, f"{ARGS}::reads options in both spellings"],
    "--cwd": [_BUILT, f"{ARGS}::reads options in both spellings"],
    "--model": [_BUILT, f"{APP}::applies --model and --mode when the session opens"],
    "--mode": [_BUILT, f"{APP}::applies --model and --mode when the session opens"],
    "--resume": [
        _BUILT,
        f"{APP}::loads the session named by --resume and continues the newest with --continue",
    ],
    "-r": [_BUILT, f"{ARGS}::treats --resume with and without an id"],
    "--continue": [
        _BUILT,
        f"{APP}::loads the session named by --resume and continues the newest with --continue",
    ],
    "-c": [_BUILT, f"{ARGS}::treats --resume with and without an id"],
    "--at-exit": [_BUILT, f"{ARGS}::takes the command line to run once the session has closed"],
    "--notice": [f"{ARGS}::takes a line to show when the session opens"],
    "--debug": [_BUILT],
    "--version": [_BUILT],
    "-v": [_BUILT],
    "--help": [_BUILT],
    "-h": [_BUILT],
}

TABLES = {
    "the / commands of the engine": ENGINE_COMMANDS,
    "the / commands of the client": CLIENT_COMMANDS,
    "the options of locus": LOCUS_OPTIONS,
    "the subcommands of locus": SUBCOMMANDS,
    "the options of the client program": CLIENT_OPTIONS,
}


# ------------------------------------------- what can be typed, as written --


def engine_commands() -> set[str]:
    """The ``/`` commands the engine has: the ones it answers and the prompts it comes with."""
    answered = {value.name for value in vars(commands).values() if isinstance(value, CommandInfo)}
    return {f"/{name}" for name in answered | {command.name for command in commands.BUILT_IN}}


def dispatched() -> set[str]:
    """The names the session looks for when it answers a command itself."""
    source = inspect.getsource(turns._own_command) + inspect.getsource(turns._command_prompt)
    names = set(re.findall(r'name == "([a-z-]+)"', source))
    for group in re.findall(r"name in \(([^)]*)\)", source):
        names |= set(re.findall(r'"([a-z-]+)"', group))
    return names


def client_commands() -> set[str]:
    """The ``/`` commands in the client's own list."""
    source = (CLIENT / "src" / "app" / "commands.ts").read_text(encoding="utf-8")
    start = source.index("export const CLIENT_COMMANDS")
    listed = source[start : source.index("\n];", start)]
    return {f"/{name}" for name in re.findall(r'\bname:\s*"([a-z-]+)"', listed)}


def client_options() -> set[str]:
    """The options the client's parser knows: every option written as a string in it."""
    source = (CLIENT / "src" / "args.ts").read_text(encoding="utf-8")
    return set(re.findall(r'"(--?[a-z][a-z-]*)"', source))


def words_of(parser: argparse.ArgumentParser, *, help_too: bool = True) -> Iterator[str]:
    """What ``parser`` takes: its options in every spelling, its arguments, its commands."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, under in action.choices.items():
                yield name
                for word in words_of(under, help_too=False):
                    yield f"{name} {word}"
        elif isinstance(action, argparse._HelpAction):
            if help_too:
                yield from action.option_strings
        elif action.option_strings:
            yield from action.option_strings
        else:
            yield f"<{action.dest}>"


class _Parsed(Exception):
    """A subcommand got as far as reading its arguments, with this parser."""


def parser_of(command: str) -> argparse.ArgumentParser:
    """The parser ``locus <command>`` reads its arguments with, taken as it is used."""
    patch = pytest.MonkeyPatch()

    def parse_args(self: argparse.ArgumentParser, *given: object, **more: object) -> None:
        raise _Parsed(self)

    patch.setattr(argparse.ArgumentParser, "parse_args", parse_args)
    try:
        cli.main([command])
    except _Parsed as parsed:
        found: argparse.ArgumentParser = parsed.args[0]
        return found
    finally:
        patch.undo()
    raise AssertionError(f"locus {command} read no arguments")


def subcommands() -> set[str]:
    found: set[str] = set()
    for command in cli.COMMANDS:
        found.add(command)
        found |= {f"{command} {word}" for word in words_of(parser_of(command))}
    return found


@functools.cache
def typed() -> dict[str, set[str]]:
    """Everything that can be typed, under the name of the table that covers it."""
    return {
        "the / commands of the engine": engine_commands(),
        "the / commands of the client": client_commands(),
        "the options of locus": set(words_of(cli.build_parser())),
        "the subcommands of locus": subcommands(),
        "the options of the client program": client_options(),
    }


# -------------------------------------------------------- the tests named --


@functools.cache
def python_tests(file: str) -> dict[str, str]:
    """The functions of a Python file, each with its source (decorators included)."""
    source = (PACKAGE / file).read_text(encoding="utf-8")
    lines = source.splitlines()
    found: dict[str, str] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            found[node.name] = "\n".join(lines[first - 1 : node.end_lineno])
    return found


@functools.cache
def client_tests(file: str) -> dict[str, str]:
    """The ``it(...)`` tests of a client test file, each with the text that follows its title."""
    source = (PACKAGE / file).read_text(encoding="utf-8")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r'\n\s*it\("((?:[^"\\]|\\.)*)"', source)]
    found: dict[str, str] = {}
    for index, (start, title) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(source)
        found[title] = source[start:end]
    return found


def body_of(test: str) -> str | None:
    """The source of the test named ``<file>::<name>``, or ``None`` when it is not there."""
    file, _, name = test.partition("::")
    if not (PACKAGE / file).is_file():
        return None
    if file == DRIVER:
        # A scenario counts only when the driver runs it: it is named in
        # main, or in the list of scenarios main runs on this system.
        defined = python_tests(file)
        run = defined.get("main", "") + defined.get("mock_flows", "")
        return defined.get(name) if re.search(rf"\b{name}\b", run) else None
    if file.endswith(".py"):
        return python_tests(file).get(name) if name.startswith("test_") else None
    return client_tests(file).get(name)


def mentions(word: str, body: str) -> bool:
    """Whether ``body`` has ``word`` as a word of its own: ``--mode``, not ``--model``."""
    return re.search(rf"(?<![\w/-]){re.escape(word)}(?![\w-])", body) is not None


def words_to_find(entry: str) -> list[str]:
    """What a test of ``entry`` has to mention: each of its words that is typed as written."""
    return [word for word in entry.split() if not word.startswith("<")]


# ------------------------------------------------------------- the checks --


def test_the_lists_the_commands_are_read_from_agree() -> None:
    answered = {value.name for value in vars(commands).values() if isinstance(value, CommandInfo)}
    assert answered == commands.ENGINE_HANDLED, "a command the engine answers is not reserved"
    assert dispatched() == commands.ENGINE_HANDLED, "a command is listed and never answered"
    assert not answered & {command.name for command in commands.BUILT_IN}

    # A skill is never run by the name of a command of the interface: the two lists are one.
    assert {f"/{name}" for name in commands.INTERFACE} == client_commands()

    assert len(set(cli.COMMANDS)) == len(cli.COMMANDS) == 8


@pytest.mark.parametrize("table", sorted(TABLES))
def test_everything_that_can_be_typed_has_a_test(table: str) -> None:
    there = typed()[table]
    listed = set(TABLES[table])

    assert len(there) > 5, f"{table} could not be read from the source"
    untested = sorted(there - listed)
    assert not untested, (
        f"{table}: {', '.join(untested)} can be typed and no test is named for it. "
        "Write a test that runs it, then add a line to the table in this file."
    )
    gone = sorted(listed - there)
    assert not gone, f"{table}: {', '.join(gone)} can no longer be typed. Take the line out."


@pytest.mark.parametrize("table", sorted(TABLES))
def test_every_test_named_is_there_and_runs_what_it_is_listed_for(table: str) -> None:
    wrong: list[str] = []
    for entry, tests in TABLES[table].items():
        if not tests:
            wrong.append(f"{entry}: no test is named")
        for test in tests:
            body = body_of(test)
            if body is None:
                wrong.append(f"{entry}: there is no test {test}")
                continue
            missing = [word for word in words_to_find(entry) if not mentions(word, body)]
            if missing:
                wrong.append(f"{entry}: {test} never mentions {' '.join(missing)}")

    assert not wrong, f"{table}:\n  " + "\n  ".join(wrong)


def test_a_word_is_found_only_as_a_word_of_its_own() -> None:
    assert mentions("--mode", 'run("--mode", "plan")') and mentions("--mode", "--mode=plan")
    assert not mentions("--mode", 'run("--model", "demo:coder")')
    assert mentions("-m", 'run("-m", "demo:coder")') and not mentions("-m", "git commit -qm x")
    assert mentions("/mode", 'submit("/mode plan")') and not mentions("/mode", 'submit("/model")')
    assert not mentions("/review", "docs/review.md") and mentions("eval", 'main(["eval"])')
    assert words_to_find("worktree remove <name>") == ["worktree", "remove"]
