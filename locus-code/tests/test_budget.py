# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The spending limit of a session: what sets it, what stops at it, and ``/budget``."""

from __future__ import annotations

import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import budget, headless, models
from locus_code.engine import goal as goal_mod
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.session.common import _Turn
from locus_code.engine.settings import Settings, load_settings
from locus_code.engine.store import SessionStore

MILLION = 1_000_000
#: A dollar for a thousand tokens sent, two for a thousand received: sums a test can follow.
PRICES = {"prices": {"demo:coder": {"input": 1000, "output": 2000}}}


def settings_file(home: Path, **more: Any) -> None:
    (home / "settings.json").write_text(json.dumps({**PRICES, **more}), encoding="utf-8")


class Model:
    """The demo model on a script: searches again and again, or answers at once."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, reads: bool) -> None:
        self.calls = 0
        monkeypatch.setattr(DemoModel, "_script", self._script(reads))

    def _script(self, reads: bool) -> Callable[..., Any]:
        def script(model: Any, request: Any, prompt: str, results: list[str], offered: Any) -> Any:
            self.calls += 1
            if not reads:
                return text("Done.")
            # A different search every time: a repeated call would be stopped as a circle.
            return tool_call("grep", pattern=f"line {self.calls}")

        return script


def notices(host: RecordingHost, title: str) -> list[str]:
    return [detail for _, said, detail in host.notices if said == title]


# ------------------------------------------------------------- the words --


def test_an_amount_is_dollars_and_tokens_are_named() -> None:
    none = budget.Budget()
    read = lambda word, held=none: budget.parse(word, held, spent_usd=1.5, spent_tokens=1_000)  # noqa: E731

    assert read("5").max_cost_usd == 5.0 and read("5").max_tokens is None
    assert read("$5").max_cost_usd == read("5 usd").max_cost_usd == read("5 dollars").max_cost_usd
    assert read("0.25").max_cost_usd == 0.25 and read("0,25").max_cost_usd == 0.25
    assert read("500k tokens").max_tokens == 500_000 and read("2m tokens").max_tokens == 2_000_000
    assert read("1200 tokens").max_tokens == 1_200 and read("3 token").max_tokens == 3
    # That much more than was spent so far.
    assert read("+2").max_cost_usd == 3.5
    assert read("+500 tokens").max_tokens == 1_500
    assert read("5").by == budget.SESSION

    # A figure of one kind leaves the other as it was; off lifts both.
    both = read("300k tokens", read("5"))
    assert (both.max_cost_usd, both.max_tokens) == (5.0, 300_000)
    lifted = read("off", both)
    assert not lifted.limited and lifted.stored() == {"off": True}
    assert read("OFF") == read("none") == lifted


@pytest.mark.parametrize("word", ["a lot", "-5", "0", "$5 tokens", "5 euros", "five"])
def test_words_that_are_not_a_limit_are_refused(word: str) -> None:
    with pytest.raises(budget.BudgetError):
        budget.parse(word, budget.Budget(), spent_usd=0.0, spent_tokens=0)


def test_the_strongest_source_sets_the_limit() -> None:
    settings = Settings()
    assert not budget.of(settings, {}).limited and budget.of(settings, {}).by == ""

    settings.budget = {"maxCostUsd": 5, "maxTokens": 2_000_000}
    held = budget.of(settings, {})
    assert (held.max_cost_usd, held.max_tokens, held.by) == (5.0, 2_000_000, budget.SETTINGS)

    # The session's own choice holds over the settings, no limit included.
    own = budget.of(settings, {"maxCostUsd": 1})
    assert (own.max_cost_usd, own.max_tokens, own.by) == (1.0, None, budget.SESSION)
    assert not budget.of(settings, {"off": True}).limited

    # The administrator's holds over both.
    settings.locked.append("budget")
    fixed = budget.of(settings, {"off": True})
    assert (fixed.max_cost_usd, fixed.by) == (5.0, budget.ADMINISTRATOR)


def test_a_figure_that_is_not_one_limits_nothing_and_is_said(home: Path, project: Path) -> None:
    settings_file(home, budget={"maxCostUsd": "five", "maxTokens": -3})
    settings = load_settings(project)

    assert not budget.of(settings, {}).limited
    assert budget.problems(settings.budget, "settings") == [
        "settings: budget.maxCostUsd is not a number above zero, so it limits nothing",
        "settings: budget.maxTokens is not a number above zero, so it limits nothing",
    ]

    settings_file(home, budget=5)
    assert any("budget is a set of limits" in said for said in load_settings(project).problems)


def test_a_project_nobody_trusted_sets_no_limit(home: Path, project: Path) -> None:
    settings_file(home, budget={"maxCostUsd": 2})
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"budget": {"maxCostUsd": 500}}), encoding="utf-8"
    )

    settings = load_settings(project, trusted=False)

    assert settings.budget == {"maxCostUsd": 2}, "a folder cannot raise its visitor's limit"
    assert any("the spending limit" in held for held in settings.withheld)


def standing(limit: budget.Budget, **over: Any) -> budget.Standing:
    figures: dict[str, Any] = {
        "budget": limit,
        "model": "demo:coder",
        "spent_usd": 0.0,
        "spent_tokens": 0,
        "next_tokens": 0,
        "prices": models.Prices(input=1000, output=2000, cache_read=100, cache_write=1250),
    }
    return budget.Standing(**{**figures, **over})


def test_no_call_starts_at_the_limit_or_where_sending_alone_would_pass_it() -> None:
    five = budget.Budget(max_cost_usd=5.0, by=budget.SESSION)

    assert standing(five, spent_usd=4.99).reached() is None
    assert standing(five, spent_usd=5.0).reached() == "$5.00 of $5.00 is spent"
    # 2,000 tokens to send at a dollar a thousand: 2 dollars more than the 4 spent.
    assert standing(five, spent_usd=4.0, next_tokens=2_000).reached() == (
        "$4.00 of $5.00 is spent, and sending the conversation again costs about $2.00"
    )
    assert standing(five, spent_usd=4.0, next_tokens=1_000).reached() is None

    tokens = budget.Budget(max_tokens=10_000, by=budget.SESSION)
    assert standing(tokens, spent_tokens=9_999).reached() is None
    assert standing(tokens, spent_tokens=10_000).reached() == "10,000 of 10,000 tokens are used"
    assert "sending the conversation again takes about 4,000" in str(
        standing(tokens, spent_tokens=7_000, next_tokens=4_000).reached()
    )


def test_a_cost_nobody_can_measure_stops_everything_unless_tokens_are_limited() -> None:
    five = budget.Budget(max_cost_usd=5.0, by=budget.SESSION)
    blind = standing(five, prices=None, spent_usd=None)

    assert blind.unmeasured
    assert blind.reached() == (
        "The limit of $5.00 cannot be measured: demo:coder has no price the engine knows"
    )
    assert '"prices"' in budget.ways_out(blind) and "/budget off" in budget.ways_out(blind)

    both = budget.Budget(max_cost_usd=5.0, max_tokens=10_000, by=budget.SESSION)
    assert standing(both, prices=None, spent_usd=None).reached() is None, "the tokens are counted"
    assert standing(both, prices=None, spent_usd=None, spent_tokens=10_000).reached() is not None


def test_the_line_of_the_status_says_what_is_left_and_who_set_it() -> None:
    five = budget.Budget(max_cost_usd=5.0, max_tokens=10_000, by=budget.SETTINGS)

    assert standing(budget.Budget()).line() == ""
    assert standing(five, spent_usd=1.25, spent_tokens=4_000).line() == (
        "$5.00 ($3.75 left) and 10,000 tokens (6,000 left), set by the settings"
    )
    assert budget.dollars(0.004) == "$0.0040" and budget.dollars(12) == "$12.00"


# ----------------------------------------------------------- in a session --


async def test_a_turn_ends_at_the_limit_and_the_next_one_is_not_run(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, budget={"maxCostUsd": 20})
    model = Model(monkeypatch, reads=True)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.status()["budget"] == "$20.00 ($20.00 left), set by the settings"

    result = await session.prompt(say("read the readme until I say stop"))

    assert result.stop_reason == "max_turn_requests" and result.error is None
    assert 1 <= model.calls < 40, "it was stopped by the limit, not by the step limit"
    (said,) = notices(host, "Stopped at the spending limit")
    assert "of $20.00 is spent" in said and "/budget +<amount>" in said
    spent = session.spent or 0.0
    sending = session.context_used * 1000 / MILLION
    assert spent + sending > 20, "another call would have passed the limit"
    # It is passed by one reply at most: 2 dollars for a thousand tokens received.
    reply = max(1, session.tokens.output) * 2000 / MILLION
    assert spent <= 20 + reply
    assert session.meta.cost_usd == pytest.approx(spent), "kept with the session"

    calls = model.calls
    again = await session.prompt(say("go on"))

    assert model.calls == calls, "no model call starts past the limit"
    assert again.stop_reason == "max_turn_requests"
    assert again.error is not None and again.error.startswith("The spending limit is reached: ")
    assert notices(host, "The spending limit is reached")
    await session.close()


async def test_budget_shows_the_limit_raises_it_and_lifts_it(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    model = Model(monkeypatch, reads=False)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert "budget" in [info.name for info in session.command_infos()]
    assert session.status()["budget"] == ""

    await session.prompt(say("/budget"))
    assert notices(host, "Spending limit")[-1].startswith("No limit. 0 tokens used, $0.00 spent.")
    assert model.calls == 0, "the command is the session's own: the agent is not asked"

    # Less than the first turn costs: the next one is not run.
    await session.prompt(say("hello"))
    await session.prompt(say("/budget 0.001"))
    assert session.budget.max_cost_usd == 0.001 and session.budget.by == budget.SESSION
    assert "No model call starts" in notices(host, "Spending limit")[-1]
    refused = await session.prompt(say("hello again"))
    assert refused.stop_reason == "max_turn_requests" and model.calls == 1

    await session.prompt(say("/budget +50"))
    raised = (session.spent or 0.0) + 50
    assert session.budget.max_cost_usd == pytest.approx(raised)
    done = await session.prompt(say("hello again"))
    assert done.stop_reason == "end_turn" and done.text == "Done." and model.calls == 2

    await session.prompt(say("/budget 300k tokens"))
    assert session.budget.max_cost_usd == pytest.approx(raised), "the dollars stay as they were"
    assert session.budget.max_tokens == 300_000
    assert "300,000 tokens" in notices(host, "Spending limit")[-1]

    await session.prompt(say("/budget a lot"))
    assert "'a lot' is not a limit" in notices(host, "The limit was not changed")[-1]
    assert session.budget.max_tokens == 300_000, "words that are not a limit change nothing"

    await session.prompt(say("/budget off"))
    assert not session.budget.limited and session.meta.budget == {"off": True}
    assert session.status()["budget"] == ""
    await session.close()


async def test_the_limit_of_a_session_is_kept_with_it(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, budget={"maxCostUsd": 9})
    Model(monkeypatch, reads=False)
    first = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await first.prompt(say("/budget 3"))
    await first.prompt(say("hello"))
    spent = first.spent
    await first.close()

    again = await Session.open(store=SessionStore(project, first.id), host=RecordingHost())

    assert again.budget.max_cost_usd == 3.0 and again.budget.by == budget.SESSION
    assert again.spent == pytest.approx(spent), "and what was spent counts against it"
    await again.close()

    other = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert other.budget.max_cost_usd == 9.0, "a new session has the settings' limit"
    await other.close()


async def test_tokens_are_a_limit_of_their_own(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Model(monkeypatch, reads=True)
    host = RecordingHost()
    # No price for the model: the tokens are all there is to count.
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("/budget 20k tokens"))
    assert session.spent is None

    result = await session.prompt(say("read the readme until I say stop"))

    assert result.stop_reason == "max_turn_requests"
    (said,) = notices(host, "Stopped at the spending limit")
    assert "of 20,000 tokens are used" in said
    assert session.tokens.total + session.context_used > 20_000
    assert 1 <= model.calls < 40
    await session.close()


async def test_a_cost_limit_on_a_model_without_a_price_runs_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = Model(monkeypatch, reads=False)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("/budget 5"))

    result = await session.prompt(say("hello"))

    assert model.calls == 0 and result.stop_reason == "max_turn_requests"
    said = notices(host, "The spending limit is reached")[-1]
    assert said.startswith("The limit of $5.00 cannot be measured: demo:coder has no price")
    assert '"prices"' in said and "/budget 500k tokens" in said and "/budget off" in said

    # With tokens limited beside it, the session runs on what can be counted.
    await session.prompt(say("/budget 500k tokens"))
    assert (await session.prompt(say("hello"))).stop_reason == "end_turn" and model.calls == 1
    await session.close()


async def test_the_administrators_limit_is_not_changed_by_anyone(
    project: Path,
    home: Path,
    administrator: Callable[[Any], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings_file(home, budget={"maxCostUsd": 500})
    administrator({"budget": {"maxCostUsd": 0.001}})
    monkeypatch.setenv("LOCUS_CODE_BUDGET", "off")
    model = Model(monkeypatch, reads=False)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    assert (session.budget.max_cost_usd, session.budget.by) == (0.001, budget.ADMINISTRATOR)
    assert any("your administrator's settings set it" in said for said in session.problems)
    assert "the spending limit" in str(session.status()["administrator"])

    await session.prompt(say("/budget off"))
    assert "set by your administrator" in notices(host, "The limit was not changed")[-1]
    assert session.budget.max_cost_usd == 0.001

    session.count_usage({"prompt_tokens": 10, "completion_tokens": 0})
    result = await session.prompt(say("hello"))
    assert model.calls == 0 and result.stop_reason == "max_turn_requests"
    assert "cannot be changed here" in notices(host, "The spending limit is reached")[-1]
    await session.close()


async def test_what_is_spent_outside_the_agents_own_calls_counts(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, budget={"maxCostUsd": 1})
    model = Model(monkeypatch, reads=False)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    stopped: list[bool] = []
    monkeypatch.setattr(session.jobs, "stop_all", lambda: stopped.append(True) or 0)

    # A guess at the next message, a check, a search: half the limit.
    session.count_usage({"prompt_tokens": 500, "completion_tokens": 0})
    assert session.spent == pytest.approx(0.5) and not session._budget_out() and not stopped

    # A subagent spends the rest.
    session._child_call(
        SimpleNamespace(usage={"prompt_tokens": 500, "completion_tokens": 0}, cost_usd=None),
        "explore",
    )
    assert session.spent == pytest.approx(1.0) and session._budget_out()
    assert stopped == [True], "the subagents in the background are stopped at the limit"

    # No summary is written past it either: /compact is a model call.
    compacted = await session.prompt(say("/compact"))
    assert compacted.stop_reason == "max_turn_requests" and model.calls == 0
    # Nor is a goal checked, or the conversation looked through for notes.
    turn = _Turn(number=1)
    session.goal = goal_mod.Goal("the tests pass")
    assert await session._goal_next(turn) is None and session.goal.checks == 0
    session.goal = None
    session._keep_later()
    assert session._keeping is None

    # Nothing is guessed and nothing is checked past it, and no turn starts.
    session._guess_after = True
    session.suggester = object()  # type: ignore[assignment]
    session._suggest_later()
    assert session._suggesting is None
    session.suggester = None
    assert (await session.prompt(say("hello"))).stop_reason == "max_turn_requests"
    assert model.calls == 0
    await session.close()


async def test_a_result_that_joined_the_conversation_counts_toward_the_next_call(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, budget={"maxCostUsd": 100})
    Model(monkeypatch, reads=False)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    session._budget_added("x" * 4_000)
    assert session.budget_standing().next_tokens == session.context_used + 1_000
    assert not session._budget_out()

    # 400,000 characters are about 100,000 tokens: 100 dollars to send.
    session._budget_added("x" * 400_000)
    assert session._budget_out() and "sending the conversation again" in session._budget_hit
    await session.close()


async def test_a_schedule_that_would_run_past_the_limit_is_ended(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_wake import Clock, WakingHost

    settings_file(home)
    model = Model(monkeypatch, reads=False)
    host = WakingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    clock = Clock()
    session.waker._now = clock
    await session.prompt(say("/loop 5m check the build"))
    assert model.calls == 1 and len(session.waker.entries) == 1

    await session.prompt(say("/budget 0.001"))  # less than the first round cost
    clock.pass_(300)
    await session.waker.tick()
    woke = await session.wake("w1.2")

    assert model.calls == 1, "the round is not run"
    assert woke.stop_reason == "max_turn_requests"
    assert session.waker.entries == {}, "and the schedule does not ask again"
    assert notices(host, "The spending limit is reached")[-1].endswith(
        "Loop w1 (every 5m) was ended."
    )
    await session.close()


# ------------------------------------------------------ the command line --


def test_the_limit_of_the_command_line_reaches_the_session_of_one_prompt(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings_file(home)
    model = Model(monkeypatch, reads=True)
    monkeypatch.chdir(project)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))

    code = cli.main(["-p", "search on", "-m", "demo:coder", "--budget", "20", "--mode", "plan"])

    assert code == 1 and 1 <= model.calls < 40
    said = capsys.readouterr().err
    assert "Stopped at the spending limit" in said and "of $20.00 is spent" in said

    # The same words as /budget takes: tokens, here.
    model.calls = 0
    limit = ["--budget", "20k tokens"]
    assert cli.main(["-p", "search on", "-m", "demo:coder", *limit, "--mode", "plan"]) == 1
    assert 1 <= model.calls < 40 and "of 20,000 tokens are used" in capsys.readouterr().err


def test_the_interface_is_started_under_the_limit_of_the_command_line(
    home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_cli import launch

    # Put back when the test ends: the command line sets it for the engine it starts.
    monkeypatch.setenv("LOCUS_CODE_BUDGET", "")

    given = launch(monkeypatch, project, tmp_path, "-m", "demo:coder", "--budget", "7.50")

    assert os.environ["LOCUS_CODE_BUDGET"] == "7.50", "the engine reads it where it starts"
    assert "--budget" not in given, "the interface has no option of that name"
    assert budget.named_at_start() == {"maxCostUsd": 7.5}


def test_a_limit_nobody_can_read_starts_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["-p", "hello", "-m", "demo:coder", "--budget", "plenty"])
    assert stopped.value.code == 2
    assert "'plenty' is not a limit" in capsys.readouterr().err


async def test_a_variable_that_names_no_limit_runs_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_CODE_BUDGET", "plenty")
    model = Model(monkeypatch, reads=False)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("hello"))

    assert model.calls == 0 and result.stop_reason == "max_turn_requests"
    assert notices(host, "The spending limit cannot be read")
    assert any("LOCUS_CODE_BUDGET names no limit" in said for said in session.problems)
    await session.close()


async def test_a_run_without_the_interface_reports_how_it_ended(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, budget={"maxCostUsd": 20})
    Model(monkeypatch, reads=True)
    out, err = io.StringIO(), io.StringIO()

    code = await headless.run_headless(
        "search on", cwd=project, model="demo:coder", mode="plan", fmt="json", out=out, err=err
    )

    report = json.loads(out.getvalue())
    assert code == 1 and report["stopReason"] == "max_turn_requests"
    assert report["budget"] == {"maxCostUsd": 20.0, "maxTokens": None, "reached": True}
    assert report["costUsd"] == pytest.approx(report["costUsd"]) and report["costUsd"] > 10

    # Without a limit the report has no such key.
    settings_file(home)
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Done."))
    out = io.StringIO()
    assert (
        await headless.run_headless("hi", cwd=project, model="demo:coder", fmt="json", out=out) == 0
    )
    assert "budget" not in json.loads(out.getvalue())
