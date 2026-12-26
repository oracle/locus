# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A session whose workspace is on another machine.

The host in these tests is a folder of this machine reached through the SDK's
own backend (``remote_support``): the commands run and the files are real,
and only the SSH connection is stood in for.
"""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost, say
from locus_code import cli
from locus_code.engine import headless, installed, models, remote
from locus_code.engine.remote import workspace as remote_workspace
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore
from remote_support import ADDRESS, Host, ShellSession

pytestmark = pytest.mark.skipif(remote_workspace.on_windows(), reason="not offered on Windows")


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


def notices(host: RecordingHost, title: str) -> list[str]:
    return [detail for _, said, detail in host.notices if said == title]


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


# ------------------------------------------------------------ the address --


def test_an_address_names_who_where_and_which_folder() -> None:
    plain = remote.parse("ssh://build-box/srv/app")
    assert (plain.host, plain.path, plain.user, plain.port) == ("build-box", "/srv/app", "", 22)

    full = remote.parse(
        "ssh://deploy@build-box:2222/srv/app/?identity=~/.ssh/box&hostkey=ssh-ed25519%20AAAA"
    )
    assert (full.user, full.port, full.path) == ("deploy", 2222, "/srv/app")
    assert (full.identity, full.hostkey) == ("~/.ssh/box", "ssh-ed25519 AAAA")
    # What a person is shown says where, and nothing of how the host is signed in to.
    assert full.shown == "ssh://deploy@build-box:2222/srv/app"
    assert remote.parse(" ssh://build-box/srv/../srv/app ").path == "/srv/app"


def test_an_openshell_address_names_the_gateway_the_workspace_and_the_sandbox() -> None:
    plain = remote.parse("openshell:///dev")
    assert (plain.kind, plain.host, plain.group, plain.sandbox) == (
        "openshell",
        "",
        "default",
        "dev",
    )
    assert (plain.path, plain.create, plain.image) == ("/sandbox", False, "")
    assert plain.shown == "openshell:///dev" and plain.place == "the sandbox dev"

    full = remote.parse("openshell://lab/team/dev?create&image=python:3.12&root=/sandbox/app")
    assert (full.host, full.group, full.sandbox) == ("lab", "team", "dev")
    assert (full.path, full.create, full.image) == ("/sandbox/app", True, "python:3.12")
    assert full.shown == "openshell://lab/team/dev"
    # A gateway by its address, with no sign-in: one on this machine.
    local = remote.parse("openshell://127.0.0.1:8080/dev")
    assert remote_workspace._gateway(local) == {"endpoint": "127.0.0.1:8080"}
    assert remote_workspace._gateway(full) == {"cluster": "lab"}
    assert remote_workspace._gateway(plain) == {}
    assert remote.parse("ssh://build-box/srv/app").place == "build-box"


@pytest.mark.parametrize(
    ("address", "said"),
    [
        ("build-box:/srv/app", "is not a workspace this version reaches"),
        ("docker://box/srv/app", "is not a workspace this version reaches"),
        ("ssh:///srv/app", "names no host"),
        ("ssh://build-box", "names no folder"),
        ("ssh://build-box/", "names no folder"),
        ("ssh://deploy:hunter2@build-box/srv/app", "A password is not taken"),
        ("ssh://build-box/srv/app?password=x", "password is not an option"),
        ("ssh://build-box/srv/app?create", "create is not an option"),
        ("ssh://build-box:port/srv/app", "is not a workspace"),
        ("openshell://", "names no sandbox"),
        ("openshell:///team/dev/extra", "names no sandbox"),
        ("openshell://me:hunter2@gateway/dev", "A password is not taken"),
        ("openshell:///dev?image=python:3.12", "it goes with ?create"),
        ("openshell:///dev?root=/", "is not a folder inside the sandbox"),
        ("openshell:///dev?identity=key", "identity is not an option"),
    ],
)
def test_an_address_that_is_not_one_is_refused_in_words(address: str, said: str) -> None:
    with pytest.raises(remote.WorkspaceError) as refused:
        remote.parse(address)
    assert said in str(refused.value)
    assert "hunter2" not in str(refused.value), "a password typed by mistake is not repeated"


# ----------------------------------------------------- where the tools act --


async def test_the_tools_act_on_the_host_and_not_on_this_machine(
    project: Path, host_machine: Host
) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    assert session.remote is not None and session.workdir == host_machine.folder

    await session.prompt(call("write", path="notes.txt", content="written by the agent\n"))
    await session.prompt(call("read", path="README.md"))
    await session.prompt(call("grep", pattern="on the host"))
    await session.prompt(call("bash", command="pwd && ls docs/.. | sort | head -3"))

    assert (host_machine.folder / "notes.txt").read_text() == "written by the agent\n"
    assert not (project / "notes.txt").exists(), "nothing was written on this machine"
    said = await results(session)
    assert "# The app on the host" in said[1], "its README, not the one of this machine's folder"
    assert "README.md" in said[2]
    assert str(host_machine.folder) in said[3] and "notes.txt" in said[3]
    await session.close()


async def test_the_session_says_where_it_works_and_what_is_left_off(
    project: Path, host_machine: Host
) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.tell_opening()

    status = session.status()
    assert status["workspace"] == ADDRESS
    assert status["cwd"] == str(project.resolve()), "the session itself is still kept here"
    assert status["branch"] is None and status["sandbox"] is None
    (told,) = notices(host, f"Working on {ADDRESS}")
    assert "Language servers, worktrees, /rewind" in told

    # The agent is told the folder on the host, and that it is somewhere else.
    assert f"Working directory: {host_machine.folder}" in session.system_prompt
    assert ADDRESS in session.system_prompt

    tools = set(status["tools"])
    assert {"read", "write", "edit", "grep", "glob", "bash", "bash_output"} <= tools
    for local_only in ("lsp", "enter_worktree", "zoom_image", "generate_image"):
        assert local_only not in tools, f"{local_only} works on files of this machine"
    assert "worktree" not in [info.name for info in session.command_infos()]
    assert session.files("READ") == [], "no file of this machine is offered to mention"
    await session.close()


async def test_what_goes_back_on_this_machine_is_refused_and_says_why(
    project: Path, host_machine: Host
) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    await session.prompt(call("write", path="notes.txt", content="x"))

    await session.prompt(say("/rewind last"))
    assert "puts files back on this machine" in notices(host, "Going back is not offered here")[0]
    assert (host_machine.folder / "notes.txt").exists(), "nothing was undone"

    await session.prompt(say("/sandbox on"))
    assert "cannot be switched on" in notices(host, "The sandbox does not apply here")[0]
    assert session.shellbox.on is False

    with pytest.raises(Exception, match="a worktree is a folder of this machine"):
        await session.enter_worktree("feature")
    await session.close()


# -------------------------------------------------------- the same gate --


async def test_a_change_on_the_host_is_asked_about_like_any_other(
    project: Path, host_machine: Host
) -> None:
    host = RecordingHost(None)  # the person dismisses every question
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.prompt(call("bash", command="touch made-by-a-command"))
    await session.prompt(call("read", path="README.md"))

    assert [request.view.tool for request in host.requests] == ["write", "bash"]
    assert not (host_machine.folder / "notes.txt").exists()
    assert not (host_machine.folder / "made-by-a-command").exists()
    assert "# The app on the host" in (await results(session))[-1], "a read is not asked about"
    await session.close()


async def test_the_rules_are_read_against_paths_on_the_host(
    project: Path, home: Path, host_machine: Host
) -> None:
    rules = {"deny": ["Read(.env)"], "allow": ["Write(docs/**)"]}
    (home / "settings.json").write_text(json.dumps({"permissions": rules}), encoding="utf-8")
    host = RecordingHost(None)
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(call("read", path=".env"))
    await session.prompt(call("read", path=str(host_machine.folder / ".env")))
    await session.prompt(call("write", path="docs/guide.md", content="allowed by a rule\n"))

    said = await results(session)
    assert "on-the-host" not in "".join(said), "a deny rule holds under either spelling"
    assert (host_machine.folder / "docs" / "guide.md").read_text() == "allowed by a rule\n"
    assert host.requests == [], "the rules decided: nobody was asked"
    await session.close()


# ------------------------------------------------------------- stopping --


def test_a_stop_ends_the_command_the_agent_waits_on_where_it_runs(host_machine: Host) -> None:
    backend = host_machine.connect(remote.parse(ADDRESS))
    server = backend.start_background("sleep 30")
    ended: list[Any] = []
    waiting = threading.Thread(
        target=lambda: ended.append(backend.run("sleep 30; echo not reached", timeout=60))
    )
    started = time.monotonic()
    waiting.start()
    while not backend.waited() and time.monotonic() - started < 10:
        time.sleep(0.02)
    assert [command for _, command in backend.waited()] == ["sleep 30; echo not reached"]

    assert backend.interrupt() == 1
    waiting.join(timeout=15)

    assert not waiting.is_alive() and time.monotonic() - started < 20
    assert b"not reached" not in ended[0].output
    assert backend.waited() == [], "it was collected"
    # A server the agent started in the background is not the turn's to stop.
    assert [job.handle for job in backend.list_background() if job.running] == [server.handle]

    # Nothing the agent waits on starts between a stop and the next turn.
    with pytest.raises(Exception, match="Interrupted: the turn was stopped"):
        backend.start_background("echo too late", foreground=True)
    backend.resume()
    assert backend.run("echo back", timeout=10).output.strip() == b"back"
    backend._stop()
    backend._stop()  # a signal, and then the session's own closing
    assert host_machine.closed == 1, "the connection is let go with the session, once"


async def test_the_persons_own_command_runs_on_the_host(project: Path, host_machine: Host) -> None:
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    ran = await session.shell("pwd")

    assert str(host_machine.folder) in json.dumps(ran)
    await session.close()
    assert host_machine.closed == 1


def test_a_stop_never_lets_the_next_step_of_a_command_line_run(host_machine: Host) -> None:
    # Of `make test; git push`, a stop during the tests must not let the push run. A
    # shell that is only asked to end sometimes starts its next step first, so the
    # stop is tried a few times over.
    backend = host_machine.connect(remote.parse(ADDRESS))
    marker = host_machine.folder / "pushed"
    for _ in range(6):
        waiting = threading.Thread(
            target=backend.run, args=("sleep 30; touch pushed",), kwargs={"timeout": 60}
        )
        waiting.start()
        deadline = time.monotonic() + 10
        while not backend.waited() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)  # the command line has reached its first step

        assert backend.interrupt() == 1
        waiting.join(timeout=15)

        assert not waiting.is_alive()
        time.sleep(0.3)
        assert not marker.exists(), "the step after the one that was stopped ran"
        backend.resume()
    backend._stop()


def test_a_remote_workspace_has_all_a_session_uses_of_one() -> None:
    # What the session's modules call on ``self.backend`` whichever kind it is.
    used = (
        *("shell", "box", "root", "capabilities", "interrupt", "resume", "run", "waited"),
        *("_stop", "start_background", "wait_background", "read_background"),
        *("write_background", "kill_background", "release_background", "list_background"),
    )
    for name in used:
        assert hasattr(remote_workspace.SessionWorkspace, name), name
    made = remote_workspace.SessionWorkspace(ShellSession(), root="/srv/app")
    assert made.shell.language == "bash" and made.root == Path("/srv/app")


# ------------------------------------------------- a session that is kept --


async def test_a_saved_session_goes_on_where_it_worked(
    project: Path, host_machine: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await first.prompt(say("hello"))
    await first.close()
    store = SessionStore(project, first.id)
    assert store.load_meta().workspace == ADDRESS  # type: ignore[union-attr]

    # Taken up again without naming it: it is the session's own.
    monkeypatch.delenv(remote.ENV)
    again = await Session.open(store=store, host=RecordingHost())
    assert again.remote == remote.parse(ADDRESS) and len(host_machine.connected) == 2
    copy = await again.fork("another line of work")
    assert copy.workspace == ADDRESS, "a copy is about the same files"
    await again.close()

    # A conversation is about the files of one place.
    monkeypatch.setenv(remote.ENV, "ssh://deploy@another-box/srv/app")
    with pytest.raises(remote.WorkspaceError, match="This session works on ssh://deploy@build-box"):
        await Session.open(store=store, host=RecordingHost())
    assert len(host_machine.connected) == 2, "the other host was not connected to"


async def test_a_session_of_this_machine_is_not_moved_to_a_host(
    project: Path, host_machine: Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(remote.ENV)
    local = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    await local.prompt(say("hello"))
    await local.close()
    assert local.remote is None and local.status()["workspace"].startswith("your machine")

    monkeypatch.setenv(remote.ENV, ADDRESS)
    with pytest.raises(remote.WorkspaceError, match="This session worked on this machine"):
        await Session.open(store=SessionStore(project, local.id), host=RecordingHost())
    assert host_machine.connected == []


# ------------------------------------------------------ the command line --


def test_the_workspace_of_the_command_line_reaches_the_session_of_one_prompt(
    project: Path,
    host_machine: Host,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv(remote.ENV)
    monkeypatch.setenv(remote.ENV, "")  # put back when the test ends: the command line sets it
    monkeypatch.chdir(project)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    wanted = json.dumps({"tool": "read", "args": {"path": "README.md"}})

    code = cli.main(["-p", f"json {wanted}", "-m", "demo:coder", "--workspace", ADDRESS])

    assert code == 0 and host_machine.connected == [remote.parse(ADDRESS)]
    assert "README.md" in capsys.readouterr().err, "the read is noted like any tool call"


def test_an_address_that_is_not_one_starts_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(project)
    with pytest.raises(SystemExit) as stopped:
        cli.main(["-p", "hello", "-m", "demo:coder", "--workspace", "build-box:/srv/app"])
    assert stopped.value.code == 2
    assert "is not a workspace this version reaches" in capsys.readouterr().err

    # A worktree is a folder of this machine: the two do not go together.
    both = ["-p", "hello", "-m", "demo:coder", "--workspace", ADDRESS, "--worktree"]
    assert cli.main(both) == 2
    assert "name one of the two" in capsys.readouterr().err


async def test_a_host_that_is_not_reached_starts_no_session_and_says_why(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(remote.ENV, ADDRESS)

    def refuse(target: remote.Target, env: Any = None) -> Any:
        raise remote.WorkspaceError(f"{target.shown} could not be reached: timed out")

    monkeypatch.setattr(remote, "connect", refuse)
    out, err = io.StringIO(), io.StringIO()

    code = await headless.run_headless("hello", cwd=project, model="demo:coder", out=out, err=err)

    assert code == 2 and out.getvalue() == ""
    assert err.getvalue() == f"locus: {ADDRESS} could not be reached: timed out\n"


def test_what_went_wrong_with_the_connection_is_said_with_what_to_do(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = remote.parse(ADDRESS)
    why = remote_workspace._why

    unknown = why(RuntimeError("Server 'build-box' not found in known_hosts"), target)
    assert "nothing was sent to it" in unknown and "ssh build-box" in unknown
    refused = why(RuntimeError("Authentication failed."), target)
    assert "ssh-add" in refused and "?identity=<file>" in refused
    assert why(TimeoutError("timed out"), target).startswith(f"{ADDRESS} could not be reached")

    # Without the SSH client installed, the session says how to get it.
    def missing() -> Any:
        raise ImportError("No module named 'paramiko'")

    # ... in the words for this install: here, one made with pip.
    monkeypatch.setattr(installed, "install_kind", lambda: "pip")
    monkeypatch.setattr(remote_workspace, "_ssh_class", missing)
    with pytest.raises(remote.WorkspaceError, match=r"pip install 'locus-code\[ssh\]'"):
        remote_workspace.connect(target)
    monkeypatch.setattr(remote_workspace, "_openshell_class", missing)
    with pytest.raises(remote.WorkspaceError, match=r"pip install 'locus-code\[openshell\]'"):
        remote_workspace.connect(remote.parse("openshell:///dev"))

    monkeypatch.setattr(remote_workspace, "on_windows", lambda: True)
    with pytest.raises(remote.WorkspaceError, match="not offered on Windows"):
        remote_workspace.connect(target)


def test_a_key_file_that_is_not_there_is_said_before_anything_is_sent(tmp_path: Path) -> None:
    target = remote.parse(f"{ADDRESS}?identity={tmp_path}/no-such-key")
    with pytest.raises(remote.WorkspaceError, match="is not there"):
        remote_workspace.connect(target)
    assert isinstance(remote.WorkspaceError("x"), models.ModelError), "said where a start fails"


# ------------------------------------------------------ an OpenShell sandbox --


class Gateway:
    """An OpenShell gateway as its client shows it: the sandboxes it has, and what was asked."""

    def __init__(self, folder: Path, sandboxes: set[str]) -> None:
        self.folder = folder
        self.sandboxes = sandboxes
        self.made: list[tuple[str, str, Any]] = []
        self.waited: list[str] = []
        self.deleted: list[str] = []
        self.closed = 0

    def get(self, name: str, *, workspace: str) -> str:
        if name not in self.sandboxes:
            raise RuntimeError('status = StatusCode.NOT_FOUND\n\tdetails = "sandbox not found"')
        return name

    def create(self, *, workspace: str, name: str, spec: Any = None) -> str:
        self.made.append((workspace, name, spec))
        self.sandboxes.add(name)
        return name

    def wait_ready(self, name: str, *, workspace: str, timeout_seconds: float) -> None:
        self.waited.append(name)

    def delete(self, name: str, **more: Any) -> None:
        self.deleted.append(name)

    def close(self) -> None:
        self.closed += 1


@pytest.fixture
def gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Gateway:
    """A gateway with one sandbox, ``dev``, whose folder is a folder of this machine."""
    folder = (tmp_path / "sandbox").resolve()
    folder.mkdir()
    (folder / "README.md").write_text("# In the sandbox\n", encoding="utf-8")
    made = Gateway(folder, {"dev"})

    class Sandbox(remote_workspace.Remote, remote_workspace.SessionBackend):
        """The backend the SDK would make over the gateway's client."""

        _owns_sandbox = False

        @property
        def client(self) -> Gateway:
            return made

        def _destroy(self) -> None:
            made.close()

        @classmethod
        def connect(
            cls, sandbox: str, *, workspace: str, root: str, env: Any, **gateway: Any
        ) -> Any:
            made.asked = {"sandbox": sandbox, "workspace": workspace, "root": root, **gateway}  # type: ignore[attr-defined]
            return cls(ShellSession(), root=str(folder), state_dir=str(tmp_path / "state"))

    monkeypatch.setattr(remote_workspace, "_openshell_class", lambda: Sandbox)
    monkeypatch.setattr(remote_workspace, "_image_spec", lambda image: {"image": image})
    # The sandbox is a Linux one, whatever machine plays it in this test.
    monkeypatch.setattr(remote_workspace, "_READY", f"echo ready; echo {remote_workspace.LISTS}")
    return made


async def test_a_session_works_in_an_openshell_sandbox(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(remote.ENV, "openshell://lab/team/dev")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")
    await session.tell_opening()

    await session.prompt(call("write", path="notes.txt", content="in the sandbox\n"))
    await session.prompt(call("bash", command="cat notes.txt README.md"))

    # The gateway by the name the openshell program knows it by, and the folder inside.
    assert gateway.asked == {  # type: ignore[attr-defined]
        "sandbox": "dev",
        "workspace": "team",
        "root": "/sandbox",
        "cluster": "lab",
    }
    assert (gateway.folder / "notes.txt").read_text() == "in the sandbox\n"
    assert "# In the sandbox" in (await results(session))[-1]
    assert session.status()["workspace"] == "openshell://lab/team/dev"
    assert notices(host, "Working on openshell://lab/team/dev")
    assert gateway.made == [], "a sandbox that is there is not made again"

    await session.prompt(say("/sandbox on"))
    assert "run on the sandbox dev" in notices(host, "The sandbox does not apply here")[0]
    await session.close()
    assert gateway.closed == 1 and gateway.deleted == [], "the sandbox is kept"


async def test_a_sandbox_is_made_only_where_the_address_says_so(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(remote.ENV, "openshell:///scratch")
    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert "There is no sandbox scratch in the OpenShell workspace default" in str(refused.value)
    assert "?create" in str(refused.value) and gateway.made == []

    monkeypatch.setenv(remote.ENV, "openshell:///scratch?create&image=python:3.12")
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.tell_opening()

    assert gateway.made == [("default", "scratch", {"image": "python:3.12"})]
    assert gateway.waited == ["scratch"], "it was waited for before anything ran in it"
    assert gateway.asked.get("cluster") is None, "no name: the active gateway"  # type: ignore[attr-defined]
    (kept,) = notices(host, "The sandbox scratch was made for this session")
    assert "openshell sandbox delete scratch" in kept
    await session.close()
    assert gateway.deleted == [], "kept, so that the session can be taken up again"

    # Taken up again: the sandbox is there now, and is not made a second time.
    monkeypatch.delenv(remote.ENV)
    again = await Session.open(store=SessionStore(project, session.id), host=RecordingHost())
    assert again.remote is not None and len(gateway.made) == 1
    await again.close()


async def test_a_sandbox_that_could_not_be_made_is_not_left_behind(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(name: str, *, workspace: str, timeout_seconds: float) -> None:
        raise RuntimeError(f"sandbox {name} entered error phase")

    monkeypatch.setattr(gateway, "wait_ready", never)
    monkeypatch.setenv(remote.ENV, "openshell:///scratch?create")

    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "could not make the sandbox scratch, and nothing of it is kept" in str(refused.value)
    assert "entered error phase" in str(refused.value)
    assert gateway.deleted == ["scratch"]


async def test_a_sandbox_that_runs_nothing_is_said_before_the_session_is_built(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped(self: Any, command: str, *, timeout: float) -> tuple[int | None, bytes]:
        raise RuntimeError(
            'status = StatusCode.FAILED_PRECONDITION\n\tdetails = "sandbox is not ready"'
        )

    monkeypatch.setattr(ShellSession, "exec", stopped)
    monkeypatch.setenv(remote.ENV, "openshell:///dev")

    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert str(refused.value).startswith(
        "openshell:///dev does not run commands: sandbox is not ready."
    ), "what the gateway said, without the transport's wrapping"
    assert "`openshell sandbox get dev` shows its state" in str(refused.value)
    assert gateway.closed == 1, "the connection is let go"


async def test_a_place_without_the_tools_of_a_linux_system_is_refused_in_words(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As a macOS host answers: it runs the command, and its stat takes no -c.
    monkeypatch.setattr(remote_workspace, "_READY", "echo ready; if false; then echo lists; fi")
    monkeypatch.setenv(remote.ENV, "openshell:///dev")

    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    assert "not with the tools of a Linux system" in str(refused.value)
    assert "A macOS or BSD host is not a workspace in this version" in str(refused.value)
    assert gateway.closed == 1, "the connection is let go"


async def test_a_gateway_that_is_not_reached_starts_no_session(
    project: Path, gateway: Gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(name: str, *, workspace: str) -> str:
        raise RuntimeError('status = StatusCode.UNAVAILABLE\n\tdetails = "connection refused"')

    monkeypatch.setattr(gateway, "get", down)
    monkeypatch.setenv(remote.ENV, "openshell:///dev?create")

    with pytest.raises(remote.WorkspaceError) as refused:
        await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")
    assert str(refused.value).startswith(
        "The active gateway did not answer for openshell:///dev: connection refused. "
    )
    assert gateway.made == [], "a gateway that does not answer is not asked to make anything"
