# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Other models answer when the session's own does not.

The models in every test are the demo model under two names: ``demo:coder``,
the session's own, which fails as a test says, and ``demo:backup``, which
answers. A provider's failure is an exception with the HTTP status the
provider would have answered with.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.models.fallback import FallbackChain
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import fallback, headless
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings

MILLION = 1_000_000
BACKUP = "demo:backup"
#: The backup costs ten times the session's model: a call priced as the wrong one shows.
PRICES = {"demo:coder": {"input": 100, "output": 100}, BACKUP: {"input": 1000, "output": 1000}}


class Refused(Exception):
    """What a provider's client raises: the HTTP status, and the provider's words."""

    def __init__(self, status: int, words: str) -> None:
        super().__init__(words)
        self.status_code = status


class Models:
    """The two demo models on a script: the calls each got, and how the session's own fails."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, failure: Exception | None) -> None:
        self.failure = failure
        self.calls: dict[str, int] = {"coder": 0, "backup": 0}
        monkeypatch.setattr(DemoModel, "_script", self._script())

    def _script(self) -> Callable[..., Any]:
        def script(model: Any, request: Any, prompt: str, results: list[str], offered: Any) -> Any:
            self.calls[model.model_id] += 1
            if model.model_id == "coder" and self.failure is not None:
                raise self.failure
            return text(f"Answered by {model.model_id}.")

        return script


def settings_file(home: Path, **more: Any) -> None:
    said = {"prices": PRICES, "fallback": {"models": [BACKUP]}, **more}
    (home / "settings.json").write_text(json.dumps(said), encoding="utf-8")


def notices(host: RecordingHost, title: str) -> list[str]:
    return [detail for _, said, detail in host.notices if said == title]


# ------------------------------------------------------------ the settings --


def test_the_models_are_read_in_order_without_the_sessions_own() -> None:
    settings = Settings()
    problems: list[str] = []
    assert fallback.read(settings, "demo:coder", problems) == fallback.Config()

    settings.fallback = {"models": [BACKUP, "demo:coder", "demo:third", BACKUP], "after": 45}
    config = fallback.read(settings, "demo:coder", problems)
    assert config.models == (BACKUP, "demo:third"), "in order, once each, never the one that failed"
    assert config.after == 45.0 and problems == []

    settings.fallback = {"models": [BACKUP], "enabled": False}
    assert fallback.read(settings, "demo:coder", problems).models == ()


def test_what_is_wrong_with_the_setting_is_said() -> None:
    settings = Settings()
    problems: list[str] = []

    settings.fallback = {"models": BACKUP}
    assert fallback.read(settings, "demo:coder", problems).models == ()
    settings.fallback = {"models": [BACKUP, "nothing-like-a-model"], "after": 2}
    config = fallback.read(settings, "demo:coder", problems)

    assert config.models == (BACKUP,) and config.after is None
    assert problems[0] == 'fallback: "models" is a list of models, each as provider:model'
    assert "nothing-like-a-model" in problems[1]
    assert problems[2] == 'fallback: "after" is a number of seconds from 5 to 600'


def test_false_turns_it_off_and_a_later_file_adds_to_it(home: Path, project: Path) -> None:
    settings_file(home, fallback={"models": [BACKUP], "after": 30})
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(json.dumps({"fallback": False}))

    assert load_settings(project, trusted=True).fallback["enabled"] is False
    assert fallback.read(load_settings(project, trusted=True), "demo:coder", []).models == ()


# ----------------------------------------------------------- in a session --


async def test_the_next_model_answers_when_the_sessions_own_is_overloaded(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    models = Models(monkeypatch, Refused(529, "overloaded"))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert isinstance(session.agent.model, FallbackChain)
    assert session.status()["fallback"] == BACKUP and session.problems == []

    result = await session.prompt(say("hello"))

    assert result.stop_reason == "end_turn" and result.error is None
    assert result.text == "Answered by backup."
    assert models.calls == {"coder": 1, "backup": 1}
    assert notices(host, "demo:coder did not answer") == [
        "Its provider is overloaded. demo:backup is asked instead."
    ]
    shown = [e for e in session.store.shown() if e["kind"] == "notice"]
    assert any(e["title"] == "demo:coder did not answer" for e in shown), "kept with the session"
    assert session.status()["fallback"] == "demo:backup · answered 1 call"
    assert session.status()["model"] == "demo:coder", "the session's model is still its own"
    await session.close()


async def test_a_call_is_priced_by_the_model_that_answered_it(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    models = Models(monkeypatch, Refused(429, "slow down"))
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(say("hello"))
    tokens = session.tokens.total
    assert session.spent == pytest.approx(tokens * 1000 / MILLION), "the backup's price"

    # The session's own model answers again: its calls are at its own price.
    models.failure = None
    before, counted = session.spent or 0.0, session.tokens.total
    await session.prompt(say("hello again"))
    more = session.tokens.total - counted
    assert session.spent == pytest.approx(before + more * 100 / MILLION)
    assert session.answered_by() == {BACKUP: 1}
    await session.close()


async def test_a_subagents_calls_fall_back_and_are_priced_the_same_way(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    monkeypatch.setattr(DemoModel, "_script", _explores_then_fails_on_coder())
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(say("explore the project"))

    assert session.answered_by()[BACKUP] >= 4, "the agent's calls and the subagent's"
    assert session.spent == pytest.approx(session.tokens.total * 1000 / MILLION)
    await session.close()


def _explores_then_fails_on_coder() -> Callable[..., Any]:
    """The demo model as it is, except that under the session's name it is overloaded."""
    real = DemoModel._script

    def script(model: Any, *given: Any) -> Any:
        if model.model_id == "coder":
            raise Refused(503, "unavailable")
        return real(model, *given)

    return script


async def test_a_request_the_provider_refuses_for_itself_is_not_sent_on(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    models = Models(monkeypatch, Refused(400, "context length exceeded"))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("hello"))

    assert models.calls["backup"] == 0, "every model would be asked the same thing"
    assert result.error is not None and "context length exceeded" in result.error
    assert notices(host, "demo:coder did not answer") == []
    await session.close()


async def test_a_model_the_provider_does_not_know_is_passed_over(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    # As one provider words it: nothing in it says "model not found".
    unknown = Refused(404, "404 model: coder (request_id: req_1, type: not_found_error)")
    models = Models(monkeypatch, unknown)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.text == "Answered by backup." and models.calls["backup"] == 1
    assert notices(host, "demo:coder did not answer") == [
        "Its provider does not know the model. demo:backup is asked instead."
    ]
    await session.close()


async def test_a_refusal_that_does_not_explain_itself_is_said_in_the_providers_words(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    # As OCI answers for a model the region does not serve.
    words = (
        "Error code: 400 - {'code': '400', 'message': 'Proxy model is not enabled in this region.'}"
    )
    models = Models(monkeypatch, Refused(400, words))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.text == "Answered by backup." and models.calls["backup"] == 1
    assert notices(host, "demo:coder did not answer") == [
        'Its provider refused the request ("Proxy model is not enabled in this region."). '
        "demo:backup is asked instead."
    ]
    await session.close()


def test_the_providers_words_are_shown_only_where_the_reason_says_little() -> None:
    said = "{'code': '429', 'message': 'Rate limit reached for the organisation org-12345.'}"
    # A reason that explains itself is not given more words, which may name an account.
    assert fallback.reason_in_words("rate_limit", said) == "its provider limits the rate"
    assert fallback.provider_said("format_error", "ValueError: no such thing") == ""
    assert fallback.reason_in_words("format_error", "ValueError: x") == (
        "its provider refused the request"
    )
    long = "{'message': '" + "x" * 500 + "'}"
    assert len(fallback.provider_said("unknown", long)) == 160


async def test_a_model_that_keeps_failing_is_left_out_for_a_while(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    models = Models(monkeypatch, Refused(503, "unavailable"))
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    for _ in range(5):
        assert (await session.prompt(say("hello"))).text == "Answered by backup."

    assert models.calls == {"coder": 3, "backup": 5}, "after three failures it is not asked"
    assert len(notices(host, "demo:coder did not answer")) == 3
    assert notices(host, "demo:coder is left out for now") == [
        "It failed several times in a row. It is tried again in half a minute."
    ]
    await session.close()


async def test_when_no_model_answers_the_turn_fails_and_says_so(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)

    def script(model: Any, *given: Any) -> Any:
        raise Refused(401, "invalid api key")

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.error is not None
    assert notices(host, "demo:coder did not answer") == [
        "Its provider rejected the sign-in. demo:backup is asked instead."
    ]
    assert notices(host, "demo:backup did not answer") == [
        "Its provider rejected the sign-in. No other model is left to ask."
    ]
    await session.close()


async def test_without_the_setting_the_model_is_as_it_was(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (home / "settings.json").write_text(json.dumps({"prices": PRICES}), encoding="utf-8")
    # A rejected key is not tried again, so the turn fails at once.
    models = Models(monkeypatch, Refused(401, "invalid api key"))
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert not isinstance(session.agent.model, FallbackChain)
    assert session.status()["fallback"] == ""
    result = await session.prompt(say("hello"))
    assert result.error is not None and models.calls["backup"] == 0
    await session.close()


async def test_changing_the_model_keeps_the_others_behind_the_new_one(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home, fallback={"models": [BACKUP, "demo:third"]})
    Models(monkeypatch, None)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert session.status()["fallback"] == "demo:backup, then demo:third"

    await session.set_model(BACKUP)

    assert session.status()["fallback"] == "demo:third", "a model is not its own fallback"
    await session.close()


async def test_a_run_without_the_interface_reports_who_answered(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings_file(home)
    models = Models(monkeypatch, Refused(529, "overloaded"))
    out, err = io.StringIO(), io.StringIO()

    code = await headless.run_headless(
        "hello", cwd=project, model="demo:coder", fmt="json", out=out, err=err
    )

    report = json.loads(out.getvalue())
    assert code == 0 and report["result"] == "Answered by backup."
    assert report["model"] == "demo:coder" and report["answeredBy"] == {BACKUP: 1}

    # In the text format the answer is printed, and what happened is said beside it.
    out, err = io.StringIO(), io.StringIO()
    await headless.run_headless("hello", cwd=project, model="demo:coder", out=out, err=err)
    assert out.getvalue().strip() == "Answered by backup."
    assert "demo:coder did not answer" in err.getvalue()

    # With the session's own model answering, the report has no such key.
    models.failure = None
    out = io.StringIO()
    await headless.run_headless("hi", cwd=project, model="demo:coder", fmt="json", out=out)
    assert "answeredBy" not in json.loads(out.getvalue())
