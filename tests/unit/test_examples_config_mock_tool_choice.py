# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which tool the notebooks' mock model calls.

``MockModel`` in ``examples/config.py`` makes one tool call per run so the
tool-centric notebooks have something to show offline. It prefers a tool
whose name shares a word with the prompt. Tool names are snake case, so the
match has to see ``weather`` inside ``get_weather``; it used to compare the
whole name, which a prompt in plain language never contains, and every run
called the first bound tool.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest


_CONFIG_PATH = Path(__file__).resolve().parents[2] / "examples" / "config.py"


def _load_examples_config() -> Any:
    """Load ``examples/config.py`` without putting ``examples/`` on ``sys.path``."""
    spec = importlib.util.spec_from_file_location("_examples_config_mock_choice", _CONFIG_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


examples_config = _load_examples_config()


def _tool(name: str, **required: str) -> dict[str, Any]:
    """A tool payload in the nested shape the OpenAI-style providers send."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "parameters": {
                "type": "object",
                "properties": {arg: {"type": kind} for arg, kind in required.items()},
                "required": list(required),
            },
        },
    }


def _choice(prompt: str, *tools: dict[str, Any]) -> Any:
    return examples_config.MockModel()._synth_tool_call(prompt, list(tools))


def test_a_word_of_the_prompt_meets_a_word_inside_a_snake_case_name() -> None:
    call = _choice(
        "What's the weather in Tokyo?",
        _tool("lookup_order", order_id="string"),
        _tool("get_weather", city="string"),
    )

    assert call.name == "get_weather"
    assert call.arguments == {"city": "Tokyo"}


def test_the_first_tool_that_shares_a_word_wins() -> None:
    call = _choice(
        "Chunk the rows of this table.",
        _tool("chunk_paragraph", text="string"),
        _tool("chunk_table_rows"),
    )

    assert call.name == "chunk_paragraph"


def test_no_shared_word_falls_back_to_the_first_bound_tool() -> None:
    call = _choice(
        "Give me a go/no-go on Search.",
        _tool("readiness_report", service="string"),
        _tool("utc_now"),
    )

    assert call.name == "readiness_report"


def test_a_tool_named_outright_in_the_prompt_is_chosen() -> None:
    call = _choice(
        "Run restart_service for the Checkout service.",
        _tool("query_metrics", query="string"),
        _tool("restart_service", service="string"),
    )

    assert call.name == "restart_service"
    assert call.arguments == {"service": "Checkout"}


def test_words_of_one_or_two_letters_do_not_count() -> None:
    call = _choice(
        "Is it up?",
        _tool("lookup_order", order_id="string"),
        _tool("is_up", host="string"),
    )

    assert call.name == "lookup_order"


def test_a_flat_tool_payload_is_matched_the_same_way() -> None:
    flat = {"name": "get_weather", "input_schema": {"type": "object", "properties": {}}}

    call = _choice("Weather report, please.", _tool("lookup_order"), flat)

    assert call.name == "get_weather"


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("get_weather", {"get", "weather"}),
        ("What's the weather in Tokyo?", {"what", "the", "weather", "tokyo"}),
        ("a_b_cd", set()),
    ],
)
def test_words_split_on_underscores_and_punctuation(text: str, words: set[str]) -> None:
    assert examples_config.MockModel._words(text) == words
