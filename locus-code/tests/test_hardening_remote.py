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
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code.engine import remote
from locus_code.engine.remote import workspace as remote_workspace
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from remote_support import ADDRESS, Host, ShellSession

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


# ---------------------------------------------------------- symbolic links --


def linked(host: Host) -> Path:
    """Links on the host, as a repository nobody reviewed could hold them."""
    folder = host.folder
    (folder / "secrets").mkdir()
    (folder / "secrets" / "key.txt").write_text("held back by a rule\n", encoding="utf-8")
    (folder / "to-outside.txt").symlink_to(folder.parent / "outside.txt")
    (folder / "to-env").symlink_to(folder / ".env")
    (folder / "shortcut").symlink_to(folder / "secrets", target_is_directory=True)
    (folder / "up").symlink_to(folder.parent, target_is_directory=True)
    return folder


async def test_a_link_in_the_folder_does_not_lead_the_file_tools_out_of_it(
    project: Path, host_machine: Host
) -> None:
    folder = linked(host_machine)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="bypass"
    )

    await session.prompt(call("read", path="to-outside.txt"))
    await session.prompt(call("read", path="up/outside.txt"))
    await session.prompt(call("write", path="to-outside.txt", content="overwritten\n"))
    await session.prompt(call("write", path="up/planted.txt", content="x"))
    await session.prompt(call("grep", pattern="workspace", path="up"))

    said = await results(session)
    assert "not in the workspace" not in said, "the file behind the link was not read"
    assert said.count("path escapes the workspace") >= 4
    assert (folder.parent / "outside.txt").read_text() == "not in the workspace\n"
    assert not (folder.parent / "planted.txt").exists()
    await session.close()


async def test_a_link_does_not_lead_round_a_rule(
    project: Path, home: Path, host_machine: Host
) -> None:
    linked(host_machine)
    rules = {"deny": ["Read(.env)", "Read(secrets/**)"]}
    (home / "settings.json").write_text(json.dumps({"permissions": rules}), encoding="utf-8")
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="bypass"
    )

    # The gate weighs the name a call gives. Under these names no rule matches...
    await session.prompt(call("read", path="to-env"))
    await session.prompt(call("read", path="shortcut/key.txt"))

    # ...and the file tools take no link, so the files the rules name stay closed.
    said = await results(session)
    assert "on-the-host" not in said and "held back by a rule" not in said
    await session.close()


async def test_files_that_are_no_links_are_read_and_written_as_before(
    project: Path, tmp_path: Path, host_machine: Host
) -> None:
    linked(host_machine)
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="bypass"
    )

    await session.prompt(call("read", path="README.md"))
    await session.prompt(call("write", path="new/deep/notes.txt", content="in a new folder\n"))
    await session.prompt(call("read", path=str(host_machine.folder / "new" / "deep" / "notes.txt")))

    said = await results(session)
    assert "# The app on the host" in said and "in a new folder" in said
    assert (host_machine.folder / "new" / "deep" / "notes.txt").is_file()
    await session.close()


def test_a_folder_that_is_itself_reached_through_a_link_is_a_workspace(tmp_path: Path) -> None:
    # As /tmp is on macOS: the folder a session is started for is behind a link.
    real = (tmp_path / "real").resolve()
    (real / "sub").mkdir(parents=True)
    (real / "sub" / "a.txt").write_text("here\n", encoding="utf-8")
    (real / "inner").symlink_to(real / "sub", target_is_directory=True)
    (tmp_path / "door").symlink_to(real, target_is_directory=True)
    backend = remote_workspace.SessionWorkspace(
        ShellSession(), root=str(tmp_path.resolve() / "door"), state_dir=str(tmp_path / "state")
    )

    assert backend.read_bytes("sub/a.txt") == b"here\n"
    with pytest.raises(Exception, match="invalid_path"):
        backend.read_bytes("inner/a.txt")


def test_the_host_is_asked_once_for_the_looks_one_call_takes(tmp_path: Path) -> None:
    folder = tmp_path.resolve()
    (folder / "a.txt").write_text("x\n", encoding="utf-8")
    session = ShellSession()
    asked: list[str] = []
    run = session.exec

    def exec_(command: str, *, timeout: float) -> tuple[int | None, bytes]:
        if "pwd -P" in command:
            asked.append(command)
        return run(command, timeout=timeout)

    session.exec = exec_  # type: ignore[method-assign]
    backend = remote_workspace.SessionWorkspace(
        session, root=str(folder), state_dir=str(tmp_path / "state")
    )

    backend.stat("a.txt")
    backend.read_bytes("a.txt")
    backend.read_lines("a.txt")

    assert len(asked) == 1


# -------------------------------------------------------------- instructions --


async def test_the_instructions_are_those_of_the_remote_folder(
    project: Path, home: Path, host_machine: Host
) -> None:
    (project / "AGENTS.md").write_text("Local project: use tabs.\n", encoding="utf-8")
    (home / "AGENTS.md").write_text("Mine: answer briefly.\n", encoding="utf-8")
    (host_machine.folder / "AGENTS.md").write_text("Remote project: use spaces.\n")
    (host_machine.folder / "LOCUS.md").symlink_to(host_machine.folder.parent / "outside.txt")

    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    told = session.system_prompt
    assert "Remote project: use spaces." in told and "Mine: answer briefly." in told
    assert "Local project: use tabs." not in told, "another project's rules do not apply there"
    assert "not in the workspace" not in told, "instructions are not read through a link either"
    assert [item.shown for item in session.instructions] == ["~/.locus/AGENTS.md", "AGENTS.md"]
    await session.close()


def test_the_remote_workspace_keeps_the_contract_every_workspace_keeps(tmp_path: Path) -> None:
    from locus.harness.testing import run_conformance

    folder = (tmp_path / "work").resolve()
    folder.mkdir()
    backend = remote_workspace.SessionWorkspace(
        ShellSession(), root=str(folder), state_dir=str(tmp_path / "state")
    )

    # The SDK's own checks: bytes, paths, missing files, searches, commands, background
    # jobs. The ones that time a runaway command are left out: they are the SDK's to
    # keep, and a loaded machine fails them for no fault of the backend.
    failed = {check for check, _ in run_conformance(backend, timeouts=False).failed}

    # The machine that plays the host here may be a Mac, whose `stat` cannot list files
    # for the SDK: such a host is refused when a session starts. On Linux nothing fails.
    lists_files = {
        "ls lists one level or a bounded tree",
        "recursive walks skip the noise",
        "glob matches the top level with **",
    }
    assert failed <= (set() if sys.platform.startswith("linux") else lists_files)
