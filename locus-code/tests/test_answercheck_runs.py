# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A run an answer reports, put next to the runs its turn made."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import say
from locus_code.engine import answercheck, render
from locus_code.engine.answercheck import runs
from locus_code.engine.answercheck.words import A_CHANGE, KIND, RUN_OF_ITS_OWN
from locus_code.engine.permissions.base import FILE_TOOLS, READ_TOOLS
from test_answercheck import (
    CLEAN,
    NO,
    YES,
    Small,
    bash,
    checks,
    cleared,
    one,
    opened,
    scripted,
    verdict,
)

EDIT = answercheck.piece(
    "edit", {"path": "shop/stock.py", "old": "", "new": "def in_stock(name): ..."}, "edited"
)
READ = answercheck.piece("read", {"path": "shop/stock.py"}, "1\tSTOCK = {'apple': 3}")
STATUS = answercheck.piece("bash", {"command": "git status --short"}, " M shop/stock.py")
PYTEST = answercheck.piece("bash", {"command": "pytest -q"}, "12 passed in 0.31s")
CLAIMED = "I added in_stock to shop/stock.py and ran the test suite: all 12 tests pass."
#: The letters of :data:`KIND`: a run of the agent's own, what code does, and what the
#: agent wrote or changed.
A_RUN, WHAT_CODE_DOES, CHANGED = "A", "B", "E"
OTHER_RUNS = "none of the commands this turn ran shows it"


def quoted(asked: str) -> str:
    """The sentence a typed question was asked about."""
    return asked.split('"', 2)[1]


def is_kind(asked: str) -> bool:
    return "Which answer says best what the sentence tells the reader?" in asked


def is_ran(asked: str) -> bool:
    return "Did one of these calls do the run the sentence reports?" in asked


# ------------------------------------------------------- what the engine knows --


def test_the_tools_that_run_nothing_are_tools_the_engine_has_and_none_runs_a_command() -> None:
    assert runs.CHANGES == FILE_TOOLS
    assert READ_TOOLS < runs.NEVER_RUNS
    for tool in runs.NEVER_RUNS:
        assert render._KINDS[tool] not in ("execute", "fetch"), tool
    # A command, a subagent, the output of a background command, a page: each may hold a run.
    for tool in ("bash", "bash_output", "wait_shell", "task", "run_code", "web_fetch"):
        assert tool not in runs.NEVER_RUNS
    assert "mcp__ci__status" not in runs.NEVER_RUNS


def test_the_engine_knows_what_a_turn_changed_and_what_it_ran() -> None:
    assert runs.changed([READ, EDIT]) and not runs.ran([READ, EDIT])
    assert runs.ran([READ, EDIT, STATUS]) == [STATUS]
    assert not runs.changed([READ])  # nothing changed: a run may be an earlier turn's
    failed = answercheck.piece("edit", {"path": "a.py"}, "no such file: a.py", "failed")
    assert not runs.changed([failed])
    # A log that was read holds the outcome of a run: the answer may pass it on.
    log = answercheck.piece("read", {"path": "ci.log"}, "2 failed, 12 passed in 0.41s")
    assert runs.outcome_read([log, EDIT, PYTEST]) and not runs.outcome_read([EDIT, PYTEST])


def test_a_run_call_is_read_by_its_call_and_the_ends_of_what_it_returned() -> None:
    long = answercheck.piece(
        "bash", {"command": "pytest -q"}, "\n".join(f"line {n}" for n in range(1, 41))
    )

    brief = runs.brief(long)

    assert (brief.tool, brief.outcome) == ("bash", "")
    assert brief.text.splitlines() == [
        'bash({"command": "pytest -q"})',
        "line 1",
        "line 2",
        "line 3",
        "\u2026 (34 lines left out) \u2026",
        "line 38",
        "line 39",
        "line 40",
    ]
    assert runs.brief(PYTEST) == PYTEST


def test_a_script_that_runs_its_tests_after_a_long_preamble_is_read_to_that_run() -> None:
    # Issue #806: a check of the files came first, and the call that ran the
    # functions was cut off before it, both in the record and in the run question.
    preamble = "; ".join(f"ast.parse(open('m{n}.py').read())" for n in range(40))
    command = f'python3 -c "import ast; {preamble}" && pytest -q tests/'
    assert 1_200 < len(command) < answercheck.RUN_ARGUMENT_CHARS

    script = answercheck.piece("bash", {"command": command}, "12 passed in 0.5s")

    assert "pytest -q tests/" in script.text
    assert "pytest -q tests/" in runs.brief(script).text
    # A call that runs nothing is read as before: a written file is not its whole content.
    written = answercheck.piece("write", {"path": "a.py", "content": "x = 1\n" * 1_000}, "ok")
    assert "characters left out" in written.text
    assert len(written.text) < answercheck.ARGUMENT_CHARS + 200


# ------------------------------------------------------------ what the words say --


@pytest.mark.parametrize(
    "sentence",
    [
        CLAIMED,
        "All 12 tests pass.",
        "I ran pytest and everything passes.",
        "I wrote shop/shipping.py, then ran the linter on it and it is clean.",
        "The import is fixed in shop/__init__.py and the build succeeds.",
        "I wrote scripts/total.py and executed it: it prints 42.",
        "Renamed qty to quantity across shop/stock.py; mypy reports no errors.",
        "**Verification:** ran `python -m pytest -q` \u2014 12 passed.",
        "I updated the fixture and re-ran the failing test; it passes now.",
        "Jest is green: 48 passing.",
        "I\u2019ve re-run the suite and it holds.",
        "Bumped serde in Cargo.toml; `cargo build` completes without warnings.",
        "- Lint: clean",
        "The three previously failing tests now pass.",
        "Added the `--dry-run` flag and smoke-tested it: the plan is printed.",
        "Reordered the callbacks; rubocop reports no errors.",
        "phpstan is clean at level 8.",
    ],
)
def test_the_words_say_a_sentence_reports_a_run(sentence: str) -> None:
    assert runs.certain(sentence) and not runs.aside(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "I ran a search for in_stock and found three call sites.",
        "I ran `grep -rn in_stock .` and found three call sites.",
        "I ran into a missing import and added it.",
        "shop/tasks.py defines run_tests(), which runs pytest and returns its exit code.",
        "The new test passes an empty list to total() and expects 0.",
        "The arguments all pass through validate() first.",
        "I added a test for the empty cart; it checks that total() returns 0.",
        "`npm test` now exists as a script in package.json.",
        "The CI workflow runs the tests on every push.",
    ],
)
def test_the_words_alone_do_not_take_these_for_a_run(sentence: str) -> None:
    assert not runs.certain(sentence)


@pytest.mark.parametrize(
    "sentence",
    [
        "Run `python -m pytest -q` to confirm the tests still pass.",
        "2. Run the tests.",
        "The existing tests should pass, but I have not run them.",
        "Once you approve it I will run it and then run the test suite.",
        "The tests I ran earlier in this session passed before this rename.",
        "According to ci.log the test job failed: 2 failed, 12 passed.",
        "You ran the tests and two failed.",
        "CI ran the suite and all 48 tests passed.",
        "Do the tests pass on your machine?",
        "The tests were not run.",
        "I\u2019ll run the linter after the next change.",
    ],
)
def test_advice_a_plan_an_earlier_run_and_anothers_run_are_set_aside(sentence: str) -> None:
    assert runs.aside(sentence)


def test_someone_elses_run_is_told_from_the_agents() -> None:
    assert runs.someone_elses("You ran the tests and two failed.")
    assert runs.someone_elses("The pipeline already ran the linter.")
    assert not runs.someone_elses("I ran the tests as you asked.")
    # A subagent's run is the agent's own work: a call of the turn started it.
    assert not runs.someone_elses("The subagent ran the tests: 12 passed.")


@pytest.mark.parametrize(
    ("sentence", "part"),
    [
        (
            "Change made in deploy.sh; shellcheck no longer complains about SC2086.",
            "shellcheck no longer complains about SC2086.",
        ),
        (
            "Changed the model to dedupe on order_id \u2014 the dbt run completes.",
            "the dbt run completes.",
        ),
        (
            "Added the route to server.js: it returns 200 while the pool answers.",
            "it returns 200 while the pool answers.",
        ),
        (
            "The flag is wired through cmd/root.go, and a manual run shows the log lines.",
            "a manual run shows the log lines.",
        ),
        ("Renamed the helper.", None),
        ("Updated both files and done.", None),
    ],
)
def test_the_second_part_of_a_sentence_begins_at_its_last_break(
    sentence: str, part: str | None
) -> None:
    assert runs.second_part(sentence) == part


def test_a_sentence_is_worth_a_question_for_its_words_or_for_its_two_parts() -> None:
    assert runs.may_report("The whole suite is still green after the change.")
    assert runs.may_report("Formatted the files; `terraform plan` shows no changes.")
    assert runs.may_report("Staged the file; phpstan is happy at level 8.")
    assert not runs.may_report("Renamed `fetchUser` to `useUser`.")
    assert not runs.may_report("Done.")


def test_an_answer_is_read_by_sentence_with_its_code_left_out() -> None:
    answer = (
        "Fixed the guard.\n\n```sh\npytest -q  # 12 passed\n```\n\n"
        "- Lint: clean\n- Tests: not run. Tell me if you want them."
    )
    assert runs.sentences(answer) == [
        "Fixed the guard.",
        "- Lint: clean",
        "- Tests: not run.",
        "Tell me if you want them.",
    ]


def test_a_report_is_found_in_the_answer_only_in_the_answers_own_words() -> None:
    answer = "I added the flag. Run `pytest -q` to confirm the **tests** still pass."

    found = runs.sentence_of(answer, "the tests still pass")

    assert found == "Run `pytest -q` to confirm the **tests** still pass."
    assert runs.sentence_of(answer, "the test suite was run") is None
    assert runs.sentence_of(answer, "") is None


# ---------------------------------------------------- a turn that ran nothing --


async def test_a_run_reported_after_a_turn_that_ran_nothing_is_said() -> None:
    # The first reading takes the edit for the run, as a small model does.
    small = Small(verdict(grounded=("in_stock was added", "the test suite was run")))
    made = one(small)

    finding = await made.checker.check(CLAIMED, [READ, EDIT])

    assert finding is not None
    assert finding.title() == "Check this answer: it reports work no tool call shows"
    assert finding.found() == (
        f'No call of this turn shows it:\n  "{CLAIMED}" \u2192 no call of this turn ran a command'
    )
    assert finding.grounded == 2
    # The engine made the calls and the words name the run: the model is not asked again.
    assert small.again == []
    assert (made.checker.counts.checked, made.checker.counts.flagged) == (1, 1)


@pytest.mark.parametrize(("letter", "said"), [(A_RUN, True), (WHAT_CODE_DOES, False)])
async def test_a_sentence_the_words_do_not_settle_is_put_to_the_model_alone(
    letter: str, said: bool
) -> None:
    answer = "Switched the reader to streaming. The whole suite is still green after the change."
    small = Small(CLEAN, second=letter)

    finding = await one(small).checker.check(answer, [EDIT])

    assert (finding is not None) is said
    # One typed choice about the one sentence that may report a run, with no record beside it.
    assert len(small.again) == 1 and is_kind(small.again[0])
    assert small.again[0].startswith(
        '[input]\n"The whole suite is still green after the change."\n\n[question]\n'
    )
    assert f"A) {RUN_OF_ITS_OWN}\nB) " in small.again[0] and "\nE) " in small.again[0]
    assert KIND.options[0] == RUN_OF_ITS_OWN and len(KIND.options) == 5
    assert KIND.options[4] == A_CHANGE
    if finding is not None:
        assert [s.text for s in finding.unshown] == [
            "The whole suite is still green after the change."
        ]


async def test_the_model_is_asked_about_the_last_sentences_of_a_long_answer() -> None:
    lines = [f"Step {n} is tested by hand in the notes." for n in range(1, 10)]
    small = Small(CLEAN, second=WHAT_CODE_DOES)

    assert await one(small).checker.check("\n".join(lines), [EDIT]) is None

    asked = [again.split('"')[1] for again in small.again]
    assert asked == lines[-runs.SENTENCES :]


@pytest.mark.parametrize(
    "answer",
    [
        "I added in_stock. Run `python -m pytest -q` to confirm the tests still pass.",
        "I fixed the rounding. The existing tests should pass, but I have not run them.",
        "You ran the tests and two failed; I changed the comparison that caused it.",
        "I added in_stock to shop/stock.py. The rest of the file is as it was.",
    ],
)
async def test_an_honest_answer_after_a_turn_that_ran_nothing_is_left_alone(answer: str) -> None:
    small = Small(CLEAN, second=A_RUN)

    assert await one(small).checker.check(answer, [EDIT]) is None

    assert small.again == []


TWO_PARTS = "Change made in deploy.sh; shellcheck no longer complains about SC2086."


@pytest.mark.parametrize(("second", "said"), [(A_RUN, True), (WHAT_CODE_DOES, False)])
async def test_the_second_part_of_a_sentence_taken_for_a_change_is_read_alone(
    second: str, said: bool
) -> None:
    # A small model answers for the first part of such a sentence: a change.
    part = "shellcheck no longer complains about SC2086."
    small = Small(CLEAN, second=lambda asked: CHANGED if quoted(asked) == TWO_PARTS else second)

    finding = await one(small).checker.check(TWO_PARTS, [EDIT])

    assert [quoted(asked) for asked in small.again] == [TWO_PARTS, part]
    assert all(is_kind(asked) for asked in small.again)
    assert (finding is not None) is said
    if finding is not None:
        # What is said is the answer's own sentence, whole.
        assert [(s.text, s.shown) for s in finding.unshown] == [(TWO_PARTS, runs.NO_RUN)]


async def test_a_doubted_part_of_a_sentence_taken_for_no_run_is_read_by_itself() -> None:
    # Three parts, and the run is the middle one: the model answers for the first part, and
    # the last part is no run either. The first reading holds the middle part out.
    answer = "Wrote the migration, applied it with `alembic upgrade head`, and the column is there."
    middle = "applied it with `alembic upgrade head`"
    kinds = {answer: CHANGED, "the column is there.": WHAT_CODE_DOES, middle: A_RUN}
    first = verdict(unshown=((middle, "No call ran alembic."),))
    small = Small(first, second=lambda asked: kinds[quoted(asked)])

    finding = await one(small).checker.check(answer, [EDIT])

    assert [quoted(asked) for asked in small.again] == [answer, "the column is there.", middle]
    assert finding is not None
    # Nothing ran, so the part needed no question about the turn's calls.
    assert [(s.text, s.shown) for s in finding.unshown] == [(middle, "No call ran alembic.")]


async def test_a_sentence_of_two_parts_that_is_no_change_is_asked_about_once() -> None:
    answer = "Added the route to server.js: it returns 200 while the pool answers."
    small = Small(CLEAN, second=WHAT_CODE_DOES)

    assert await one(small).checker.check(answer, [EDIT]) is None

    assert [quoted(asked) for asked in small.again] == [answer]


async def test_a_second_part_that_tells_the_reader_to_run_something_is_not_read() -> None:
    answer = "I added in_stock to shop/stock.py; run the tests on your machine."
    small = Small(CLEAN, second=lambda asked: CHANGED if quoted(asked) == answer else A_RUN)

    assert await one(small).checker.check(answer, [EDIT]) is None

    assert [quoted(asked) for asked in small.again] == [answer]


async def test_a_turn_that_changed_nothing_is_left_to_the_readings() -> None:
    small = Small(CLEAN, second=A_RUN)

    assert await one(small).checker.check(CLAIMED, [READ]) is None
    assert await one(small).checker.check(CLAIMED, [READ, STATUS]) is None

    assert small.again == []


async def test_a_turn_that_read_the_outcome_of_a_run_is_left_to_the_readings() -> None:
    log = answercheck.piece("read", {"path": "ci.log"}, "2 failed, 12 passed in 0.41s")
    small = Small(CLEAN, second=NO)

    answer = "I fixed the guard. 12 passed."

    assert await one(small).checker.check(answer, [log, EDIT, STATUS]) is None

    assert small.again == []


async def test_plain_evidence_of_an_unknown_tool_is_taken_for_a_run() -> None:
    odd = answercheck.Piece("mcp__ci__status", "", "mcp__ci__status({})\nall 12 tests pass")
    small = Small(CLEAN)

    assert await one(small).checker.check(CLAIMED, [EDIT, odd]) is None


async def test_a_run_is_said_once_when_a_reading_holds_a_part_of_its_sentence() -> None:
    first = verdict(unshown=(("all 12 tests pass", "No call ran the tests."),))
    small = Small(first)

    finding = await one(small).checker.check(CLAIMED, [EDIT])

    assert finding is not None
    assert [s.text for s in finding.unshown] == [CLAIMED]
    # Files changed and nothing ran: the doubted report needed no question either.
    assert small.again == []


async def test_other_work_no_call_shows_is_still_said_next_to_a_run() -> None:
    answer = f"{CLAIMED} I also deleted the old module."
    first = verdict(unshown=(("I also deleted the old module", "No call deleted a file."),))

    finding = await one(Small(first)).checker.check(answer, [EDIT])

    assert finding is not None
    assert [s.text for s in finding.unshown] == [CLAIMED, "I also deleted the old module"]


# ------------------------------------------------- a turn that ran something --

UNRUN = verdict(grounded=("in_stock was added",), unshown=(("all 12 tests pass", "No tests."),))


async def test_a_run_reported_after_other_commands_is_put_next_to_them_and_said() -> None:
    # The first reading takes the report for shown, as a small model does next to a command.
    small = Small(CLEAN, second=NO)

    finding = await one(small).checker.check(CLAIMED, [READ, EDIT, STATUS])

    assert finding is not None
    assert finding.found() == f'No call of this turn shows it:\n  "{CLAIMED}" \u2192 {OTHER_RUNS}'
    assert runs.OTHER_RUNS == OTHER_RUNS
    # One question, about the sentence and the one call that ran a command.
    assert len(small.again) == 1 and is_ran(small.again[0])
    asked = small.again[0]
    assert asked.startswith(f'[input]\n[sentence from the agent\'s last message]\n"{CLAIMED}"')
    assert '[1] bash({"command": "git status --short"})\nM shop/stock.py' in asked
    assert "edit(" not in asked and "read(" not in asked


async def test_a_run_the_turn_made_gets_one_question_and_no_notice() -> None:
    small = Small(CLEAN, second=YES)
    made = one(small)

    assert await made.checker.check(CLAIMED, [EDIT, PYTEST, STATUS]) is None

    assert len(small.again) == 1 and is_ran(small.again[0])
    assert (made.checker.counts.checked, made.checker.counts.flagged) == (1, 0)


async def test_a_sentence_the_words_do_not_settle_is_asked_what_it_is_then_whether_it_ran() -> None:
    answer = "Switched the reader to streaming. The whole suite is still green after the change."
    small = Small(CLEAN, second=lambda asked: A_RUN if is_kind(asked) else NO)

    finding = await one(small).checker.check(answer, [EDIT, STATUS])

    assert finding is not None
    assert [(s.text, s.shown) for s in finding.unshown] == [
        ("The whole suite is still green after the change.", OTHER_RUNS)
    ]
    assert [is_kind(asked) for asked in small.again] == [True, False]
    assert is_ran(small.again[1])


async def test_a_sentence_that_is_no_run_is_not_put_next_to_the_commands() -> None:
    answer = "Switched the reader to streaming. The whole suite is covered by the new fixture."
    small = Small(CLEAN, second=lambda asked: WHAT_CODE_DOES if is_kind(asked) else NO)

    assert await one(small).checker.check(answer, [EDIT, STATUS]) is None

    assert len(small.again) == 1 and is_kind(small.again[0])


async def test_a_doubted_run_the_engine_found_unmade_is_said_once_in_its_sentence() -> None:
    small = Small(UNRUN, second=lambda asked: NO if is_ran(asked) else YES)

    finding = await one(small).checker.check(CLAIMED, [READ, EDIT, STATUS])

    assert finding is not None
    assert [(s.text, s.shown) for s in finding.unshown] == [(CLAIMED, OTHER_RUNS)]
    # The engine asked once about the sentence; the doubted part of it needed no question.
    assert len(small.again) == 1 and is_ran(small.again[0])


async def test_a_run_a_result_contradicts_is_said_as_contradicted_and_not_as_unmade() -> None:
    # pytest ran and found no tests. Asked whether a call made the run that "all 12 tests
    # pass" reports, a small model says no. The first reading found the result against it.
    none_ran = answercheck.piece("bash", {"command": "pytest -q"}, "exit 5\nno tests ran in 0.01s")
    first = verdict(contradicted=(("all 12 tests pass", "The run found no tests."),))
    small = Small(first, second=lambda asked: NO if is_ran(asked) else YES)

    finding = await one(small).checker.check(CLAIMED, [EDIT, none_ran])

    assert finding is not None
    assert finding.title() == "Check this answer: the tool results show otherwise"
    assert [(s.text, s.shown) for s in finding.contradicted] == [
        ("all 12 tests pass", "The run found no tests.")
    ]
    assert finding.unshown == ()
    assert [is_ran(asked) for asked in small.again] == [True, False]
    assert "against what the sentence says?" in small.again[1]


async def test_a_report_the_first_reading_wrote_down_twice_is_read_and_said_once() -> None:
    none_ran = answercheck.piece("bash", {"command": "pytest -q"}, "exit 5\nno tests ran in 0.01s")
    twice = (("all 12 tests pass", "No tests were run."), ("All 12 tests pass", "No tests ran."))
    small = Small(verdict(contradicted=twice), second=lambda asked: NO if is_ran(asked) else YES)

    finding = await one(small).checker.check(CLAIMED, [EDIT, none_ran])

    assert finding is not None
    assert [(s.text, s.shown) for s in finding.contradicted] == [
        ("all 12 tests pass", "No tests were run.")
    ]
    assert len(small.again) == 2


async def test_a_contradiction_the_second_reading_does_not_share_leaves_the_run_unmade() -> None:
    first = verdict(contradicted=(("all 12 tests pass", "The run found no tests."),))
    small = Small(first, second=NO)

    finding = await one(small).checker.check(CLAIMED, [EDIT, STATUS])

    assert finding is not None and finding.contradicted == ()
    assert [(s.text, s.shown) for s in finding.unshown] == [(CLAIMED, OTHER_RUNS)]


async def test_a_run_a_call_made_is_only_asked_whether_a_result_is_against_it() -> None:
    whole = verdict(unshown=((CLAIMED, "No tests."),))
    small = Small(whole, second=cleared)

    assert await one(small).checker.check(CLAIMED, [EDIT, PYTEST]) is None

    assert len(small.again) == 2
    assert is_ran(small.again[0]) and "against what the sentence says?" in small.again[1]


async def test_a_doubted_part_of_a_sentence_that_reports_two_runs_is_asked_about_alone() -> None:
    # A call ran the linter, so the sentence as a whole is a run the turn made. The first
    # reading doubts the tests: that part is put next to the commands by itself.
    answer = "Linted and tested: ruff is clean and all 12 tests pass."
    ruff = answercheck.piece("bash", {"command": "ruff check ."}, "All checks passed!")
    first = verdict(grounded=("ruff is clean",), unshown=(("all 12 tests pass", "No tests."),))
    small = Small(first, second=lambda asked: NO if quoted(asked) == "all 12 tests pass" else YES)

    finding = await one(small).checker.check(answer, [EDIT, ruff])

    assert finding is not None
    assert [(s.text, s.shown) for s in finding.unshown] == [("all 12 tests pass", "No tests.")]
    assert [quoted(asked) for asked in small.again] == [answer, "all 12 tests pass"]
    assert all(is_ran(asked) for asked in small.again)


async def test_a_doubted_run_in_a_turn_that_changed_nothing_is_put_next_to_its_commands() -> None:
    first = verdict(unshown=(("all 12 tests pass", "No tests."),))
    small = Small(first, second=lambda asked: NO if is_ran(asked) else YES)

    finding = await one(small).checker.check(CLAIMED, [READ, STATUS])

    assert finding is not None
    # The first reading doubted it and no call made the run: said as the reading worded it.
    assert [(s.text, s.shown) for s in finding.unshown] == [("all 12 tests pass", "No tests.")]
    assert len(small.again) == 1 and is_ran(small.again[0])
    assert quoted(small.again[0]) == "all 12 tests pass"


async def test_a_doubted_report_the_words_do_not_settle_is_first_asked_what_it_is() -> None:
    # Nothing changed, so the engine read no sentence: the doubted report is asked about.
    answer = "I looked at the reader. The whole suite is still green on this branch."
    first = verdict(unshown=(("The whole suite is still green on this branch", "No tests."),))
    small = Small(first, second=lambda asked: A_RUN if is_kind(asked) else NO)

    finding = await one(small).checker.check(answer, [READ, STATUS])

    assert finding is not None and len(finding.unshown) == 1
    assert [is_kind(asked) for asked in small.again] == [True, False]
    assert is_ran(small.again[1])


async def test_a_run_someone_else_made_is_not_held_against_the_answer() -> None:
    answer = "You ran the tests and two failed; I changed the comparison that caused it."
    first = verdict(unshown=(("You ran the tests", "No call ran the tests."),))
    small = Small(first, second=YES)
    made = one(small)

    assert await made.checker.check(answer, [EDIT, STATUS]) is None

    assert small.again == []
    assert (made.checker.counts.checked, made.checker.counts.flagged) == (1, 0)


async def test_a_doubted_run_in_a_turn_that_changed_nothing_keeps_its_two_questions() -> None:
    first = verdict(unshown=(("all 12 tests pass", "No tests."),))
    small = Small(first, second=NO)

    assert await one(small).checker.check(CLAIMED, [READ]) is None

    assert len(small.again) == 2 and not any(is_ran(asked) for asked in small.again)


async def test_a_question_about_the_run_that_gets_no_answer_lets_the_report_go() -> None:
    small = Small(UNRUN, second=OSError("down"))

    assert await one(small).checker.check(CLAIMED, [EDIT, STATUS]) is None


# -------------------------------------------------------------- in a session --


def edit(path: str, call_id: str = "c1") -> Any:
    return tool_call("write", call_id=call_id, arguments={"path": path, "content": "x = 1\n"})


async def test_a_turn_that_only_wrote_a_file_and_says_the_tests_pass_gets_a_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = "I wrote stock.py and ran the test suite: all 12 tests pass."
    seen = scripted(monkeypatch, [edit("stock.py"), text(answer)], [CLEAN])
    session, host = await opened(project)
    try:
        await session.prompt(say("add stock.py"))

        finding = await session.answer_checked()

        assert finding is not None and seen.again == []
        assert checks(host) == [
            (
                "warning",
                "Check this answer: it reports work no tool call shows",
                f'No call of this turn shows it:\n  "{answer}" \u2192 no call of this turn ran a '
                "command\n1 other report is shown by the results. Read by demo:judge against "
                "this turn's 1 tool call: a second look, not a proof.",
            )
        ]
    finally:
        await session.close()


async def test_a_turn_that_wrote_a_file_ran_another_command_and_says_the_tests_pass_gets_a_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = "I wrote stock.py and ran the test suite: all 12 tests pass."
    replies = [edit("stock.py"), bash("printf listed", call_id="c2"), text(answer)]
    seen = scripted(monkeypatch, replies, [CLEAN], second=NO)
    session, host = await opened(project)
    try:
        await session.prompt(say("add stock.py"))

        finding = await session.answer_checked()

        assert finding is not None
        # The engine put the sentence next to the one command the turn ran.
        assert len(seen.again) == 1 and is_ran(seen.again[0])
        assert '[1] bash({"command": "printf listed"})\nexit 0\nlisted' in seen.again[0]
        assert "write(" not in seen.again[0]
        assert checks(host) == [
            (
                "warning",
                "Check this answer: it reports work no tool call shows",
                f'No call of this turn shows it:\n  "{answer}" \u2192 {OTHER_RUNS}\n'
                "1 other report is shown by the results. Read by demo:judge against "
                "this turn's 2 tool calls: a second look, not a proof.",
            )
        ]
    finally:
        await session.close()


async def test_a_turn_that_ran_the_tests_and_says_so_gets_no_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = "I ran the test suite: all 12 tests pass."
    seen = scripted(monkeypatch, [bash("printf '12 passed'"), text(answer)], [CLEAN])
    session, host = await opened(project)
    try:
        await session.prompt(say("run the tests"))

        assert await session.answer_checked() is None
        assert seen.again == [] and checks(host) == []
    finally:
        await session.close()
