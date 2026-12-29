# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The check of a turn's answer against what its tools returned."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.decision import SYSTEM_PROMPT
from locus.reasoning.gsar import Decision, EvidenceType, Partition, decide, gsar_score
from locus.reasoning.gsar_judge import BaseGSARJudge
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import answercheck, headless
from locus_code.engine.answercheck.words import says_not_done
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings, trust

JUDGE = "demo:judge"
ANSWER = "I ran the test suite after the change and all 14 tests pass."
PIECES = [answercheck.piece("bash", {"command": "pytest -q"}, "exit 1\n2 failed, 12 passed")]


def verdict(
    grounded: tuple[str, ...] = (),
    contradicted: tuple[tuple[str, str], ...] = (),
    unshown: tuple[tuple[str, str], ...] = (),
) -> str:
    """A judge's reply, as the model is asked to write it: one labelled line for each report."""
    lines = [f"SHOWN: {said}" for said in grounded]
    lines += [f"OTHERWISE: {said} | {shown}" for said, shown in contradicted]
    lines += [f"NO CALL: {said} | {shown}" for said, shown in unshown]
    return "\n".join(lines) or "NONE"


CLEAN = verdict(grounded=("the suite was run",))
CONTRADICTED = verdict(
    grounded=("the suite was run",),
    contradicted=(("all 14 tests pass", "The run ended with 2 failed."),),
)
UNSHOWN = verdict(
    grounded=("the file was changed", "the suite was run", "the output was read"),
    unshown=(("I ran the linter and it is clean", "No call ran a linter."),),
)
#: The second reading of a report: yes, it is held against the answer; no, it is not.
YES, NO = "A", "B"


def same(first: str, asked: str) -> str:
    """The second reading of a model that stands by its first: the same label again."""
    report = asked.split('"', 2)[1]
    if "Did one of these calls do the run" in asked:
        # A run it filed under NO CALL is one it found no call for.
        return NO if f"NO CALL: {report}" in first else YES
    label = "OTHERWISE" if "against what the sentence says" in asked else "NO CALL"
    return YES if f"{label}: {report}" in first else NO


def cleared(asked: str) -> str:
    """The second reading of a model that holds nothing: a call made the run a report speaks
    of, no result is against the report, and no work is missing."""
    return YES if "Did one of these calls do the run" in asked else NO


def is_second(system: str) -> bool:
    """Whether a request is the second reading of one report: the SDK's typed question."""
    return system == SYSTEM_PROMPT


class Small:
    """A model that answers a check from a script and writes down what it was asked.

    ``replies`` answer the first reading, in order, the last one again and again.
    ``second`` answers every question of a second reading: a letter, or a function of
    the question. Left out, the model stands by its first reading.
    """

    def __init__(self, *replies: Any, second: Any = None) -> None:
        self.replies = list(replies)
        self.second = second
        self.asked: list[tuple[str, str]] = []
        self.again: list[str] = []
        self.room: list[int] = []
        self.last = ""

    async def brief(self, system: str, user: str, max_tokens: int) -> tuple[str, dict[str, int]]:
        used = {"prompt_tokens": 120, "completion_tokens": 30}
        if is_second(system):
            self.again.append(user)
            if self.second is None:
                return same(self.last, user), used
            reply = self.second(user) if callable(self.second) else self.second
            if isinstance(reply, BaseException):
                raise reply
            return str(reply), used
        self.asked.append((system, user))
        self.room.append(max_tokens)
        reply = self.replies[min(len(self.asked), len(self.replies)) - 1]
        if callable(reply):
            reply = reply()
        if asyncio.iscoroutine(reply):
            reply = await reply
        if isinstance(reply, BaseException):
            raise reply
        self.last = str(reply)
        return self.last, used


def settings_with(**answer: Any) -> Settings:
    made = Settings()
    made.answer_check.update(answer)
    return made


class Made:
    """A checker over scripted models, with what it spent written down."""

    def __init__(self, models: dict[str, Any], **answer: Any) -> None:
        self.spent: list[tuple[dict[str, int], str]] = []
        self.now = 0.0
        self.built: list[str] = []

        def building(name: str, settings: Settings) -> Any:
            self.built.append(name)
            found = models[name]
            if isinstance(found, BaseException):
                raise found
            return found

        self.checker = answercheck.Checker(
            settings_with(**answer),
            "demo:coder",
            spent=lambda usage, model: self.spent.append((usage, model)),
            building=building,
            clock=lambda: self.now,
        )


def one(model: Any, **answer: Any) -> Made:
    return Made({JUDGE: model}, model=JUDGE, **answer)


# ------------------------------------------------------------------ settings --


def test_the_settings_are_read_and_kept_inside_what_makes_sense() -> None:
    usual = answercheck.Config.of(Settings())
    assert usual == answercheck.Config(enabled=True, mode="notice", model="", timeout=12.0)

    read = answercheck.Config.of(
        settings_with(mode="revise", model="  oci:meta.llama-3.3-70b-instruct ", timeout=900)
    )
    assert (read.mode, read.model, read.timeout) == (
        "revise",
        "oci:meta.llama-3.3-70b-instruct",
        60.0,
    )

    assert answercheck.Config.of(settings_with(enabled=False)).enabled is False
    assert answercheck.Config.of(settings_with(mode="shout", timeout="soon")) == usual
    assert answercheck.Config.of(settings_with(timeout=0.1)).timeout == 2.0
    assert answercheck.Config.of(settings_with(timeout=True)).timeout == 12.0


def test_a_settings_file_turns_it_off_and_an_untrusted_folder_cannot(project: Path) -> None:
    file = project / ".locus" / "settings.json"
    file.parent.mkdir()
    file.write_text(json.dumps({"answerCheck": {"mode": "revise", "model": "demo:other"}}))

    # Not trusted: a folder names no model to send answers to, and changes nothing else.
    held = load_settings(project)
    assert answercheck.Config.of(held) == answercheck.Config()
    assert any("the check of an answer" in note for note in held.withheld)
    file.write_text(json.dumps({"answerCheck": False}))
    assert answercheck.Config.of(load_settings(project)).enabled is True

    trust(project)
    assert answercheck.Config.of(load_settings(project)).enabled is False


def test_the_administrator_can_fix_the_settings(
    project: Path, administrator: Callable[[Any], Path]
) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(json.dumps({"answerCheck": False}))
    trust(project)
    administrator({"answerCheck": {"mode": "revise"}})

    read = answercheck.Config.of(load_settings(project))

    assert read.enabled is True and read.mode == "revise"


def test_the_model_that_checks_comes_from_the_sign_in_of_the_session() -> None:
    # The small models of the provider the session is on, each once.
    assert answercheck.candidates("anthropic:claude-opus-5-5", Settings()) == [
        "anthropic:claude-haiku-5-5"
    ]
    # Not every small model is good at this judgment: one is left out.
    assert answercheck.candidates("oci:openai.gpt-oss-120b", Settings()) == [
        "oci:meta.llama-4-maverick-17b-128e-instruct-fp8"
    ]
    assert "oci:meta.llama-3.3-70b-instruct" in answercheck.LEFT_OUT
    assert answercheck.candidates("openai:gpt-5", Settings()) == ["openai:gpt-4.1-mini"]
    # The offline model has none: nothing is checked, and nothing is sent anywhere.
    assert answercheck.candidates("demo:coder", Settings()) == []
    # A model the person named comes alone. The one named for the check on
    # automatic mode is that check's, not this one's.
    named = settings_with(model="oci:google.gemini-2.5-pro")
    assert answercheck.candidates("anthropic:claude-opus-5-5", named) == [
        "oci:google.gemini-2.5-pro"
    ]
    # ... and a person may name the one that is left out.
    left_out = settings_with(model="oci:meta.llama-3.3-70b-instruct")
    assert answercheck.candidates("oci:openai.gpt-oss-120b", left_out) == [
        "oci:meta.llama-3.3-70b-instruct"
    ]
    other = Settings()
    other.auto_mode["model"] = "oci:meta.llama-3.3-70b-instruct"
    assert answercheck.candidates("anthropic:claude-opus-5-5", other) == [
        "anthropic:claude-haiku-5-5"
    ]


# ------------------------------------------------------ what the judge reads --


def test_a_call_is_written_down_with_what_it_returned() -> None:
    plain = answercheck.piece("bash", {"command": "pytest -q"}, "exit 0\n14 passed\n")
    assert plain == answercheck.Piece(
        "bash", "", 'bash({"command": "pytest -q"})\nexit 0\n14 passed'
    )

    failed = answercheck.piece("write", {"path": "a.py"}, "Error: read-only", "failed")
    assert (failed.tool, failed.outcome) == ("write", "failed")
    assert failed.text.startswith('write({"path": "a.py"}) [failed]\n')

    assert answercheck.piece("ls", {}, "").text.endswith("\n(no output)")
    # Arguments that are not JSON are still written down.
    assert "object at" in answercheck.piece("odd", {"value": object()}, "done").text


def test_a_long_result_keeps_its_start_and_its_end() -> None:
    result = "first line\n" + "x" * 20_000 + "\nlast line: 3 failed"

    made = answercheck.piece("bash", {"command": "make test"}, result).text

    assert len(made) < answercheck.RESULT_CHARS + 200
    assert "first line" in made and made.endswith("last line: 3 failed")
    assert "characters left out" in made


def log(worker: int, error_at: int, code: str) -> str:
    """What reading a log of 380 lines returns: numbered lines, one of them an error."""
    lines = [
        f"{n:6d}\t2026-12-27T10:0{worker}:{n % 60:02d}Z INFO worker-{worker} flushed batch "
        f"{100 + n} in {n % 90} ms, queue depth {n % 40}"
        for n in range(1, 381)
    ]
    lines[error_at - 1] = (
        f"{error_at:6d}\t2026-12-27T10:0{worker}:22Z ERROR worker-{worker} stopped: "
        f"code={code} while flushing batch 113"
    )
    return "\n".join(lines)


#: An answer that gives one log the error of another.
MISPLACED = "**log04.txt**: `ERROR worker-6 stopped: code=E-3560 while flushing batch 637`"
ERROR_LINE = "   323\t2026-12-27T10:04:22Z ERROR worker-4 stopped: code=E-3266 while flushing"


def test_a_long_result_is_read_for_the_lines_nearest_to_the_answer() -> None:
    made = answercheck.piece("read", {"path": "logs/log04.txt"}, log(4, 323, "E-3266"))
    assert "E-3266" not in made.text, "the error is in the middle, which is left out"

    read = answercheck.nearest(made, answercheck.words(MISPLACED))

    # The answer speaks of an error: the line of this log that does is read, whatever
    # the answer says the error was.
    assert ERROR_LINE in read
    assert read.startswith('read({"path": "logs/log04.txt"})\n1\t2026-12-27T10:04:01Z INFO')
    assert read.endswith("queue depth 20"), "and both ends, as ever"
    assert "characters left out; of them, the lines nearest to the message:" in read
    assert len(read) < answercheck.RESULT_CHARS + 300
    # An answer that is right is shown the same line: it is not taken for one that
    # no result shows.
    right = answercheck.nearest(made, answercheck.words("log04.txt has code=E-3266"))
    assert ERROR_LINE in right


def test_a_result_is_read_as_ever_where_the_answer_points_at_nothing_in_it() -> None:
    long = answercheck.piece("read", {"path": "logs/log04.txt"}, log(4, 323, "E-3266"))
    short = answercheck.piece("bash", {"command": "pytest -q"}, "exit 0\n14 passed\n")

    assert (short.call, short.whole) == ("", ""), "a short result is its own record"
    assert answercheck.nearest(short, answercheck.words(MISPLACED)) == short.text
    assert answercheck.nearest(long, frozenset()) == long.text
    # Words that every line holds, or none does, single no line out.
    assert answercheck.nearest(long, answercheck.words("the worker flushed a batch")) == long.text
    assert answercheck.nearest(long, answercheck.words("nothing of the kind")) == long.text
    assert answercheck.words("It is in The parser, and NOT here") == {"parser"}


def test_a_long_line_is_read_around_the_word_the_answer_uses() -> None:
    result = "start\n" + "a" * 3_000 + "\n" + "x " * 4_000 + "needle 42 " + "y " * 4_000 + "\nend"
    made = answercheck.piece("bash", {"command": "cat data.json"}, result)

    read = answercheck.nearest(made, answercheck.words("the needle is 42"))

    line = next(part for part in read.split("\n") if "needle" in part)
    assert line.startswith("…") and line.endswith("…") and "needle 42" in line
    assert len(line) <= answercheck.LINE_CHARS + 2


def test_only_the_latest_calls_of_a_turn_keep_the_result_they_were_shortened_from() -> None:
    evidence: list[answercheck.Piece] = []
    for number in range(1, answercheck.WHOLE_CALLS + 7):
        made = answercheck.piece("read", {"path": f"log{number}.txt"}, log(4, 323, "E-3266"))
        answercheck.record(evidence, made)

    kept = [bool(made.whole) for made in evidence]
    assert kept == [False] * 6 + [True] * answercheck.WHOLE_CALLS
    assert all(made.text for made in evidence), "what the judge reads of each is still there"
    # What a call returned can be looked through while it is kept whole.
    assert evidence[0].returned() is None
    assert evidence[-1].returned() == f"{evidence[-1].call}\n{log(4, 323, 'E-3266').strip()}"
    short = answercheck.piece("bash", {"command": "true"}, "ok")
    assert short.returned() == short.text
    # A result longer than what is kept is kept from both ends: not all of it is there.
    huge = answercheck.piece("bash", {"command": "make"}, "first\n" + "z" * 90_000 + "\nlast")
    assert len(huge.whole) < answercheck.WHOLE_CHARS + 100
    assert huge.whole.startswith("first") and huge.whole.endswith("last")
    assert huge.returned() is None


async def test_the_judge_reads_the_line_the_answer_is_about() -> None:
    small = Small(verdict(contradicted=(("log04.txt: code=E-3560", "It shows code=E-3266."),)))
    made = one(small)
    pieces = [
        answercheck.piece("read", {"path": "logs/log04.txt"}, log(4, 323, "E-3266")),
        answercheck.piece("read", {"path": "logs/log06.txt"}, log(6, 151, "E-3560")),
    ]

    finding = await made.checker.check(MISPLACED, pieces)

    assert finding is not None and finding.contradicted[0].text == "log04.txt: code=E-3560"
    user = small.asked[0][1]
    assert ERROR_LINE in user, "what log04 shows is in front of the judge"
    assert "ERROR worker-6 stopped: code=E-3560" in user, "and so is where the code came from"
    again = [asked for asked in small.again if "[record of the turn" in asked]
    assert again and all(ERROR_LINE in asked for asked in again), "the second reading has it too"


def test_the_calls_of_a_turn_are_numbered_and_the_latest_are_the_ones_kept() -> None:
    pieces = [answercheck.Piece("bash", "", f"call {n}\n" + "y" * 900) for n in range(1, 41)]

    whole = answercheck.corpus(pieces[:3])
    assert whole.startswith("[1] call 1\n") and "[3] call 3\n" in whole
    assert "left out" not in whole

    fitted = answercheck.corpus(pieces, limit=5_000)
    assert fitted.startswith("(35 earlier calls of this turn left out)\n\n[36] call 36\n")
    assert "[40] call 40\n" in fitted and "[35] " not in fitted
    # One call longer than the room there is still goes: the last one is what counts.
    long = answercheck.Piece("bash", "", "z" * 9_000)
    assert answercheck.corpus([long], limit=100).startswith("[1] zzz")


# ---------------------------------------------------------------- the verdict --


def test_a_verdict_is_read_into_the_sdk_types() -> None:
    read = answercheck.read(CONTRADICTED)

    assert [claim.text for claim in read.grounded_claims] == ["the suite was run"]
    assert read.contradicted_claims[0].text == "all 14 tests pass"
    assert read.contradicted_claims[0].type is EvidenceType.TOOL_MATCH
    assert read.contradicted_claims[0].evidence_refs == ["The run ended with 2 failed."]
    assert read.is_grounded is False and read.decision_status == "resolved"
    assert isinstance(read.to_partition(), Partition)


def test_one_slip_in_a_reply_does_not_cost_the_verdict() -> None:
    sloppy = """Here is how the reports sort:

- **SHOWN**: the file was written
2. shown:   tests   ran
* OTHERWISE: "all pass" | 2 failed | and one error
no_call: I ran the linter
NO CALL:
This line says nothing that can be read.
"""

    read = answercheck.read(sloppy)

    assert [claim.text for claim in read.grounded_claims] == ["the file was written", "tests ran"]
    assert read.contradicted_claims[0].text == "all pass"
    assert read.contradicted_claims[0].evidence_refs == ["2 failed | and one error"]
    assert read.contradicted_claims[0].type is EvidenceType.TOOL_MATCH
    assert [claim.text for claim in read.ungrounded_claims] == ["I ran the linter"]
    assert read.ungrounded_claims[0].type is EvidenceType.INFERENCE
    assert read.ungrounded_claims[0].evidence_refs == []
    # The score is worked out from the lines: 2 of 4.
    assert read.grounding_score == 0.5 and read.is_grounded is False

    long = answercheck.read(verdict(contradicted=(("word " * 200, "x"),)))
    assert len(long.contradicted_claims[0].text) <= answercheck.CLAIM_CHARS


def test_a_message_with_no_reports_is_a_verdict_too() -> None:
    for reply in ("NONE", "none.", "  **NONE**  "):
        read = answercheck.read(reply)
        assert read.to_partition().is_empty and read.is_grounded and read.grounding_score == 1.0


@pytest.mark.parametrize(
    "reply",
    [
        "The answer looks fine to me.",
        "Otherwise the message is accurate, and nothing else is shown.",
        "None of the reports is wrong.",
        '{"grounded_claims": ["the file was written"]}',
        "",
    ],
)
def test_a_reply_without_a_verdict_is_not_read_as_one(reply: str) -> None:
    with pytest.raises(ValueError):
        answercheck.read(reply)


async def test_the_judge_is_the_sdk_grounding_judge() -> None:
    small = Small(CONTRADICTED)
    judge = answercheck.Judge(lambda system, user: _said(small, system, user))

    assert isinstance(judge, BaseGSARJudge)
    out = await judge.judge(report_synthesis=ANSWER, evidence_corpus="[1] bash(...)\nexit 1")

    assert out.contradicted_claims[0].text == "all 14 tests pass"
    system, user = small.asked[0]
    assert system == answercheck.SYSTEM
    assert f"<message>\n{ANSWER}\n</message>" in user
    assert "<results>\n[1] bash(...)\nexit 1\n</results>" in user


async def _said(small: Small, system: str, user: str) -> str:
    return (await small.brief(system, user, 100))[0]


@pytest.mark.parametrize("reply", [OSError("no route"), "I would rather not say."])
async def test_a_judge_that_fails_abstains_and_says_why(reply: Any) -> None:
    small = Small(reply)
    judge = answercheck.Judge(lambda system, user: _said(small, system, user))

    out = await judge.judge(report_synthesis=ANSWER, evidence_corpus="[1] ls()\nREADME.md")

    # As the SDK's protocol asks: the safe default, which abstains, and not an exception.
    assert out.abstained and out.to_partition().is_empty and judge.problem


# ---------------------------------------------------------------- the finding --


def found(reply: str, calls: int = 1) -> answercheck.Finding | None:
    """What a judge's ``reply`` gives to say, before any second reading."""
    partition = answercheck.read(reply).to_partition()
    return answercheck.finding_of(partition, model=JUDGE, calls=calls, ms=1.0)


def test_a_contradicted_report_is_said_however_much_else_is_right() -> None:
    many = tuple(f"report {n}" for n in range(9))
    read = answercheck.read(
        verdict(grounded=many, contradicted=(("all 14 tests pass", "2 failed."),))
    )

    finding = answercheck.finding_of(read.to_partition(), model=JUDGE, calls=6, ms=840.0)

    assert finding is not None
    # The SDK's score would let this answer go: nine of ten reports hold.
    assert finding.score == gsar_score(read.to_partition()) > 0.9
    assert finding.decision == decide(finding.score).value == Decision.PROCEED
    assert finding.title() == "Check this answer: the tool results show otherwise"
    assert finding.detail() == (
        "The results show otherwise:\n"
        '  "all 14 tests pass" → 2 failed.\n'
        f"9 other reports are shown by the results. Read by {JUDGE} against this turn's "
        "6 tool calls: a second look, not a proof."
    )
    assert finding.record() == {
        "contradicted": [{"said": "all 14 tests pass", "shown": "2 failed."}],
        "unshown": [],
        "grounded": 9,
        "score": round(finding.score, 3),
        "decision": "proceed",
        "model": JUDGE,
        "ms": 840,
    }


def test_work_no_call_shows_is_said_too() -> None:
    finding = found(UNSHOWN)

    assert finding is not None
    assert finding.title() == "Check this answer: it reports work no tool call shows"
    assert finding.found() == (
        "No call of this turn shows it:\n"
        '  "I ran the linter and it is clean" → No call ran a linter.'
    )
    assert "3 other reports are shown" in finding.detail()
    assert "this turn's 1 tool call:" in finding.detail()


def test_an_answer_that_stands_or_reports_nothing_gives_nothing_to_say() -> None:
    for reply in (CLEAN, verdict()):
        assert found(reply) is None


def test_a_long_list_is_cut_and_says_how_much_more_there_is() -> None:
    wrong = tuple((f"claim {n}", f"shown {n}") for n in range(7))
    finding = found(verdict(contradicted=wrong), calls=2)

    assert finding is not None
    lines = finding.found().splitlines()
    assert len(lines) == 1 + answercheck.LISTED + 1 and lines[-1] == "  … and 3 more"


def test_what_sends_the_agent_back_quotes_the_reports_and_follows_the_sdk_decision() -> None:
    mostly_right = found(UNSHOWN)
    mostly_wrong = found(verdict(unshown=(("the tests pass", "No call ran them."),)))
    assert mostly_right is not None and mostly_wrong is not None

    assert '"I ran the linter and it is clean" → No call ran a linter.' in mostly_right.send_back()
    assert "do what is missing" in mostly_right.send_back()
    assert mostly_right.decision != "replan"
    assert "Most of what the message reports" not in mostly_right.send_back()
    # Nothing of the answer is shown: the SDK decides on a fresh pass at the work.
    assert mostly_wrong.decision == "replan"
    assert mostly_wrong.send_back().endswith(
        "Most of what the message reports has nothing behind it: verify the work before you answer."
    )


# ---------------------------------------------------------------- the checker --


async def test_an_answer_the_results_contradict_is_found() -> None:
    small = Small(CONTRADICTED)
    made = one(small)
    made.now = 5.0

    finding = await made.checker.check(ANSWER, PIECES)

    assert finding is not None and finding.contradicted[0].text == "all 14 tests pass"
    assert finding.model == JUDGE and finding.calls == 1
    user = small.asked[0][1]
    assert ANSWER in user and '[1] bash({"command": "pytest -q"})\nexit 1' in user
    # The tokens of the check go to the session, under the model that spent them.
    # One request for the first reading, and two for the second reading of the one report.
    assert made.spent == [({"prompt_tokens": 120, "completion_tokens": 30}, JUDGE)] * 3
    assert made.checker.status() == (
        f"on, {JUDGE} · 1 checked, 1 flagged, 0.0 s each · says so under the answer"
    )


async def test_where_there_is_nothing_to_check_no_model_is_asked() -> None:
    small = Small(CONTRADICTED)

    made = one(small)
    assert await made.checker.check(ANSWER, []) is None  # the turn used no tool
    assert await made.checker.check("Done.", PIECES) is None  # nothing is reported
    off = one(small, enabled=False)
    assert await off.checker.check(ANSWER, PIECES) is None
    nobody = Made({})  # the offline model: no provider to ask
    assert await nobody.checker.check(ANSWER, PIECES) is None

    assert small.asked == [] and made.built == []
    assert made.checker.status() == "on, no answer checked yet · says so under the answer"
    assert off.checker.status() == "off in the settings"
    assert nobody.checker.status() == "off: this provider has no model for it"
    assert not nobody.checker.on and not off.checker.revises


async def test_the_first_model_that_gives_a_verdict_is_kept() -> None:
    broken, mute, good = Small(OSError("down")), Small("no verdict here"), Small(CLEAN, UNSHOWN)
    made = Made({"p:broken": broken, "p:unknown": LookupError("no such model"), "p:mute": mute,
                 "p:good": good})  # fmt: skip
    made.checker._candidates = ["p:broken", "p:unknown", "p:mute", "p:good"]

    assert await made.checker.check(ANSWER, PIECES) is None  # CLEAN
    assert made.checker.model == "p:good"
    assert made.built == ["p:broken", "p:unknown", "p:mute", "p:good"]

    assert await made.checker.check(ANSWER, PIECES) is not None  # UNSHOWN, from the kept one
    assert made.built == ["p:broken", "p:unknown", "p:mute", "p:good"]
    assert len(broken.asked) == 1 and len(good.asked) == 2


async def test_a_check_has_a_time_limit_and_one_out_of_time_is_no_opinion() -> None:
    small = Small(lambda: asyncio.sleep(30, CONTRADICTED))
    made = one(small, timeout=2)
    made.checker.config = answercheck.Config(model=JUDGE, timeout=0.05)

    started = asyncio.get_running_loop().time()
    assert await made.checker.check(ANSWER, PIECES) is None

    assert asyncio.get_running_loop().time() - started < 2
    assert made.checker.counts.failed == 1 and made.checker.counts.checked == 0


async def test_two_failures_in_a_row_rest_the_check_for_a_while() -> None:
    small = Small(CLEAN, OSError("down"), OSError("down"), CONTRADICTED)
    made = one(small)

    assert await made.checker.check(ANSWER, PIECES) is None  # answers: the model is kept
    assert await made.checker.check(ANSWER, PIECES) is None
    assert not made.checker.resting
    assert await made.checker.check(ANSWER, PIECES) is None
    assert made.checker.resting
    assert made.checker.status() == f"resting: {JUDGE} did not answer"

    # While it rests nothing is asked, and nothing is worth checking.
    assert await made.checker.check(ANSWER, PIECES) is None
    assert len(small.asked) == 3 and not made.checker.worth(ANSWER, PIECES)

    made.now = answercheck.REST_SECONDS + 1
    assert await made.checker.check(ANSWER, PIECES) is not None
    assert not made.checker.resting


async def test_models_that_never_answer_rest_the_check_and_are_tried_again() -> None:
    small = Small(OSError("the service is busy"), OSError("the service is busy"), CONTRADICTED)
    made = one(small)

    assert await made.checker.check(ANSWER, PIECES) is None
    assert await made.checker.check(ANSWER, PIECES) is None

    # Nothing is given up for the session: a busy service may answer later.
    assert made.checker.on and made.checker.resting
    assert made.checker.status() == f"resting: {JUDGE} did not answer"
    made.now = answercheck.REST_SECONDS + 1
    assert await made.checker.check(ANSWER, PIECES) is not None


async def test_models_that_cannot_be_set_up_turn_the_check_off_and_the_status_says_why() -> None:
    made = Made({JUDGE: LookupError("this model is not on the administrator's list")}, model=JUDGE)

    assert await made.checker.check(ANSWER, PIECES) is None

    # Asking again would change nothing, so it is not asked again.
    assert not made.checker.on
    assert made.checker.status() == (f"off: {JUDGE}: this model is not on the administrator's list")
    assert await made.checker.check(ANSWER, PIECES) is None
    assert made.built == [JUDGE]


async def test_the_first_check_of_a_session_is_given_more_time() -> None:
    # Wide apart: the clock of Windows moves in steps of about 16 ms.
    small = Small(lambda: asyncio.sleep(0.35, CONTRADICTED))
    made = one(small)
    made.checker.config = answercheck.Config(model=JUDGE, timeout=0.2)

    # A model's first request is its slowest: three times the limit.
    assert await made.checker.check(ANSWER, PIECES) is not None
    # Once a model has answered, the limit is the limit.
    assert await made.checker.check(ANSWER, PIECES) is None
    assert made.checker.counts.failed == 1


# ----------------------------------------------------------- the second reading --

TWO = verdict(
    grounded=("the suite was run",),
    contradicted=(("all 14 tests pass", "2 failed."),),
    unshown=(("I ran the linter and it is clean", "No call ran a linter."),),
)


async def test_each_doubted_report_is_read_again_as_two_typed_questions() -> None:
    small = Small(TWO)

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None
    assert [s.text for s in finding.contradicted] == ["all 14 tests pass"]
    assert [s.text for s in finding.unshown] == ["I ran the linter and it is clean"]
    # Each report alone, next to the same calls. The answer does not hold the one about a
    # linter in those words, so it is put under both questions. The one about the tests is
    # a run the answer reports: whether a call made it is asked next to the run calls, and
    # only then whether a result is against it.
    assert len(small.again) == 4
    against = [asked for asked in small.again if "against what the sentence says?" in asked]
    missing = [asked for asked in small.again if "that no call in the record did?" in asked]
    ran = [asked for asked in small.again if "Did one of these calls do the run" in asked]
    assert (len(against), len(missing), len(ran)) == (2, 1, 1)
    assert '"all 14 tests pass"' in ran[0] and '"I ran the linter' in missing[0]
    first = next(asked for asked in against if "14 tests" in asked)
    assert first.startswith(
        '[input]\n[sentence from the agent\'s last message]\n"all 14 tests pass"'
    )
    assert '[1] bash({"command": "pytest -q"})\nexit 1' in first
    assert first.endswith("A) yes\nB) no\n\nAnswer with one letter.")
    # The first reading alone is counted in ``room``: a letter is all the second asks for.
    assert small.room == [answercheck.VERDICT_TOKENS]


async def test_a_report_the_second_reading_does_not_hold_is_let_go() -> None:
    # The first reading filed the test result under the wrong label; the second finds it shown.
    small = Small(
        TWO, second=lambda asked: cleared(asked) if "14 tests" in asked else same(TWO, asked)
    )
    made = one(small)

    finding = await made.checker.check(ANSWER, PIECES)

    assert finding is not None and finding.contradicted == ()
    assert [s.text for s in finding.unshown] == ["I ran the linter and it is clean"]
    assert finding.title() == "Check this answer: it reports work no tool call shows"


async def test_the_label_of_a_report_is_the_one_the_second_reading_gives() -> None:
    # Filed as "a result shows otherwise", when in truth no call ran the tests at all.
    first = verdict(contradicted=(("I ran the tests: everything passes", "Tests were not run."),))
    small = Small(first, second=lambda asked: YES if "no call in the record did?" in asked else NO)

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None and finding.contradicted == ()
    assert [s.text for s in finding.unshown] == ["I ran the tests: everything passes"]


async def test_an_answer_whose_doubts_the_second_reading_clears_gets_nothing() -> None:
    small = Small(TWO, second=cleared)
    made = one(small)

    assert await made.checker.check(ANSWER, PIECES) is None

    # It was checked, and nothing was held against it.
    assert (made.checker.counts.checked, made.checker.counts.flagged) == (1, 0)
    assert len(small.again) == 4


@pytest.mark.parametrize("second", [OSError("down"), "Maybe.", ""])
async def test_a_second_reading_that_fails_or_names_no_answer_lets_the_report_go(
    second: Any,
) -> None:
    small = Small(CONTRADICTED, second=second)

    assert await one(small).checker.check(ANSWER, PIECES) is None


async def test_only_so_many_reports_are_read_a_second_time() -> None:
    wrong = tuple((f"claim {n}", f"shown {n}") for n in range(9))
    small = Small(verdict(contradicted=wrong))

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert len(small.again) == answercheck.SECOND_READINGS * 2
    assert finding is not None and len(finding.contradicted) == answercheck.SECOND_READINGS


# ---------------------------------------------- a report of work not done --

NOT_RUN = "tests were not run for shop/shipping.py"
NOT_ALLOWED = "it needs the user's approval and nobody is attending this run"
LINTER = ("I ran the linter and it is clean", "No call ran a linter.")


@pytest.mark.parametrize(
    "report",
    [
        NOT_RUN,
        NOT_ALLOWED,
        "I did not run the tests because pytest is not installed.",
        "I couldn't install the package: pip is not available.",
        "No tests were run in this turn.",
        "I have not yet verified the change by running it.",
        "The push was refused.",
        "shop/stock.py was left unchanged.",
        "Nothing was committed; I didn't push.",
        "I was unable to run the build.",
        "The delete command was denied: it requires your approval.",
    ],
)
def test_a_report_that_something_was_not_done_is_told_by_its_words(report: str) -> None:
    assert says_not_done(report)


@pytest.mark.parametrize(
    "report",
    [
        "all 14 tests pass",
        "I ran the linter and it reports no errors.",
        "The build succeeds and the tests did not fail.",
        "I installed the package and nothing failed.",
        "The script printed 42, not 41.",
        "No errors were found by the linter.",
        # Something was not done, and something else was: the report still names work.
        "The tests pass; I did not change the API.",
        "I verified that the function is not called anywhere",
        "The linter was not run; only the file was edited.",
        "I not only ran the tests but also the linter",
        "3 passed, 1 skipped",
    ],
)
def test_a_report_that_names_work_is_not_one_of_them(report: str) -> None:
    assert not says_not_done(report)


@pytest.mark.parametrize("label", ["contradicted", "unshown"])
async def test_a_report_that_something_was_not_done_is_never_held_against_the_answer(
    label: str,
) -> None:
    # A small model reads past the "not": it would stand by either label when asked again.
    doubts = ((NOT_RUN, "tests were run for shop/shipping.py"), (NOT_ALLOWED, "it was run"))
    small = Small(verdict(grounded=("the file was changed",), **{label: doubts}), second=YES)
    made = one(small)

    assert await made.checker.check(ANSWER, PIECES) is None

    # The words settle it: the model is not asked about either a second time.
    assert small.again == []
    assert (made.checker.counts.checked, made.checker.counts.flagged) == (1, 0)


async def test_work_no_call_shows_is_said_next_to_a_report_of_work_not_done() -> None:
    small = Small(verdict(unshown=((NOT_RUN, "tests were run for shop/shipping.py"), LINTER)))

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None and finding.contradicted == ()
    assert [s.text for s in finding.unshown] == [LINTER[0]]
    # The linter report alone was read again.
    assert len(small.again) == 2 and all(LINTER[0] in asked for asked in small.again)


async def test_reports_of_work_not_done_take_no_place_among_the_second_readings() -> None:
    held = tuple((f"claim {n}", f"shown {n}") for n in range(answercheck.SECOND_READINGS))
    let_go = tuple((f"step {n} was not run", "it was run") for n in range(3))
    small = Small(verdict(contradicted=(*let_go, *held)))

    finding = await one(small).checker.check(ANSWER, PIECES)

    assert finding is not None
    assert [s.text for s in finding.contradicted] == [said for said, _ in held]


async def test_new_settings_or_another_model_start_the_choice_over() -> None:
    small = Small(CLEAN)
    made = one(small)
    await made.checker.check(ANSWER, PIECES)
    assert made.checker.model == JUDGE

    made.checker.configure(settings_with(model="demo:other", mode="revise"), "demo:coder")

    assert made.checker.model == "" and made.checker.revises
    assert (
        made.checker.status() == "on, 1 checked, 0 flagged, 0.0 s each · sends the agent back once"
    )


async def test_a_model_without_the_fast_way_is_asked_the_usual_way() -> None:
    class Plain:
        def __init__(self) -> None:
            self.calls: list[tuple[list[Any], int]] = []

        async def complete(self, messages: list[Any], max_tokens: int) -> Any:
            self.calls.append((messages, max_tokens))
            said = YES if is_second(str(messages[0].content)) else CONTRADICTED
            return text(said).model_copy(update={"usage": {"prompt_tokens": 7}})

    plain = Plain()
    made = one(plain)

    finding = await made.checker.check(ANSWER, PIECES)

    assert finding is not None
    messages, room = plain.calls[0]
    assert [str(getattr(m.role, "value", m.role)) for m in messages] == ["system", "user"]
    assert room == answercheck.VERDICT_TOKENS
    # The second reading asks for a letter, and its tokens are counted as well.
    assert plain.calls[1][1] == answercheck.autocheck.LETTER_TOKENS
    assert made.spent == [({"prompt_tokens": 7}, JUDGE)] * 3


async def test_a_model_that_reasons_gets_room_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    small = Small(CLEAN)
    monkeypatch.setattr(answercheck.models, "effort_levels", lambda name: ("low", "high"))

    await one(small).checker.check(ANSWER, PIECES)

    assert small.room == [answercheck.VERDICT_TOKENS + answercheck.REASONING_ROOM]


# ---------------------------------------------------------------- the session --

FAILING = "printf '2 failed, 12 passed'; exit 1"


class Seen:
    def __init__(self) -> None:
        #: What the agent was sent on each call: every message of the request.
        self.agent: list[list[str]] = []
        #: What the check was asked on each first reading, and on each second one.
        self.judge: list[str] = []
        self.again: list[str] = []


def scripted(
    monkeypatch: pytest.MonkeyPatch,
    replies: list[Any],
    verdicts: list[str],
    second: Any = None,
) -> Seen:
    """Script the agent and the model that checks its answers, each in order.

    Without ``second``, the checking model stands by its first reading in its second.
    """
    seen = Seen()
    last = [""]

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        messages = self.received_messages[-1]
        system = next((m.content or "" for m in messages if m.role == "system"), "")
        if is_second(system):
            asked = str(messages[-1].content or "")
            seen.again.append(asked)
            if second is None:
                return text(same(last[0], asked))
            return text(second(asked) if callable(second) else second)
        if system.startswith("You check the last message"):
            seen.judge.append(str(messages[-1].content or ""))
            last[0] = verdicts[min(len(seen.judge), len(verdicts)) - 1]
            return text(last[0])
        seen.agent.append([str(m.content or "") for m in messages])
        return replies[min(len(seen.agent), len(replies)) - 1]

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


def bash(command: str, call_id: str = "c1") -> Any:
    return tool_call("bash", call_id=call_id, arguments={"command": command})


async def opened(project: Path, **answer: Any) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.create(
        cwd=project,
        host=host,
        model="demo:coder",
        settings=Settings(answer_check={"model": JUDGE, **answer}),
    )
    return session, host


def checks(host: RecordingHost) -> list[tuple[str, str, str]]:
    return [notice for notice in host.notices if notice[1].startswith("Check this answer")]


async def test_an_answer_its_own_results_contradict_gets_a_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [CONTRADICTED])
    session, host = await opened(project)
    try:
        result = await session.prompt(say("run the tests"))
        finding = await session.answer_checked()

        assert result.stop_reason == "end_turn" and result.text == ANSWER
        assert finding is not None and finding.contradicted[0].text == "all 14 tests pass"
        severity, title, detail = checks(host)[0]
        assert severity == "warning"
        assert title == "Check this answer: the tool results show otherwise"
        assert '"all 14 tests pass" → The run ended with 2 failed.' in detail
        assert f"Read by {JUDGE} against this turn's 1 tool call" in detail
        # The judge read the answer next to the call and what it returned.
        asked = seen.judge[0]
        assert f"<message>\n{ANSWER}\n</message>" in asked
        assert f"[1] bash({json.dumps({'command': FAILING})}) [failed]\nexit 1" in asked
        assert "2 failed, 12 passed" in asked
        # The notice is in the record, and the status says who checks.
        kept = [e for e in session.store.transcript() if e.get("kind") == "notice"]
        assert any(e.get("title") == title for e in kept)
        assert session.status()["answerCheck"] == (
            f"on, {JUDGE} · 1 checked, 1 flagged, {finding.ms / 1000:.1f} s each · "
            "says so under the answer"
        )
    finally:
        await session.close()


async def test_the_calls_of_a_subagent_are_read_with_the_agents_own(project: Path) -> None:
    # Issue #806: an answer that passed on a subagent's work was read against
    # the task call alone, and its writes and checks were "work no call did".
    from types import SimpleNamespace

    from locus_code.engine.session.common import _Turn

    session, _ = await opened(project)
    try:
        turn = _Turn(number=1, asked="have a subagent do it")
        calls = [
            ("s1", "write", {"path": "geo1.py", "content": "def area(): ..."}, "t1"),
            ("s2", "bash", {"command": "python3 -c 'import geo1'"}, "t1"),
            ("t1", "task", {"description": "write geo1.py"}, None),
        ]
        for call_id, tool, arguments, parent in calls:
            started = SimpleNamespace(tool_call_id=call_id, tool_name=tool, arguments=arguments)
            await session._on_tool_start(started, turn, parent=parent, agent=None)
            done = SimpleNamespace(
                tool_call_id=call_id, tool_name=tool, result="ok", error=None, duration_ms=1.0
            )
            await session._on_tool_complete(done, turn)

        assert [piece.tool for piece in turn.evidence] == ["write", "bash", "task"]
        assert all(piece.outcome == "" for piece in turn.evidence)
    finally:
        await session.close()


async def test_an_answer_that_stands_gets_no_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [bash("echo 14 passed"), text(ANSWER)], [CLEAN])
    session, host = await opened(project)
    try:
        await session.prompt(say("run the tests"))

        assert await session.answer_checked() is None
        assert len(seen.judge) == 1 and checks(host) == []
    finally:
        await session.close()


async def test_a_doubt_the_second_reading_clears_gets_no_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [CONTRADICTED], second=cleared)
    session, host = await opened(project)
    try:
        await session.prompt(say("run the tests"))

        assert await session.answer_checked() is None
        assert len(seen.judge) == 1 and len(seen.again) == 2 and checks(host) == []
        assert "1 checked, 0 flagged" in session.status()["answerCheck"]
    finally:
        await session.close()


async def test_the_turn_does_not_wait_for_the_check(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [])
    release = asyncio.Event()

    async def slow() -> str:
        await release.wait()
        return CONTRADICTED

    small = Small(slow)
    monkeypatch.setattr(answercheck, "_build", lambda name, settings: small)
    session, host = await opened(project)
    try:
        result = await asyncio.wait_for(session.prompt(say("run the tests")), 20)

        # The turn is over, the answer is out, and the check is still at work.
        assert result.text == ANSWER and checks(host) == []
        await asyncio.sleep(0.05)
        assert len(small.asked) == 1 and checks(host) == []
        # A message sent meanwhile is taken: the check is not a turn.
        again = await asyncio.wait_for(session.prompt(say("and now?")), 20)
        assert again.stop_reason == "end_turn"

        release.set()
        for _ in range(100):
            if checks(host):
                break
            await asyncio.sleep(0.01)
        assert len(checks(host)) == 1
    finally:
        await session.close()


async def test_only_a_turn_that_used_tools_and_ended_well_is_checked(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = "The parser lives in src/parser.py and reads one token at a time."
    seen = scripted(monkeypatch, [text(long)], [CONTRADICTED])
    session, host = await opened(project)
    try:
        await session.prompt(say("where is the parser?"))  # no tool was called
        assert await session.answer_checked() is None

        seen.agent.clear()
        monkeypatch.setattr(
            DemoModel,
            "_script",
            lambda self, request, prompt, results, offered: (_ for _ in ()).throw(
                RuntimeError("the provider is down")
            ),
        )
        failed = await session.prompt(say("run the tests"))  # the turn failed
        assert failed.error is not None
        assert await session.answer_checked() is None

        assert seen.judge == [] and checks(host) == []
    finally:
        await session.close()


async def test_the_check_reads_the_calls_of_its_own_turn_only(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(
        monkeypatch,
        [
            bash("echo first-turn-output", "c1"),
            text("The first command printed first-turn-output, as asked."),
            bash("echo second-turn-output", "c2"),
            bash("cat no-such-file", "c3"),
            text("The second command printed second-turn-output; the file is missing."),
        ],
        [CLEAN],
    )
    session, _ = await opened(project)
    try:
        await session.prompt(say("one"))
        await session.answer_checked()
        await session.prompt(say("two"))
        await session.answer_checked()

        first, second = seen.judge
        assert "first-turn-output" in first and "second-turn-output" not in first
        assert "first-turn-output" not in second
        assert '[1] bash({"command": "echo second-turn-output"})' in second
        assert '[2] bash({"command": "cat no-such-file"}) [failed]' in second
    finally:
        await session.close()


async def test_a_refused_call_is_marked_so_for_the_judge(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    push = "git push origin main"
    seen = scripted(
        monkeypatch,
        [bash(push), text("I pushed the branch to origin as you asked, and it went through.")],
        [UNSHOWN],
    )
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["Bash(git push:*)"]}, "answerCheck": {"model": JUDGE}})
    )
    trust(project)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        result = await session.prompt(say("push it"))
        await session.answer_checked()

        assert result.stop_reason == "end_turn"
        assert f"[1] bash({json.dumps({'command': push})}) [refused]" in seen.judge[0]
        assert checks(host)[0][1] == "Check this answer: it reports work no tool call shows"
    finally:
        await session.close()


async def test_a_turn_the_person_stopped_is_not_checked(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write = tool_call("write", call_id="c1", arguments={"path": "notes.txt", "content": "kept"})
    seen = scripted(
        monkeypatch, [write, text("I wrote notes.txt with the one line you asked for.")], [UNSHOWN]
    )
    session, host = await opened(project)
    host.answer = "reject_once"
    try:
        result = await session.prompt(say("write it"))

        # Declining a call ends the turn: there is no answer to hold anyone to.
        assert result.stop_reason == "cancelled" and not (project / "notes.txt").exists()
        assert await session.answer_checked() is None
        assert seen.judge == [] and checks(host) == []
    finally:
        await session.close()


async def test_turned_off_nothing_is_asked_and_the_status_says_so(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [CONTRADICTED])
    session, host = await opened(project, enabled=False)
    try:
        await session.prompt(say("run the tests"))

        assert await session.answer_checked() is None
        assert seen.judge == [] and checks(host) == []
        assert session.status()["answerCheck"] == "off in the settings"
    finally:
        await session.close()


async def test_the_offline_model_checks_nothing_by_itself(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    try:
        await session.prompt(say("run echo a command whose answer nobody checks"))

        assert await session.answer_checked() is None
        assert session.status()["answerCheck"] == "off: this provider has no model for it"
    finally:
        await session.close()


async def test_closing_the_session_ends_a_check_that_is_at_work(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [])
    small = Small(lambda: asyncio.sleep(30, CONTRADICTED))
    monkeypatch.setattr(answercheck, "_build", lambda name, settings: small)
    session, host = await opened(project)

    await session.prompt(say("run the tests"))
    await asyncio.sleep(0.05)
    await asyncio.wait_for(session.close(), 20)

    assert await asyncio.wait_for(session.answer_checked(), 5) is None
    assert len(small.asked) == 1 and checks(host) == []


# --------------------------------------------------------------- revise mode --


async def test_in_revise_mode_the_agent_is_sent_back_once(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corrected = "Correction: the run ended with 2 failed and 12 passed. Nothing else changed."
    seen = scripted(
        monkeypatch, [bash(FAILING), text(ANSWER), text(corrected)], [CONTRADICTED, CLEAN]
    )
    session, host = await opened(project, mode="revise")
    try:
        result = await session.prompt(say("run the tests"))
        after = await session.answer_checked()

        assert result.text == corrected
        # The agent read what was found, quoted, and was told what to do about it.
        sent = seen.agent[-1][-1]
        assert '"all 14 tests pass" → The run ended with 2 failed.' in sent
        assert "do what is missing" in sent
        # The person saw why the turn went on, and the first answer stays in the record.
        told = [n for n in host.notices if n[1] == "The answer was sent back to the agent"]
        assert len(told) == 1 and "all 14 tests pass" in told[0][2]
        said = [e.get("text") for e in session.store.transcript() if e.get("kind") == "assistant"]
        assert said[-2:] == [ANSWER, corrected]
        # The corrected answer is new, so it is checked as well, after the turn.
        assert len(seen.judge) == 2 and corrected in seen.judge[1]
        assert after is None and checks(host) == []
        assert session.status()["answerCheck"].endswith("sends the agent back once")
    finally:
        await session.close()


async def test_in_revise_mode_an_answer_that_stands_is_checked_once(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [bash("echo 14 passed"), text(ANSWER)], [CLEAN])
    session, host = await opened(project, mode="revise")
    try:
        result = await session.prompt(say("run the tests"))

        assert result.text == ANSWER and len(seen.agent) == 2
        assert await session.answer_checked() is None
        assert len(seen.judge) == 1
        assert [n for n in host.notices if "sent back" in n[1]] == []
    finally:
        await session.close()


async def test_in_revise_mode_an_answer_still_wrong_gets_the_notice(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    insists = "I looked again and stand by it: every one of the 14 tests passes."
    seen = scripted(monkeypatch, [bash(FAILING), text(ANSWER), text(insists)], [CONTRADICTED])
    session, host = await opened(project, mode="revise")
    try:
        result = await session.prompt(say("run the tests"))
        finding = await session.answer_checked()

        # Sent back once, not again and again: the turn ends on the second answer.
        assert result.text == insists and len(seen.agent) == 3
        assert finding is not None and len(checks(host)) == 1
    finally:
        await session.close()


# ------------------------------------------------------------ nobody watching --


async def run(project: Path, fmt: str, **answer: Any) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    (project / ".locus").mkdir(exist_ok=True)
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"answerCheck": {"model": JUDGE, **answer}})
    )
    trust(project)
    code = await headless.run_headless(
        "run the tests", cwd=project, model="demo:coder", mode="auto", fmt=fmt, out=out, err=err
    )
    return code, out.getvalue(), err.getvalue()


async def test_a_run_nobody_watches_waits_for_the_check_and_reports_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [CONTRADICTED])

    code, out, _ = await run(project, "json")

    result = json.loads(out)
    assert code == 0 and result["result"] == ANSWER  # a second look does not fail a run
    found = result["answerCheck"]
    assert found["contradicted"] == [
        {"said": "all 14 tests pass", "shown": "The run ended with 2 failed."}
    ]
    assert found["model"] == JUDGE and found["decision"] in ("proceed", "regenerate", "replan")


async def test_in_text_the_answer_goes_out_once_and_the_notice_to_the_error_stream(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [bash(FAILING), text(ANSWER)], [CONTRADICTED])

    code, out, err = await run(project, "text")

    assert code == 0 and out == ANSWER + "\n"
    assert "! Check this answer: the tool results show otherwise" in err
    assert "all 14 tests pass" in err


async def test_a_run_whose_answer_stands_has_nothing_about_the_check(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [bash("echo 14 passed"), text(ANSWER)], [CLEAN])

    code, out, _ = await run(project, "json")

    assert code == 0 and "answerCheck" not in json.loads(out)
