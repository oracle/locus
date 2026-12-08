# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""Unit: the benchmark workload runs offline and checks answers honestly."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _load() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "workload.py"
    spec = importlib.util.spec_from_file_location("benchmark_workload", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


workload = _load()


@pytest.mark.parametrize("task", sorted(workload.PROMPTS))
def test_the_stand_in_gets_every_task_right(task: str) -> None:
    outcome = asyncio.run(workload.run_task(task, None))
    assert workload.is_correct(outcome["answer"], workload._expected()[task]), outcome["answer"]
    assert outcome["model_calls"] > 0
    assert outcome["cost_usd"] is None  # the stand-in has no price, and says so


def test_the_flaky_tool_is_retried_until_it_answers() -> None:
    outcome = asyncio.run(workload.run_task("flaky-tool", None))
    # load, three refusals, the answer, then the final turn
    assert outcome["model_calls"] == 6


def test_the_data_is_the_same_on_every_call() -> None:
    assert workload.customers() == workload.customers()
    assert len(workload.customers()) == workload.ROWS


@pytest.mark.parametrize(
    ("answer", "expected", "verdict"),
    [
        ("The total is 1,234.50 dollars.", [1234.5], True),
        ("About 1,240.", [1234.5], True),  # inside half a percent
        ("About 1,300.", [1234.5], False),
        ("Flight FL-331, total 1182.00", ["FL-331", 1182.0], True),
        ("Flight FL-204, total 1182.00", ["FL-331", 1182.0], False),
        ("Both: 10.5", [10.5, 20.0], False),  # every expected value, not one of them
        ("", [1.0], False),
    ],
)
def test_an_answer_is_right_only_when_every_value_is_in_it(
    answer: str, expected: list[float | str], verdict: bool
) -> None:
    assert workload.is_correct(answer, expected) is verdict


@pytest.mark.parametrize("name", ["count_notes_mentioning", "mean_usage", "churn_rate"])
def test_a_tool_called_before_the_load_says_so(name: str) -> None:
    # A model may call the load and a calculation in one turn; the calculation
    # must fail loudly rather than answer from an empty table.
    tools = {f.__name__: f for f in workload.Workspace().functions()}
    arguments = {"count_notes_mentioning": ["complaint"], "mean_usage": ["gb"], "churn_rate": []}
    with pytest.raises(RuntimeError, match="load_customers"):
        tools[name](*arguments[name])


def test_a_plural_finds_the_same_notes_as_the_singular() -> None:
    tools = {f.__name__: f for f in workload.Workspace().functions()}
    tools["load_customers"]()
    assert tools["count_notes_mentioning"]("complaints") == tools["count_notes_mentioning"](
        "complaint"
    )
