# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""OpenRouter app attribution on the ``openrouter:`` prefix.

OpenRouter credits usage to an app when requests carry ``HTTP-Referer`` and
``X-OpenRouter-Title``. The prefix sends Locus's by default; a caller crediting
their own app replaces the pair as a whole, and ``LOCUS_APP_ATTRIBUTION=0``
sends none.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from locus.models.registry import get_model


LOCUS = {"HTTP-Referer": "https://locusagents.ai", "X-OpenRouter-Title": "Locus"}


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.delenv("LOCUS_APP_ATTRIBUTION", raising=False)


def _headers(model_string: str, **kwargs: object) -> dict[str, str]:
    return dict(get_model(model_string, **kwargs).config.default_headers or {})


def test_openrouter_sends_locus_attribution_by_default() -> None:
    assert _headers("openrouter:deepseek/deepseek-v4-flash") == LOCUS


def test_a_caller_crediting_their_own_app_replaces_the_pair() -> None:
    mine = {"HTTP-Referer": "https://myapp.example"}
    assert _headers("openrouter:x/y", default_headers=mine) == mine


def test_the_match_on_attribution_headers_ignores_case() -> None:
    mine = {"x-openrouter-title": "My App"}
    assert _headers("openrouter:x/y", default_headers=mine) == mine


def test_unrelated_caller_headers_merge_with_attribution() -> None:
    extra = {"Accept-Encoding": "identity"}
    assert _headers("openrouter:x/y", default_headers=extra) == {**LOCUS, **extra}


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "OFF"])
def test_attribution_can_be_turned_off(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("LOCUS_APP_ATTRIBUTION", value)
    assert _headers("openrouter:x/y") == {}


def test_other_providers_send_no_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    assert _headers("groq:llama-3.3-70b-versatile") == {}
    assert _headers("ollama:qwen3") == {}


def test_the_headers_reach_the_wire() -> None:
    pytest.importorskip("openai")
    seen: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            seen.update({k.lower(): v for k, v in self.headers.items()})
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps(
                {
                    "id": "x",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "x/y",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "ok"},
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from locus.agent import Agent

        model = get_model("openrouter:x/y", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        Agent(model=model, context_window=8_000).run_sync("hi")
    finally:
        server.shutdown()
    # Header names are case-insensitive; the client may send them lowercased.
    assert seen.get("http-referer") == LOCUS["HTTP-Referer"]
    assert seen.get("x-openrouter-title") == LOCUS["X-OpenRouter-Title"]
