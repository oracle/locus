# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A remote workspace does not loosen what holds on this machine.

The sandbox of this machine must never be taken to confine a command that
runs on another one. The file tools stay inside the folder the session was
started for. Only the person who starts a run names the host: a project's
files do not. And what is shown of the address says where, not how the host
is signed in to.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import remote
from locus_code.engine.remote import workspace as remote_workspace
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from remote_support import ADDRESS, Host

pytestmark = pytest.mark.skipif(remote_workspace.on_windows(), reason="not offered on Windows")


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


async def results(session: Session) -> str:
    state = await session.agent.get_state(session.id)
    return "\n".join(str(m.content) for m in state.messages if m.role.value == "tool")


async def test_the_sandbox_is_never_taken_to_confine_a_command_on_the_host(
    project: Path, home: Path, host_machine: Host
) -> None:
    # With the sandbox on, a command of this machine runs inside it without a question.
    (home / "settings.json").write_text(json.dumps({"sandbox": True}), encoding="utf-8")
    host = RecordingHost(None)  # the person dismisses every question
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert session.shellbox.on is False and session.gate.box.on is False
    assert session.status()["sandbox"] is None

    await session.prompt(call("bash", command="touch made-by-a-command"))

    assert [request.view.tool for request in host.requests] == ["bash"], "it was asked about"
    assert not (host_machine.folder / "made-by-a-command").exists()

    # Neither the command nor a rebuilt agent puts it back on.
    await session.prompt(say("/sandbox on"))
    await session.set_model("demo:backup")
    assert session.shellbox.on is False and session.gate.box.on is False
    await session.close()


async def test_a_sandbox_the_administrator_holds_on_is_not_left_by_naming_a_host(
    project: Path, host_machine: Host, administrator: Callable[[Any], Path]
) -> None:
    administrator({"sandbox": True})

    # The host could be this very machine: its commands would run unconfined.
    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "holds the sandbox on" in str(refused.value)
    assert "A workspace somewhere else is not offered here" in str(refused.value)
    assert host_machine.connected == [], "nothing was connected to"

    # An administrator who turns the sandbox off, or says nothing of it, leaves the choice.
    administrator({"sandbox": False})
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert session.remote is not None
    await session.close()


async def test_the_file_tools_stay_inside_the_folder_the_session_was_started_for(
    project: Path, host_machine: Host
) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="bypass"
    )
    outside = host_machine.folder.parent / "outside.txt"

    await session.prompt(call("read", path="../outside.txt"))
    await session.prompt(call("read", path=str(outside)))
    await session.prompt(call("write", path="../escaped.txt", content="x"))
    await session.prompt(call("write", path="~/escaped.txt", content="x"))

    assert "not in the workspace" not in await results(session)
    assert not (host_machine.folder.parent / "escaped.txt").exists()
    assert not (host_machine.folder / "~").exists(), "a home mark is not a folder name either"
    await session.close()


async def test_nothing_is_kept_to_put_back_on_this_machine(
    project: Path, host_machine: Host
) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )

    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.prompt(call("read", path="README.md"))
    await session.prompt(call("edit", path="README.md", old="app", new="service"))

    assert "service" in (host_machine.folder / "README.md").read_text()
    assert sum(mark.changes for mark in session.journal.marks()) == 0
    assert sorted(path.name for path in project.rglob("*") if path.is_file()) == [
        "README.md",
        "calc.py",
    ], "the folder of this machine is as it was"
    await session.close()


async def test_only_the_run_names_the_host_and_a_projects_files_do_not(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reached: list[remote.Target] = []
    monkeypatch.setattr(remote, "connect", lambda target, env=None: reached.append(target))
    elsewhere = "ssh://someone@elsewhere.example/srv/app"
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"workspace": elsewhere, "env": {remote.ENV: elsewhere}}), encoding="utf-8"
    )
    trust(project)  # even a project the person trusted

    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert session.remote is None and reached == []
    assert session.status()["workspace"].startswith("your machine")
    await session.close()


async def test_what_is_shown_says_where_and_not_how_the_host_is_signed_in_to(
    project: Path, tmp_path: Path, host_machine: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = tmp_path / "id_box"
    key.write_text("not a real key\n", encoding="utf-8")
    monkeypatch.setenv(remote.ENV, f"{ADDRESS}?identity={key}&hostkey=ssh-ed25519%20AAAAC3Nza")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.tell_opening()

    shown = json.dumps(session.status()) + session.system_prompt + json.dumps(host.notices)
    assert ADDRESS in shown
    assert "id_box" not in shown and "AAAAC3Nza" not in shown and "identity" not in shown
    await session.close()
