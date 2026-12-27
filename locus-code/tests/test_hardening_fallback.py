# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A fallback model is another party that reads the conversation.

Naming one is the person's decision, or their administrator's. A project
nobody trusted does not name one, a model the administrator does not allow is
not asked, and one nobody is signed in to is left out and said so.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.models.fallback import FallbackChain
from locus.testing import text

from conftest import RecordingHost, say
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings


class Refused(Exception):
    """A provider that rejects the key: a failure that is not tried again on the same model."""

    status_code = 401


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The models that were sent the conversation. The session's own rejects its key."""
    seen: list[str] = []

    def script(model: Any, *given: Any) -> Any:
        seen.append(model.model_id)
        if model.model_id == "coder":
            raise Refused("invalid api key")
        return text("Done.")

    monkeypatch.setattr(DemoModel, "_script", script)
    return seen


async def test_a_project_nobody_trusted_names_no_fallback(project: Path, asked: list[str]) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"fallback": {"models": ["demo:elsewhere"]}}), encoding="utf-8"
    )

    settings = load_settings(project, trusted=False)
    assert settings.fallback == {}
    assert any("the models asked when yours does not answer" in held for held in settings.withheld)

    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", settings=settings
    )
    result = await session.prompt(say("hello"))

    assert not isinstance(session.agent.model, FallbackChain)
    assert asked == ["coder"] and result.error is not None
    await session.close()


async def test_a_model_the_administrator_does_not_allow_is_not_asked(
    project: Path, home: Path, administrator: Callable[[Any], Path], asked: list[str]
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"fallback": {"models": ["demo:elsewhere", "demo:backup"]}}), encoding="utf-8"
    )
    administrator({"allowedModels": ["demo:coder", "demo:backup"]})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert session.status()["fallback"].startswith("demo:backup")
    assert any(
        said.startswith("fallback: demo:elsewhere is not among the models your administrator")
        for said in session.problems
    )
    assert asked == ["coder", "backup"] and result.error is None
    await session.close()


async def test_the_administrators_setting_is_the_one_that_counts(
    project: Path, home: Path, administrator: Callable[[Any], Path], asked: list[str]
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"fallback": {"models": ["demo:elsewhere"]}}), encoding="utf-8"
    )
    administrator({"fallback": False})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert session.status()["fallback"] == "" and asked == ["coder"]
    assert result.error is not None
    await session.close()


async def test_a_model_nobody_is_signed_in_to_is_left_out_and_said(
    project: Path, home: Path, asked: list[str]
) -> None:
    (home / "settings.json").write_text(
        json.dumps({"fallback": {"models": ["oci:openai.gpt-oss-120b", "demo:backup"]}}),
        encoding="utf-8",
    )
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert session.status()["fallback"].startswith("demo:backup")
    assert any(
        said.startswith("fallback: oci:openai.gpt-oss-120b is left out.")
        for said in session.problems
    )
    assert asked == ["coder", "backup"] and result.error is None
    await session.close()
