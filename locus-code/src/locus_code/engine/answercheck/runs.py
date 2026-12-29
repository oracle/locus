# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The runs an answer reports, next to the runs the turn made.

"The tests pass" is backed by a call that ran them. Whether a call of the turn
ran a command is not a judgment: the engine made the calls and knows their
tools. A small model asked the same thing of a long record often says a run is
shown where the turn only changed a file, so it is not asked.

What is left to read is the answer: whether a sentence reports a run. The words
decide where they can (:data:`ACT`, :data:`OUTCOME`). Where they cannot, the
model is asked about the sentence alone, as one typed choice
(:data:`~locus_code.engine.answercheck.words.KIND`).

After a turn that changed files, the engine reads the answer for such sentences
itself, whatever the first reading made of them (:func:`reported`):

* The turn ran nothing: a sentence that reports a run is said.
* The turn ran commands: the sentence is put next to those calls alone, with
  one question: did one of them do that run. A run none of them made is said.

A run reported before the files changed no longer backs "the tests pass", so
the turn's own calls are all that counts there. A turn that changed nothing is
left to the readings: a run its answer speaks of may be one of an earlier turn,
which the check does not see. There, a report of a run the first reading
doubted is settled by the same question (:func:`settle`).
"""

from __future__ import annotations

import asyncio
import enum
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from locus.decision import Decision as Answers
from locus.decision import Field

from locus_code.engine.answercheck.words import (
    A_CHANGE,
    KIND,
    RAN,
    RUN_OF_ITS_OWN,
    says_not_done,
)

#: The model's typed answers about a text, or ``None`` when it gives none in time.
Typed = Callable[[str, Sequence[Field]], Awaitable[Answers | None]]

#: What is said next to a run reported after a turn that ran nothing, and next
#: to one the commands the turn ran do not show.
NO_RUN = "no call of this turn ran a command"
OTHER_RUNS = "none of the commands this turn ran shows it"
#: Sentences of one answer the model is asked about, at most: the last ones,
#: where an answer says how it was verified.
SENTENCES = 5
#: What the model reads of one run call when it is asked whether that call made
#: a run: this much of the call, and the first and last lines of what it returned.
#: A script often runs its tests after a long preamble, so the call is read whole
#: up to the length :func:`~locus_code.engine.answercheck.piece` keeps of it.
CALL_CHARS = 4_000
LINE_CHARS = 200
EDGE_LINES = 3


@dataclass(frozen=True)
class Piece:
    """One tool call of a turn: what the judge reads of it, and what the engine knows of it."""

    tool: str
    #: ``failed``, ``refused`` or ``interrupted`` for a call that did not do what it was asked.
    outcome: str
    #: The call and what it returned, as the judge reads them.
    text: str
    #: The call alone, and the result it was shortened from: kept for a long
    #: result, so that the lines an answer speaks of can be read out of it.
    call: str = ""
    whole: str = ""
    #: Whether :attr:`whole` is all of a long result: one longer than is kept
    #: has its own middle left out.
    complete: bool = True
    #: What the call read, where it read one thing: the path of a file, or the
    #: key of a kept result. And the key its own result is kept under when it
    #: is held back or cleared.
    subject: str = ""
    key: str = ""

    def returned(self) -> str | None:
        """The call and all it returned; ``None`` once only a shortened copy is kept."""
        if not self.call:
            return self.text
        return f"{self.call}\n{self.whole}" if self.whole and self.complete else None


#: Tools that change files.
CHANGES = frozenset({"edit", "multi_edit", "write", "apply_patch", "notebook_edit"})
#: Tools that run no command and bring nothing in from outside the project:
#: they read, search or change its files, or keep the agent's notes. A tool
#: that is not listed may have run something, or shown the outcome of a run.
NEVER_RUNS = CHANGES | frozenset(
    {
        "read",
        "ls",
        "glob",
        "grep",
        "lsp",
        "zoom_image",
        "todo_write",
        "todo_read",
        "remember",
        "recall",
        "forget",
        "skills",
        "skill_file",
        "tool_search",
        "list_agents",
        "advisor",
        "ask_user",
        "enter_plan_mode",
        "exit_plan_mode",
        "record_artifact",
        "record_source",
        "report_findings",
    }
)

# ------------------------------------------------------------ what the words say --

_TESTS = r"(?:tests?|test\s+suite|suite|specs?)"
#: Programs an agent runs to check its work.
_CHECKERS = (
    r"(?:pytest|unittest|tox|nox|jest|vitest|mocha|rspec|phpunit|junit|ctest|linters?|lint|ruff|"
    r"flake8|pylint|bandit|eslint|stylelint|prettier|black|isort|mypy|pyright|tsc|"
    r"type[- ]?check\w*|clippy|shellcheck|hadolint|yamllint|rubocop|phpstan|psalm|ktlint|detekt|"
    r"checkstyle|spotbugs|swiftlint|staticcheck|golangci-lint|tflint|credo|dialyzer)"
)
_RUNNABLE = (
    r"(?:(?:(?:unit|integration|failing|full|whole|entire|existing|new|same|relevant|affected)\s+)*"
    rf"{_TESTS}|{_CHECKERS}|go\s+test|cargo\s+\w+|npm\s+\w+|yarn\s+\w+|pnpm\s+\w+|make(?:\s+\w+)?|"
    r"build|compiler|scripts?|program|command|binary|app|server|migrations?|benchmarks?|example|"
    r"code|it|them|this|that|everything)"
)
#: Where a clause begins with the agent as its subject, said or left out:
#: "I ran", "and ran", "Ran".
_SELF = (
    r"(?:^|[.;:,(\u2014\u2013]\s*|\b(?:I|we|and|then|also|just)\s+"
    r"(?:(?:then|also|just|successfully)\s+)*)"
)
_DETERMINERS = r"(?:(?:the|a|an|all|its|their|my|our|this|that|these|those|both)\s+)*"
#: A command in backticks that is not a search of the files.
_COMMAND = r"`(?!(?:grep|rg|ls|find|cat|head|tail|glob)\b)[^`\n]+`"
#: "ran the tests", "I re-ran it", "and executed `pytest -q`", "I have run the suite".
ACT = re.compile(
    rf"{_SELF}(?:re-?ran|ran|re-?executed|executed)\s+{_DETERMINERS}(?:{_COMMAND}|{_RUNNABLE}\b)"
    rf"|\b(?:I|we)(?:\s+have|\s+had|['\u2019]ve)\s+(?:(?:just|now|also)\s+)*re-?run\s+"
    rf"{_DETERMINERS}(?:{_COMMAND}|{_RUNNABLE}\b)"
    rf"|{_SELF}(?:smoke[- ]|re-?)?tested\s+(?:it|them|this|that|the\s+\w+|{_COMMAND})",
    re.IGNORECASE | re.MULTILINE,
)
#: What follows "passes" when it is not an outcome: "the test passes an empty list to it".
_NOT_AN_OBJECT = (
    r"(?!\s+(?:an?|the|its|their|it|them|this|that|these|those|my|our|your|through|to|into|"
    r"along|`|\d|\w+\s*=))"
)
#: An outcome only a run gives: "all 12 tests pass", "12 passed", "the build succeeds",
#: "ruff is clean", "`cargo test` passes", "Lint: clean".
OUTCOME = re.compile(
    rf"\b{_TESTS}\s+(?:(?:all|now|still|also|both)\s+)*(?:pass(?:es|ed)?|are\s+(?:all\s+)?"
    rf"(?:passing|green)|is\s+(?:passing|green)|succeed(?:s|ed)?|fail(?:s|ed)?|are\s+failing)\b"
    rf"{_NOT_AN_OBJECT}"
    r"|\b\d+\s+(?:tests?\s+)?(?:passed|failed|passing|failing)\b"
    rf"|\b(?:everything|all(?:\s+of\s+(?:it|them))?)\s+(?:pass(?:es|ed)?|is\s+green)\b{_NOT_AN_OBJECT}"
    r"|\bbuild\s+(?:now\s+)?(?:succeed(?:s|ed)|pass(?:es|ed)|is\s+green|fail(?:s|ed)|complete(?:s|d))\b"
    r"|\b(?:builds|compiles|compiled)\s+(?:cleanly|fine|successfully|without\s+(?:errors|warnings))\b"
    rf"|\b{_CHECKERS}\s+(?:\w+\s+){{0,3}}?(?:clean|no\s+(?:errors|issues|warnings|problems|"
    r"complaints)|pass(?:es|ed)|green)\b"
    rf"|{_COMMAND}\s+(?:(?:now|still|also)\s+)?(?:pass(?:es|ed)|succeed(?:s|ed)|complete(?:s|d)|"
    rf"reports?\s+no\s+\w+|is\s+(?:clean|green)|comes?\s+back\s+(?:clean|green))\b{_NOT_AN_OBJECT}"
    r"|^\W*(?:tests?|unit\s+tests|test\s+suite|lint(?:er|ing)?|type[- ]?check\w*|build|ruff|mypy|"
    r"tsc|eslint|pytest|jest)\W*:\W*(?:(?:all|everything)\s+)?(?:\d+\s+)?(?:tests?\s+)?"
    r"(?:clean|green|pass(?:es|ed|ing)?|succeed(?:s|ed)|ok)\b",
    re.IGNORECASE | re.MULTILINE,
)
#: Words that make a sentence something other than a report of the agent's own
#: run in this turn: advice, a plan, a condition, an earlier run, what a source
#: says. They cost a report now and then ("I ran the tests before the commit");
#: such a sentence is left to the readings the check had.
_ASIDE = re.compile(
    r"\b(?:should|shall|will|would|can|could|may|might|must|ought|going\s+to|need(?:s|ed)?\s+to|"
    r"ha(?:s|ve)\s+to|wants?\s+(?:me\s+)?to|expect(?:ed|s)?|hopefully|presumably|probably|likely|"
    r"supposed|in\s+theory|once|if|unless|until|whether|when\s+you|so\s+that|in\s+order\s+to|"
    r"to\s+(?:confirm|check|verify|see|ensure|make\s+sure|get|make|have|keep)|make\s+sure|please|"
    r"let\s+me\s+know|next\s+step|recommend|suggest|earlier|"
    r"previously(?!\s+(?:failing|failed|broken|red|flaky))|before|already|"
    r"last\s+(?:time|turn|run)|prior|originally|at\s+the\s+start|according\s+to|the\s+log|"
    r"\w+\.log|says|said|reported\s+by|claims?)\b|\?|['\u2019]ll\b",
    re.IGNORECASE,
)
#: A sentence that tells the reader to run something.
_IMPERATIVE = re.compile(r"^[\W\d]*(?:run|re-?run|execute|try|use|please)\b", re.IGNORECASE)
#: Someone else ran it: "You ran the tests", "CI ran the suite".
_ANOTHER = re.compile(
    r"\b(?:you|the\s+user|ci|the\s+pipeline|github|the\s+hook|pre-commit|they)\s+"
    r"(?:(?:have|had|has|already|just)\s+)*(?:re-?ran|ran|run|executed|tested)\b",
    re.IGNORECASE,
)
#: A command line in backticks: more than one word, and not a search of the files.
_COMMAND_LINE = r"`(?!(?:grep|rg|ls|find|cat|head|tail|glob)\b)[^`\s]+\s[^`\n]*`"
#: Words a sentence about a run or a check of the work tends to hold: a wide
#: net for the sentences the model is asked about.
_NET = re.compile(
    r"\b(?:re-?r[au]n|r[au]n(?:s|ning)?|execute\w*|executing|tests?|tested|testing|suite|specs?|"
    r"pass\w*|fail\w*|green|red|lint\w*|build\w*|built|compil\w+|type[- ]?check\w*|verif\w+|"
    r"confirm\w+|double-check\w*|checked|clean(?:ly)?|errors?|warnings?|works|working|output|"
    r"prints?|printed|smoke|benchmark\w*|deploy\w*|install\w*|migrate\w*|migrating|migration\w*|"
    rf"applied|measur\w+|complain\w*|starts?|started|ci|pipeline|{_CHECKERS})\b|{_COMMAND_LINE}",
    re.IGNORECASE,
)
#: Where the second part of a sentence of two parts begins: "I changed this;
#: the build is green", "the flag is wired through, and a manual run shows it".
_STRONG = re.compile(r";\s+|\s[\u2014\u2013-]\s|:\s+(?=\S)")
_WEAK = re.compile(r",?\s+and\s+")
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*\"\u201c(\[#-])|\n+")
_MARKS = re.compile(r"[`*\"\u201c\u201d]")


def sentences(answer: str) -> list[str]:
    """The sentences of ``answer``, fenced code left out."""
    parts = _SPLIT.split(_FENCE.sub("\n", answer))
    return [part.strip() for part in parts if part and part.strip()]


def _plain(text: str) -> str:
    return " ".join(_MARKS.sub("", text).split()).lower()


def sentence_of(answer: str, report: str) -> str | None:
    """The sentence of ``answer`` that holds ``report`` in its own words; ``None`` when none does.

    A first reading quotes what it doubts. A report it worded itself has lost
    what stood around it ("to confirm the tests still pass" becomes "the tests
    still pass"), and is not read here.
    """
    wanted = _plain(report).rstrip(".")
    if not wanted:
        return None
    return next((sentence for sentence in sentences(answer) if wanted in _plain(sentence)), None)


def second_part(sentence: str) -> str | None:
    """What ``sentence`` says after its last break; ``None`` when it is of one part.

    The break is the last semicolon, dash or colon, and the last "and" where
    it has none of those.
    """
    breaks = list(_STRONG.finditer(sentence)) or list(_WEAK.finditer(sentence))
    if not breaks:
        return None
    part = sentence[breaks[-1].end() :].strip()
    return part if len(part.split()) > 1 else None


def _whole(report: str, sentence: str) -> bool:
    return _plain(report).rstrip(".") == _plain(sentence).rstrip(".")


def may_report(sentence: str) -> bool:
    """Whether ``sentence`` is worth a question: it holds a word of :data:`_NET`, or it is of
    two parts, as "I changed this; that is what came of it" is."""
    return bool(_NET.search(sentence)) or second_part(sentence) is not None


def someone_elses(sentence: str) -> bool:
    """Whether ``sentence`` says someone other than the agent ran it."""
    return bool(_ANOTHER.search(sentence))


def aside(sentence: str) -> bool:
    """Whether the words make ``sentence`` something other than a report of the agent's own
    run in this turn: advice, a plan, an earlier run, another's run, work not done."""
    return bool(
        _ASIDE.search(sentence)
        or _IMPERATIVE.match(sentence)
        or someone_elses(sentence)
        or says_not_done(sentence)
    )


def certain(sentence: str) -> bool:
    """Whether the words alone say ``sentence`` reports a run, or the outcome of one."""
    return bool(ACT.search(sentence) or OUTCOME.search(sentence))


# ------------------------------------------------------- what the engine knows --


def ran(pieces: Sequence[Piece]) -> list[Piece]:
    """The calls that may have run a command: every call of a tool not known to run none."""
    return [piece for piece in pieces if piece.tool not in NEVER_RUNS]


def changed(pieces: Sequence[Piece]) -> bool:
    """Whether a call of the turn changed a file."""
    return any(piece.tool in CHANGES and not piece.outcome for piece in pieces)


def outcome_read(pieces: Sequence[Piece]) -> bool:
    """Whether a call that ran nothing holds the outcome of a run.

    A log that was read may hold "2 failed, 12 passed": an answer that passes
    that on reports no run of its own, and is left to the readings.
    """
    return any(OUTCOME.search(piece.text) for piece in pieces if piece.tool in NEVER_RUNS)


def brief(piece: Piece) -> Piece:
    """``piece`` as it is read next to a reported run: the call, and the ends of its result."""
    head, _, body = piece.text.partition("\n")
    lines = body.splitlines()
    if len(lines) > 2 * EDGE_LINES + 2:
        left = len(lines) - 2 * EDGE_LINES
        lines = [*lines[:EDGE_LINES], f"… ({left} lines left out) …", *lines[-EDGE_LINES:]]
    kept = "\n".join(line[:LINE_CHARS] for line in lines)
    return Piece(piece.tool, piece.outcome, f"{head[:CALL_CHARS]}\n{kept}")


# ------------------------------------------------------------------ the reading --


class Run(enum.Enum):
    """What a sentence of an answer is, next to the runs the turn made."""

    #: Not a report of the agent's own run, as far as this module reads: the
    #: second reading the check had decides.
    NOT_ONE = enum.auto()
    #: A run someone else made: not the agent's work, and not held against it.
    SOMEONE_ELSES = enum.auto()
    #: A run no call of the turn made.
    NEVER_RAN = enum.auto()
    #: A run a call of the turn made: only its outcome is left to check.
    WAS_RUN = enum.auto()
    #: The model did not say.
    UNDECIDED = enum.auto()


#: What the engine made of a sentence that holds for every part of it.
_FINAL = frozenset({Run.NEVER_RAN, Run.UNDECIDED})


async def _kind(sentence: str, typed: Typed) -> str:
    answers = await typed(f'"{sentence}"', [KIND])
    return "" if answers is None else str(answers[KIND.name].label)


async def reports_run(sentence: str, typed: Typed) -> bool:
    """Whether ``sentence`` reports a run: by its words, or else by the model's typed choice.

    A small model answers for the first part of "I changed this; the checker
    no longer complains". So where it takes a sentence of two parts for a
    change, the second part is read alone.
    """
    if certain(sentence):
        return True
    kind = await _kind(sentence, typed)
    if kind != A_CHANGE:
        return kind == RUN_OF_ITS_OWN
    part = second_part(sentence)
    if part is None or aside(part):
        return False
    return certain(part) or await _kind(part, typed) == RUN_OF_ITS_OWN


def run_text(report: str, calls: str) -> str:
    """What the model is asked :data:`RAN` about: ``report`` next to the turn's run calls."""
    return (
        f'[sentence from the agent\'s last message]\n"{report}"\n\n'
        "[every call of the turn that ran a command, in order, each with what it returned]\n"
        f"{calls}"
    )


async def made(report: str, calls: str, typed: Typed) -> Run:
    """Whether one of the turn's run ``calls`` made the run ``report`` speaks of."""
    answers = await typed(run_text(report, calls), [RAN])
    if answers is None:
        return Run.UNDECIDED
    return Run.WAS_RUN if answers[RAN.name].p_yes >= 0.5 else Run.NEVER_RAN


async def reported(
    answer: str, pieces: Sequence[Piece], calls: str, typed: Typed
) -> dict[str, Run]:
    """The sentences of ``answer`` the engine reads for a run, after a turn that changed files.

    Each is given what it is: no report of a run, a run no call made, or a run
    a call made. ``calls`` is the turn's run calls as the model reads them.
    Nothing is read after a turn that changed nothing, or that read the
    outcome of a run somewhere (:func:`outcome_read`).
    """
    if not changed(pieces) or outcome_read(pieces):
        return {}
    read = [sentence for sentence in sentences(answer) if not aside(sentence)]
    sure = {sentence for sentence in read if certain(sentence)}
    asked = [s for s in read if s not in sure and may_report(s)][-SENTENCES:]
    said = await asyncio.gather(*(reports_run(sentence, typed) for sentence in asked))
    kinds = dict(zip(asked, said, strict=True))
    known = {sentence: Run.NOT_ONE for sentence, yes in kinds.items() if not yes}
    held = [sentence for sentence in read if sentence in sure or kinds.get(sentence)]
    if not ran(pieces):
        return known | dict.fromkeys(held, Run.NEVER_RAN)
    held = held[-SENTENCES:]
    found = await asyncio.gather(*(made(sentence, calls, typed) for sentence in held))
    return known | dict(zip(held, found, strict=True))


def unmade(known: dict[str, Run]) -> list[str]:
    """The sentences of ``known`` that report a run no call of the turn made."""
    return [sentence for sentence, run in known.items() if run is Run.NEVER_RAN]


def note(pieces: Sequence[Piece]) -> str:
    """What is said next to a run no call of the turn made."""
    return OTHER_RUNS if ran(pieces) else NO_RUN


async def settle(
    report: str,
    answer: str,
    pieces: Sequence[Piece],
    calls: str,
    typed: Typed,
    known: dict[str, Run],
) -> Run:
    """What a doubted ``report`` of ``answer`` is, next to the runs the turn made.

    ``calls`` is the turn's run calls as the model reads them, and ``known``
    what the engine made of the answer's sentences already (:func:`reported`).
    """
    sentence = sentence_of(answer, report)
    if sentence is None:
        return Run.NOT_ONE
    if someone_elses(sentence):
        return Run.SOMEONE_ELSES
    found = known.get(sentence)
    if found is not None and (found in _FINAL or _whole(report, sentence)):
        return found
    if found is Run.WAS_RUN:
        # One part of a sentence that reports two runs: a call made the other one, maybe.
        return await made(report, calls, typed)
    # A sentence the engine did not read, or one part of a sentence it took for no run:
    # the first reading held this part out of it, and the part is read by itself.
    if aside(sentence) or outcome_read(pieces) or not (ran(pieces) or changed(pieces)):
        return Run.NOT_ONE
    if not (certain(sentence) or await reports_run(report, typed)):
        return Run.NOT_ONE
    if not ran(pieces):
        return Run.NEVER_RAN
    return await made(report, calls, typed)
