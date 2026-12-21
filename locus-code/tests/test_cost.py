# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What a session costs: a model's prices, and the figure a session keeps."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine import headless, models
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import Settings, load_settings
from locus_code.engine.store import SessionStore
from locus_code.engine.views import TurnResult

MILLION = 1_000_000


def test_a_claude_model_has_its_list_price_and_its_cache_price() -> None:
    opus = models.prices("anthropic:claude-opus-5-5")
    assert opus is not None
    assert (opus.input, opus.output, opus.cache_read, opus.cache_write) == (4.0, 20.0, 0.2, 5.0)
    sonnet = models.prices("anthropic:claude-sonnet-5-5")
    assert sonnet is not None and (sonnet.input, sonnet.output, sonnet.cache_read) == (2, 10, 0.1)
    fable = models.prices("anthropic:claude-fable-5-2")
    assert fable is not None and (fable.input, fable.output, fable.cache_read) == (8, 40, 0.2)
    # One the engine keeps no figures for: the SDK's records, and the usual cache shares.
    older = models.prices("anthropic:claude-opus-4-8")
    assert older is not None and (older.input, older.output) == (5.0, 25.0)
    assert older.cache_read == pytest.approx(0.5) and older.cache_write == pytest.approx(6.25)


def test_a_model_with_no_known_price_has_none() -> None:
    # A cloud bills a vendor's model at its own rates: the vendor's list price is not it.
    assert models.prices("oci:openai.gpt-4.1") is None
    assert models.prices("oci:openai.gpt-5.3-codex") is None
    assert models.prices("demo:coder") is None
    assert models.prices("openai:a-model-nobody-has-heard-of") is None
    # The same model straight from its vendor has one.
    direct = models.prices("openai:gpt-4.1")
    assert direct is not None and (direct.input, direct.output) == (2.0, 8.0)
    assert direct.cache_read == direct.input, "a cached prompt is not counted cheaper unseen"


def test_the_settings_say_what_a_model_costs() -> None:
    settings = Settings()
    settings.prices = {
        "oci:openai.gpt-5.3-codex": {"input": 1.25, "output": 10},
        "claude-opus-5-5": {"input": 3, "output": 15, "cacheRead": 0.3, "cacheWrite": 3.75},
        "oci:openai.gpt-4.1": {"input": "two", "output": 8},
        "oci:openai.gpt-5.5": {"input": -1, "output": 8},
        "demo:coder": {"input": 1, "output": 2},
    }
    codex = models.prices("oci:openai.gpt-5.3-codex", settings)
    assert codex is not None and (codex.input, codex.output) == (1.25, 10.0)
    assert codex.cache_read == pytest.approx(0.125) and codex.cache_write == pytest.approx(1.5625)
    # By the model's id alone, and over the list price.
    opus = models.prices("anthropic:claude-opus-5-5", settings)
    assert opus is not None
    assert (opus.input, opus.output, opus.cache_read, opus.cache_write) == (3, 15, 0.3, 3.75)
    # A price that is not two numbers is not a price.
    assert models.prices("oci:openai.gpt-4.1", settings) is None
    assert models.prices("oci:openai.gpt-5.5", settings) is None
    assert models.prices("demo:coder", settings) is not None


def test_a_price_that_is_not_an_object_is_reported(home: Path, project: Path) -> None:
    (home / "settings.json").write_text(
        json.dumps({"prices": {"oci:openai.gpt-4.1": 2, "demo:coder": {"input": 1, "output": 2}}}),
        encoding="utf-8",
    )
    settings = load_settings(project)
    assert list(settings.prices) == ["demo:coder"]
    assert any("prices.oci:openai.gpt-4.1 is not an object" in p for p in settings.problems)


def test_a_call_is_priced_from_what_the_provider_counted() -> None:
    opus = models.prices("anthropic:claude-opus-5-5")
    assert opus is not None
    # Claude: what was read from and written to the cache is counted next to the prompt.
    claude = {
        "prompt_tokens": 1_000,
        "completion_tokens": 500,
        "cache_read_input_tokens": 100_000,
        "cache_creation_input_tokens": 2_000,
    }
    assert models.cost_of(opus, claude) == pytest.approx(
        (1_000 * 4 + 100_000 * 0.2 + 2_000 * 5 + 500 * 20) / MILLION
    )
    assert models.cost_of(opus, {"prompt_tokens": 1_000, "completion_tokens": 0}) == 0.004
    assert models.cost_of(opus, {}) == 0.0

    # OpenAI-style: the cached part is inside the prompt.
    settings = Settings()
    settings.prices = {"gpt-test": {"input": 2, "output": 8, "cacheRead": 0.5}}
    gpt = models.prices("openai:gpt-test", settings)
    assert gpt is not None
    usage = {"prompt_tokens": 10_000, "completion_tokens": 1_000, "cached_tokens": 8_000}
    assert models.cost_of(gpt, usage) == pytest.approx(
        (2_000 * 2 + 8_000 * 0.5 + 1_000 * 8) / MILLION
    )
    # More cached than sent is a provider's mistake, not a negative bill.
    odd = {"prompt_tokens": 100, "completion_tokens": 0, "cached_tokens": 900}
    assert models.cost_of(gpt, odd) == pytest.approx(100 * 0.5 / MILLION)


def test_a_long_prompt_is_priced_at_the_long_prompt_rate() -> None:
    haiku = models.prices("anthropic:claude-haiku-5-5")
    assert haiku is not None and haiku.long_prompt == 100_000
    short = {"prompt_tokens": 50_000, "completion_tokens": 1_000}
    assert models.cost_of(haiku, short) == pytest.approx((50_000 * 0.10 + 1_000 * 0.50) / MILLION)
    long = {"prompt_tokens": 20_000, "completion_tokens": 1_000, "cache_read_input_tokens": 90_000}
    assert models.cost_of(haiku, long) == pytest.approx(
        (20_000 * 0.50 + 90_000 * 0.05 + 1_000 * 2.50) / MILLION
    ), "the whole call, its cached part included, is at five times the price"


async def test_a_session_on_a_model_without_a_price_has_no_cost(
    session: Session, host: RecordingHost
) -> None:
    await session.prompt(say("hello"))
    assert session.tokens.total > 0
    assert session.spent is None and session.status()["costUsd"] is None
    assert host.usages[-1].cost_usd is None


async def test_a_session_adds_up_what_its_calls_cost(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Hello."))
    (home / "settings.json").write_text(
        json.dumps({"prices": {"demo:coder": {"input": 3, "output": 15}}}), encoding="utf-8"
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.spent == 0.0, "nothing called yet is a cost of nothing, not an unknown one"

    await session.prompt(say("hello"))

    tokens = session.tokens
    expected = (tokens.input * 3 + tokens.output * 15) / MILLION
    assert tokens.total > 0 and session.spent == pytest.approx(expected)
    assert host.usages[-1].cost_usd == pytest.approx(expected)
    assert session.status()["costUsd"] == pytest.approx(expected)
    assert session.meta.cost_usd == pytest.approx(expected), "kept with the session"

    # Tokens spent outside a turn, by another model: priced as that model's.
    before = session.spent
    session.count_usage({"prompt_tokens": 1_000, "completion_tokens": 100}, "oci:openai.gpt-4.1")
    assert session.spent == before, "no price for it: nothing is added, and nothing is guessed"
    session.count_usage(
        {"prompt_tokens": 1_000, "completion_tokens": 100}, "anthropic:claude-opus-5-5"
    )
    assert session.spent == pytest.approx(before + (1_000 * 4 + 100 * 20) / MILLION)
    summary = headless.result_object(session, TurnResult(stop_reason="end_turn"))
    assert summary["costUsd"] == pytest.approx(session.spent)
    await session.close()


async def test_a_figure_the_provider_reports_is_taken_over_the_list_price(
    project: Path, home: Path
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"prices": {"demo:coder": {"input": 3, "output": 15}}}), encoding="utf-8"
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    session._spend({"prompt_tokens": MILLION, "completion_tokens": 0}, reported=0.25)
    assert session.spent == 0.25
    session._spend(None, reported=0.5)
    assert session.spent == 0.75
    await session.close()


async def test_a_session_saved_before_cost_was_kept_gets_an_estimate(
    project: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DemoModel, "_script", lambda *a, **k: text("Hello."))
    first = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await first.prompt(say("hello"))
    tokens = first.tokens.as_dict()
    assert first.meta.cost_usd is None
    await first.close()

    (home / "settings.json").write_text(
        json.dumps({"prices": {"demo:coder": {"input": 3, "output": 15}}}), encoding="utf-8"
    )
    again = await Session.open(store=SessionStore(project, first.id), host=RecordingHost())
    assert again.spent == pytest.approx((tokens["input"] * 3 + tokens["output"] * 15) / MILLION)
    await again.close()


def test_an_estimate_counts_the_cached_part_at_the_cache_price() -> None:
    opus = models.prices("anthropic:claude-opus-5-5")
    assert opus is not None
    totals: dict[str, Any] = {"input": 1_000_000, "output": 20_000, "cached": 900_000}
    assert models.estimate(opus, totals) == pytest.approx(
        (100_000 * 4 + 900_000 * 0.2 + 20_000 * 20) / MILLION
    )
