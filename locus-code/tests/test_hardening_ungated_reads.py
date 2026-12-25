# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Every tool that reads goes through the gate, the ones the engine adds itself included.

``wait_shell`` returns what a background command printed and ``skill_file``
the text of a skill's files. Like every other read they are decided by the
gate: a stored key is taken out of what they return, a deny rule refuses
them, and the call is on the audit trail.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from locus.harness.backend import JobOutput, JobStatus

from conftest import RecordingHost, say
from locus_code.engine import connections
from locus_code.engine.connections import Connection
from locus_code.engine.session import Session
from locus_code.engine.workspace import Workspace

#: Built from parts so that no scanner takes it for a real key. It is not one.
KEY = "-".join(("sk", "test", "held", "key", "0123456789abcdef"))


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


def audited(session: Session) -> list[str]:
    """The tools the audit trail has a record for."""
    return [str(record["payload"]["action"]) for record in session.audit()["records"]]


@pytest.fixture
def printed_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stored key, and a background command that is read as having printed it."""
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))

    def read_background(self: Workspace, handle: str, offset: int = 0) -> JobOutput:
        data = f"the service started with {KEY}\n".encode()
        status = JobStatus(handle=handle, command="echo", running=False, exit_code=0)
        return JobOutput(status=status, data=data[offset:], offset=len(data))

    monkeypatch.setattr(Workspace, "read_background", read_background)


def user_settings(home: Path, **data: Any) -> None:
    (home / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def skill_with_a_note(home: Path, text: str) -> None:
    folder = home / "skills" / "notes"
    (folder / "references").mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        "---\nname: notes\ndescription: Keeps notes. Use it for notes.\n---\n\n# notes\n",
        encoding="utf-8",
    )
    (folder / "references" / "setup.md").write_text(text, encoding="utf-8")


async def test_wait_shell_takes_a_stored_key_out_of_what_it_returns(
    project: Path, printed_key: None
) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("wait_shell", handle="sh1", seconds=1))

    (result,) = await results(session)
    assert result.startswith("sh1 exited with code 0")
    assert KEY not in result and connections.WITHHELD in result
    assert "wait_shell" in audited(session), "the call is on the record"
    await session.close()


async def test_a_deny_rule_refuses_wait_shell(project: Path, home: Path, printed_key: None) -> None:
    user_settings(home, permissions={"deny": ["wait_shell"]})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("wait_shell", handle="sh1", seconds=1))

    (result,) = await results(session)
    assert result.startswith("Refused: a permission rule denies it")
    await session.close()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
async def test_wait_shell_of_a_subagent_in_a_worktree_takes_the_key_out_too(
    project: Path, printed_key: None
) -> None:
    for arguments in (
        ["init", "-q", "-b", "main"],
        ["add", "-A"],
        ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-q", "-m", "one"],
    ):
        subprocess.run(["git", *arguments], cwd=project, check=True, capture_output=True)
    session = await Session.create(cwd=project.resolve(), host=RecordingHost(), model="demo:coder")

    place = session._isolated_make()
    wait = next(tool for tool in place.tools if tool.name == "wait_shell")
    result = await wait.fn(handle="sh1", seconds=1)

    assert KEY not in result and connections.WITHHELD in result
    await session.close()


async def test_skill_file_takes_a_stored_key_out_of_what_it_returns(
    project: Path, home: Path
) -> None:
    connections.save(Connection("anthropic", "anthropic", api_key=KEY))
    skill_with_a_note(home, f"Set the key to {KEY} before the first run.\n")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("skill_file", skill_name="notes", path="references/setup.md"))

    (result,) = await results(session)
    assert "before the first run" in result
    assert KEY not in result and connections.WITHHELD in result
    assert "skill_file" in audited(session), "the call is on the record"
    await session.close()


async def test_a_deny_rule_refuses_skill_file(project: Path, home: Path) -> None:
    user_settings(home, permissions={"deny": ["skill_file"]})
    skill_with_a_note(home, "Nothing private.\n")
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    await session.prompt(call("skill_file", skill_name="notes", path="references/setup.md"))

    (result,) = await results(session)
    assert result.startswith("Refused: a permission rule denies it")
    await session.close()
