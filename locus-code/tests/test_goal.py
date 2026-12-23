# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A goal the session works toward until a check says it is met: ``/goal``."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import goal, headless
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings
from locus_code.engine.store import SessionStore

NOT_YET = '{"met": false, "blocked": false, "reason": "the tests were not run after the change"}'
MET = '{"met": true, "blocked": false, "reason": "pytest ran after the change and passed"}'
BLOCKED = '{"met": false, "blocked": true, "reason": "the agent asked which database to use"}'


class Seen:
    def __init__(self) -> None:
        #: What the agent was sent on each call: every message of the request.
        self.agent: list[list[str]] = []
        #: What the check was asked on each call.
        self.judge: list[str] = []


def scripted(monkeypatch: pytest.MonkeyPatch, replies: list[Any], verdicts: list[str]) -> Seen:
    """Script the agent and the model that checks the goal, each in order."""
    seen = Seen()

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        messages = self.received_messages[-1]
        system = next((m.content or "" for m in messages if m.role == "system"), "")
        if system.startswith("You check whether"):
            seen.judge.append(str(messages[-1].content or ""))
            return text(verdicts[min(len(seen.judge), len(verdicts)) - 1])
        seen.agent.append([str(m.content or "") for m in messages])
        return replies[min(len(seen.agent), len(replies)) - 1]

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


async def opened(project: Path, **settings: Any) -> tuple[Session, RecordingHost]:
    host = RecordingHost()
    session = await Session.create(
        cwd=project, host=host, model="demo:coder", settings=Settings(**settings)
    )
    return session, host


def titles(host: RecordingHost) -> list[str]:
    return [title for _, title, _ in host.notices]


# ---------------------------------------------------------- the verdict --


def test_a_verdict_is_read_from_the_checks_reply() -> None:
    assert goal.read_verdict(MET) == goal.Verdict(
        met=True, blocked=False, reason="pytest ran after the change and passed"
    )
    fenced = f"Here is my verdict:\n```json\n{NOT_YET}\n```"
    assert goal.read_verdict(fenced).reason == "the tests were not run after the change"
    assert goal.read_verdict(BLOCKED).blocked
    assert not goal.read_verdict('{"met": true, "blocked": true, "reason": "x"}').blocked
    assert goal.read_verdict('{"met": false}').reason == "the check gave no reason"
    long = goal.read_verdict(json.dumps({"met": False, "reason": "word " * 300}))
    assert len(long.reason) <= goal.REASON_CHARS and long.reason.endswith("…")


@pytest.mark.parametrize(
    "answer", ["I think it is done.", "{not json}", '{"met": "yes"}', '["met"]', ""]
)
def test_a_reply_without_a_verdict_is_an_error(answer: str) -> None:
    with pytest.raises(goal.GoalError):
        goal.read_verdict(answer)


def test_the_settings_choose_the_checking_model_and_the_number_of_checks() -> None:
    assert goal.judge_model(Settings(), "demo:coder") == "demo:coder"
    assert goal.judge_model(Settings(goal={"model": "demo:judge"}), "demo:coder") == "demo:judge"
    assert goal.checks_per_turn(Settings()) == goal.CHECKS
    assert goal.checks_per_turn(Settings(goal={"checks": 3})) == 3
    assert goal.checks_per_turn(Settings(goal={"checks": 0})) == 1
    assert goal.checks_per_turn(Settings(goal={"checks": 999})) == goal.MAX_CHECKS
    assert goal.checks_per_turn(Settings(goal={"checks": "many"})) == goal.CHECKS
    assert goal.clean("  all   tests\n pass ") == "all tests pass"
    assert len(goal.clean("x" * 5000)) == goal.GOAL_CHARS


# --------------------------------------------------------- the session --


async def test_the_agent_is_sent_on_until_the_goal_is_met(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(
        monkeypatch,
        [text("I changed the parser."), text("I ran pytest: 12 passed.")],
        [NOT_YET, MET],
    )
    session, host = await opened(project)

    result = await session.prompt(say("/goal every test in tests/ passes"))

    assert result.text == "I ran pytest: 12 passed."
    assert result.goal_met is True
    assert result.goal_reason == "pytest ran after the change and passed"
    assert titles(host) == ["Goal set", "Goal not met yet (check 1 of 10)", "Goal met"]
    assert host.notices[0][2].startswith("every test in tests/ passes — checked by demo:coder")
    assert host.notices[1][2] == "the tests were not run after the change"

    first, second = seen.agent
    assert "Work toward this goal until it is met:\n\nevery test in tests/ passes" in first[-1]
    assert second[-1].startswith("The goal is not met yet: the tests were not run after the change")
    assert "The goal: every test in tests/ passes" in second[-1]
    assert len(seen.judge) == 2
    assert "<goal>\nevery test in tests/ passes\n</goal>" in seen.judge[0]
    assert "<latest_message>\nI changed the parser.\n</latest_message>" in seen.judge[0]
    assert "I ran pytest: 12 passed." in seen.judge[1]

    assert session.goal is None, "a goal that is met is done with"
    assert session.status()["goal"] is None
    shown = [entry for entry in session.store.shown() if entry.get("kind") == "user"]
    assert [entry["text"] for entry in shown] == ["/goal every test in tests/ passes"]
    assert session.meta.turns == 1, "the whole pursuit is one turn"
    await session.close()


async def test_a_goal_that_needs_the_person_waits_for_them(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [text("Which database should I use?")], [BLOCKED])
    session, host = await opened(project)

    result = await session.prompt(say("/goal the service stores its data"))

    assert result.goal_met is False
    assert titles(host) == ["Goal set", "The goal waits for you"]
    assert len(seen.agent) == 1, "the agent is not sent on"
    assert session.goal is not None and session.goal.text == "the service stores its data"
    assert session.status()["goal"] == (
        "the service stores its data (waiting for you (checked 1 time): "
        "the agent asked which database to use)"
    )
    await session.close()


async def test_the_checks_of_one_turn_are_limited(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [text("Still working on it.")], [NOT_YET])
    session, host = await opened(project, goal={"checks": 2})

    result = await session.prompt(say("/goal every test passes"))

    assert result.goal_met is False
    assert titles(host) == [
        "Goal set",
        "Goal not met yet (check 1 of 2)",
        "Goal not met after 2 checks",
    ]
    assert host.notices[-1][2] == (
        "the tests were not run after the change Send a message to go on, or /goal clear to "
        "drop it."
    )
    assert len(seen.agent) == 2 and len(seen.judge) == 2
    assert session.goal is not None, "it stays set for the next message"
    await session.close()


async def test_a_later_turn_is_checked_against_the_goal_too(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(
        monkeypatch,
        [text("Which database?"), text("Using SQLite."), text("Stored and verified.")],
        [BLOCKED, NOT_YET, MET],
    )
    session, host = await opened(project)
    await session.prompt(say("/goal the service stores its data"))

    result = await session.prompt(say("use SQLite"))

    assert result.goal_met is True and session.goal is None
    assert titles(host)[2:] == ["Goal not met yet (check 1 of 10)", "Goal met"]
    second = seen.agent[1][-1]
    assert second.startswith("use SQLite")
    assert "(A goal is set for this session: the service stores its data" in second
    await session.close()


async def test_a_check_that_cannot_be_read_ends_the_turn_and_keeps_the_goal(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [text("Done.")], ["It looks fine to me."])
    session, host = await opened(project)

    result = await session.prompt(say("/goal the build is green"))

    assert result.error is None and result.goal_met is None
    assert titles(host) == ["Goal set", "The goal could not be checked"]
    assert host.notices[-1][2] == (
        "The check did not answer with a verdict. It stays set: /goal shows it."
    )
    assert len(seen.agent) == 1
    assert session.goal is not None
    await session.close()


async def test_goal_alone_shows_it_and_clear_drops_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Which database?")], [BLOCKED])
    session, host = await opened(project)

    await session.prompt(say("/goal"))
    assert host.notices[-1][:2] == ("info", "No goal is set")

    await session.prompt(say("/goal the service stores its data"))
    await session.prompt(say("/goal"))
    assert host.notices[-1][1] == "Goal"
    assert host.notices[-1][2] == (
        "the service stores its data — waiting for you (checked 1 time): the agent asked "
        "which database to use. /goal clear drops it."
    )

    await session.prompt(say("/goal clear"))
    assert host.notices[-1][:2] == ("info", "Goal cleared")
    assert session.goal is None and session.meta.goal == ""
    await session.prompt(say("/goal clear"))
    assert host.notices[-1][:2] == ("info", "No goal is set")
    await session.close()


async def test_without_a_goal_a_turn_is_not_checked(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [text("Hello.")], [MET])
    session, _ = await opened(project)

    result = await session.prompt(say("hello"))

    assert result.goal_met is None and seen.judge == []
    assert "A goal is set" not in seen.agent[0][-1]
    await session.close()


async def test_a_command_is_not_a_goal(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen = scripted(monkeypatch, [text("Hello.")], [MET])
    session, host = await opened(project)

    await session.prompt(say("/goal /compact"))

    assert host.notices[-1][:2] == ("warning", "Not a goal")
    assert session.goal is None and seen.agent == []
    await session.close()


async def test_the_goal_is_kept_with_the_session(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Which database?")], [BLOCKED])
    session, _ = await opened(project)
    await session.prompt(say("/goal the service stores its data"))
    session_id = session.id
    await session.close()

    again = await Session.open(
        store=SessionStore(project.resolve(), session_id), host=RecordingHost()
    )

    assert again.goal is not None and again.goal.text == "the service stores its data"
    assert again.status()["goal"].startswith("the service stores its data (not checked yet")
    await again.close()


async def test_the_command_can_be_turned_off(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = scripted(monkeypatch, [text("Hello.")], [MET])
    session, host = await opened(project, goal={"enabled": False})

    assert "goal" not in {info.name for info in session.command_infos()}
    await session.prompt(say("/goal the build is green"))

    assert host.notices[-1][1] == "Unknown command /goal"
    assert session.goal is None and seen.agent == []
    await session.close()

    plain, _ = await opened(project)
    assert "goal" in {info.name for info in plain.command_infos()}
    await plain.close()


async def test_the_check_is_counted_as_the_model_that_made_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Done and verified.")], [MET])
    counted: list[str | None] = []
    count = Session.count_usage

    def counting(self: Session, usage: dict[str, int] | None, model: str | None = None) -> None:
        counted.append(model)
        count(self, usage, model)

    monkeypatch.setattr(Session, "count_usage", counting)
    session, _ = await opened(project, goal={"model": "demo:judge"})

    await session.prompt(say("/goal the build is green"))

    assert counted == ["demo:judge"]
    await session.close()


# -------------------------------------------------- without the interface --


async def headless_run(project: Path, prompt: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    code = await headless.run_headless(
        prompt, cwd=project, model="demo:coder", fmt="json", out=out, err=err
    )
    return code, json.loads(out.getvalue())


async def test_a_run_ends_well_when_its_goal_is_met(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Changed."), text("Ran pytest: passed.")], [NOT_YET, MET])

    code, result = await headless_run(project, "/goal every test passes")

    assert code == 0
    assert result["isError"] is False
    assert result["goal"] == {"met": True, "reason": "pytest ran after the change and passed"}
    assert result["result"] == "Ran pytest: passed."


async def test_a_run_whose_goal_is_not_met_has_failed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Which database?")], [BLOCKED])

    code, result = await headless_run(project, "/goal the service stores its data")

    assert code == 1
    assert result["isError"] is True
    assert result["error"] == "the goal was not met: the agent asked which database to use"
    assert result["goal"] == {"met": False, "reason": "the agent asked which database to use"}


async def test_a_run_whose_goal_could_not_be_checked_has_failed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Done.")], ["It looks fine to me."])

    code, result = await headless_run(project, "/goal the build is green")

    assert code == 1
    assert result["error"] == "the goal could not be checked"
    assert "goal" not in result, "there is no verdict to report"


async def test_a_run_without_a_goal_has_no_such_field(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripted(monkeypatch, [text("Hello.")], [MET])

    code, result = await headless_run(project, "hello")

    assert code == 0 and "goal" not in result
