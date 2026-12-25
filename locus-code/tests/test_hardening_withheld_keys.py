# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""No provider's key in the environment is passed on to the commands the agent runs.

The engine reads a key from the environment to reach a model. What a command
prints is read by whichever model the session is on, which may be another
provider's, so a command is started without those variables: the key variable
of every provider that can be connected, not of two of them.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from locus_code.engine import connections, workspace


def key_variables() -> list[str]:
    """The key variable of every provider that can be connected."""
    return sorted({spec.key_env for spec in connections.providers() if spec.key_env})


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """A key in the environment for every provider, and the token Anthropic also reads."""
    held = {name: f"stand-in-for-{name.lower()}" for name in key_variables()}
    held["ANTHROPIC_AUTH_TOKEN"] = "stand-in-for-the-token"
    for name, value in held.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LOCUS_TEST_PLAIN", "passed on")
    return held


def test_the_provider_table_names_more_than_two_key_variables() -> None:
    names = key_variables()

    assert {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY"} <= set(names)
    assert len(names) > 10


def test_no_key_variable_is_in_what_a_command_starts_with(keys: dict[str, str]) -> None:
    environment = workspace.command_environment()

    assert [name for name in keys if name in environment] == []
    assert not [value for value in environment.values() if value.startswith("stand-in-for-")]
    # What is no key is passed on as it is.
    assert environment["LOCUS_TEST_PLAIN"] == "passed on"
    assert environment["PATH"] == os.environ["PATH"]


def test_the_workspace_and_a_language_server_start_without_them(
    keys: dict[str, str], tmp_path: Path
) -> None:
    space = workspace.Workspace(tmp_path)

    assert [name for name in keys if name in space._merged(None)] == []


def test_a_key_the_settings_pass_on_purpose_still_arrives(
    keys: dict[str, str], tmp_path: Path
) -> None:
    space = workspace.Workspace(tmp_path, env={"GROQ_API_KEY": "the project's own"})

    merged = space._merged(None)
    assert merged["GROQ_API_KEY"] == "the project's own"
    assert "OPENROUTER_API_KEY" not in merged


@pytest.mark.skipif(sys.platform == "win32", reason="runs the command in /bin/sh")
def test_a_command_the_agent_runs_cannot_print_a_key(keys: dict[str, str], tmp_path: Path) -> None:
    space = workspace.Workspace(tmp_path)
    try:
        job = space.start_background("env", foreground=True)
        space.wait_background(job.handle, 20)
        printed = space.read_background(job.handle, 0).data.decode("utf-8", "replace")
    finally:
        space.close()

    assert "LOCUS_TEST_PLAIN=passed on" in printed
    assert "stand-in-for-" not in printed


def test_what_is_scrubbed_and_what_is_withheld_are_the_same_variables(
    keys: dict[str, str],
) -> None:
    # A key that would be taken out of a tool's output is one a command never gets.
    assert set(connections.secrets()) == set(keys.values())
