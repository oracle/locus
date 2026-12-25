# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus serve`` takes its bearer key without it being typed on the command line.

The key can come from ``LOCUS_SERVER_API_KEY`` or from a file named with
``--api-key-file``; an argument is visible to every other user of the machine.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import pytest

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

FILE_KEY = "key-from-the-file"  # noqa: S105 - a made-up value
ENV_KEY = "key-from-the-environment"  # noqa: S105 - a made-up value


@pytest.fixture
def app(tmp_path: Path) -> Path:
    path = tmp_path / "app.py"
    path.write_text(textwrap.dedent(_APP))
    return path


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """The key each served ``AgentServer`` was given; nothing is bound."""
    keys: list[str | None] = []

    def fake_run(self: Any, host: str, port: int) -> None:
        keys.append(self._api_key)

    monkeypatch.setattr("locus.server.app.AgentServer.run", fake_run)
    monkeypatch.delenv("LOCUS_SERVER_API_KEY", raising=False)
    return keys


def test_the_key_is_read_from_a_file(app: Path, tmp_path: Path, served: list[str | None]) -> None:
    key_file = tmp_path / "key.txt"
    key_file.write_text(f"{FILE_KEY}\n")

    assert main(["serve", f"{app}:agent", "--api-key-file", str(key_file)]) == 0

    assert served == [FILE_KEY], "the key in the file is the server's key, without its newline"


def test_the_key_is_read_from_the_environment(
    app: Path, served: list[str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_SERVER_API_KEY", ENV_KEY)

    assert main(["serve", f"{app}:agent"]) == 0

    assert served == [ENV_KEY]


def test_the_file_wins_over_the_environment(
    app: Path, tmp_path: Path, served: list[str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_SERVER_API_KEY", ENV_KEY)
    key_file = tmp_path / "key.txt"
    key_file.write_text(FILE_KEY)

    assert main(["serve", f"{app}:agent", "--api-key-file", str(key_file)]) == 0

    assert served == [FILE_KEY]


def test_a_key_is_named_one_way_only(
    app: Path, tmp_path: Path, served: list[str | None], capsys: pytest.CaptureFixture[str]
) -> None:
    key_file = tmp_path / "key.txt"
    key_file.write_text(FILE_KEY)

    with pytest.raises(SystemExit) as stopped:
        main(["serve", f"{app}:agent", "--api-key", "k", "--api-key-file", str(key_file)])

    assert stopped.value.code == 2
    assert "not allowed with" in capsys.readouterr().err
    assert served == []


@pytest.mark.parametrize("content", [None, "", "  \n"])
def test_a_missing_or_empty_key_file_is_an_error(
    content: str | None,
    app: Path,
    tmp_path: Path,
    served: list[str | None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    key_file = tmp_path / "key.txt"
    if content is not None:
        key_file.write_text(content)

    assert main(["serve", f"{app}:agent", "--api-key-file", str(key_file)]) == 2

    assert "--api-key-file" in capsys.readouterr().err
    assert served == [], "a server with no key was started in place of the one asked for"
