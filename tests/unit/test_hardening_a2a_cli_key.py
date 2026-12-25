# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus a2a card --serve`` takes its bearer key without it being typed on the command line.

The key can come from ``LOCUS_A2A_API_KEY`` or from a file named with
``--api-key-file``; an argument is visible to every other user of the machine.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from typing import Any

import pytest

from locus.a2a import A2AServer
from locus.cli import main


_APP = """
from locus.agent import Agent
from locus.testing import FunctionModel, text

agent = Agent(
    name="refunds",
    model=FunctionModel(lambda messages, tools: text("ok")),
    system_prompt="Handle refunds.",
    reflexion=False,
    grounding=False,
)
"""


@pytest.fixture
def app(tmp_path: Path) -> Path:
    path = tmp_path / "app.py"
    path.write_text(textwrap.dedent(_APP))
    return path


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """The key each served ``A2AServer`` was given; nothing is bound."""
    keys: list[str | None] = []

    def fake_run(self: A2AServer, host: str, port: int, **kwargs: Any) -> None:
        keys.append(self.api_key)

    monkeypatch.setattr(A2AServer, "run", fake_run)
    monkeypatch.delenv("LOCUS_A2A_API_KEY", raising=False)
    return keys


def _serve(app: Path, tmp_path: Path, *extra: str) -> int:
    return main(["a2a", "card", f"{app}:agent", "--serve", "-o", str(tmp_path / "c.json"), *extra])


def test_the_key_is_read_from_a_file(app: Path, tmp_path: Path, served: list[str | None]) -> None:
    key_file = tmp_path / "a2a.key"
    key_file.write_text("key-from-a-file\n")
    assert _serve(app, tmp_path, "--api-key-file", str(key_file)) == 0
    assert served == ["key-from-a-file"]
    card = json.loads((tmp_path / "c.json").read_text())
    assert card["securityRequirements"] == [{"bearerAuth": []}]


def test_the_key_is_read_from_the_environment(
    app: Path, tmp_path: Path, served: list[str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_A2A_API_KEY", "key-from-the-environment")
    assert _serve(app, tmp_path) == 0
    assert served == ["key-from-the-environment"]


def test_the_file_wins_over_the_environment(
    app: Path, tmp_path: Path, served: list[str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_A2A_API_KEY", "key-from-the-environment")
    key_file = tmp_path / "a2a.key"
    key_file.write_text("key-from-a-file")
    assert _serve(app, tmp_path, "--api-key-file", str(key_file)) == 0
    assert served == ["key-from-a-file"]


def test_a_key_is_named_one_way_only(
    app: Path, tmp_path: Path, served: list[str | None], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file = tmp_path / "a2a.key"
    key_file.write_text("key-from-a-file")
    with pytest.raises(SystemExit) as exit_:
        _serve(app, tmp_path, "--api-key", "typed", "--api-key-file", str(key_file))
    assert exit_.value.code == 2
    assert served == []


@pytest.mark.parametrize("content", [None, "", "  \n"])
def test_a_missing_or_empty_key_file_is_an_error(
    app: Path,
    tmp_path: Path,
    served: list[str | None],
    capsys: pytest.CaptureFixture[str],
    content: str | None,
) -> None:
    key_file = tmp_path / "a2a.key"
    if content is not None:
        key_file.write_text(content)
    assert _serve(app, tmp_path, "--api-key-file", str(key_file)) == 2
    assert "--api-key-file" in capsys.readouterr().err
    # The server is never started without the key that was asked for.
    assert served == []
