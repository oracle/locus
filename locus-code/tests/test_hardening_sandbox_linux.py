# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Linux sandbox, read from what is generated for it: the ``bwrap`` command line and the
shell line around it.

None of these starts ``bwrap``: they hold on any system that has a POSIX
shell, and say what the line and the mounts are, not what Linux does with
them.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from hardening_sandbox_support import NO_SANDBOX_ON_WINDOWS, Place, make_place
from locus_code.engine import confine, sandbox
from locus_code.engine.sandbox import SandboxError, runtime

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason=NO_SANDBOX_ON_WINDOWS)


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    return make_place(tmp_path, monkeypatch)


# ------------------------------------- the programs the line itself starts --

PROGRAMS = ("bwrap", "mkdir", "rm", "rmdir")


def _stand_ins(folder: Path, names: tuple[str, ...] = PROGRAMS) -> Path:
    """A folder of programs that do nothing, under the names the line uses."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        program = folder / name
        program.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        program.chmod(0o755)
    return folder


def _line(place: Place, command: str = "echo hi") -> str:
    policy = place.policy()
    layout = policy.layout(place.project)
    return sandbox.wrap(command, policy, layout, how=sandbox.LINUX, cwd=place.project).line


def test_the_line_starts_no_program_from_a_folder_a_command_can_write(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = _stand_ins(place.project / "bin")
    temp = _stand_ins(place.scratch / "bin")
    system = _stand_ins(place.base / "system" / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join([str(mine), str(temp), str(system)]))
    line = _line(place)
    assert f"'{system}/bwrap' '--die-with-parent'" in line
    assert str(mine) not in line and str(temp) not in line
    # Every program the line starts is named by its full path.
    for name in ("mkdir", "rm", "rmdir"):
        named = [found.start() for found in re.finditer(rf"(?<![\w-]){name}(?![\w-])", line)]
        assert named, name
        for at in named:
            assert line[:at].endswith(f"'{system}/") and line[at + len(name)] == "'", name
    done = subprocess.run(["/bin/sh", "-n", "-c", line], capture_output=True, check=False)
    assert done.returncode == 0, done.stderr


def test_a_program_found_only_where_a_command_can_write_is_not_started(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = _stand_ins(place.project / "bin")
    monkeypatch.setenv("PATH", str(mine))
    with pytest.raises(SandboxError) as refused:
        _line(place)
    assert "bwrap" in str(refused.value) and "can write" in str(refused.value)
    # One of the tidying programs is held to the same.
    system = _stand_ins(place.base / "system" / "bin", ("bwrap", "mkdir", "rm"))
    monkeypatch.setenv("PATH", os.pathsep.join([str(system), str(mine)]))
    with pytest.raises(SandboxError) as refused:
        _line(place)
    assert "rmdir" in str(refused.value)


def test_a_link_in_a_closed_folder_to_a_program_a_command_can_write_is_passed_over(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    mine = _stand_ins(place.project / "bin")
    linked = place.base / "linked" / "bin"
    linked.mkdir(parents=True)
    for name in PROGRAMS:
        (linked / name).symlink_to(mine / name)
    system = _stand_ins(place.base / "system" / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join([str(linked), str(system)]))
    line = _line(place)
    assert f"'{system}/bwrap'" in line and str(linked) not in line


def test_an_entry_of_the_path_that_is_not_a_full_path_is_passed_over(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stand_ins(place.project)
    system = _stand_ins(place.base / "system" / "bin")
    monkeypatch.chdir(place.project)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", "bin", str(system)]))
    line = _line(place)
    assert f"'{system}/bwrap'" in line
    # And a machine whose only bwrap is found that way has none.
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", os.pathsep.join([".", ""]))
    found = runtime._mechanism()
    assert found.how is None and "bwrap" in found.reason


def test_the_launcher_for_programs_names_no_bwrap_a_command_can_write(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The sandbox that programs calling tools run in keeps a launcher, which
    # names the bwrap it starts.
    mine = _stand_ins(place.project / "bin", ("bwrap",))
    _stand_ins(place.project, ("bwrap",))
    temp = _stand_ins(place.scratch / "bin", ("bwrap",))
    system = _stand_ins(place.base / "system" / "bin", ("bwrap",))
    monkeypatch.chdir(place.project)
    # These tests themselves live in the machine's temp folder: here one
    # folder stands in for it, as for the sandbox of commands.
    monkeypatch.setattr(confine, "_written", lambda: [place.project, place.scratch])
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(mine), str(temp), str(system)]))
    assert confine._bwrap() == str(system / "bwrap")
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(mine), str(temp)]))
    assert confine._bwrap() is None
    # What it takes for one that a command writes: the project, the temp folders.
    monkeypatch.undo()
    assert Path(os.path.realpath(os.getcwd())) in confine._written()
    assert Path(os.path.realpath(tempfile.gettempdir())) in confine._written()


def test_the_line_tidies_with_the_programs_it_was_given(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real tools, by the names this machine has them under, and a
    # stand-in for bwrap that does nothing: the line runs to its end.
    tools = {name: runtime_path(name) for name in ("mkdir", "rm", "rmdir")}
    held = place.project / "sub" / ".locus"
    held.mkdir(parents=True)
    left = place.project / "sub" / "left-empty"
    left.write_text("", encoding="utf-8")
    line = sandbox.linux._linux_line(
        "true", [(held, True), (left, False)], place.locus, programs=tools
    )
    done = subprocess.run(["/bin/sh", "-c", line], capture_output=True, check=False, timeout=30)
    assert done.returncode == 0, done.stderr
    assert not held.exists() and not left.exists()
    assert not list((place.locus / "sandbox" / "running").iterdir())


def runtime_path(name: str) -> str:
    for folder in ("/bin", "/usr/bin"):
        if os.access(f"{folder}/{name}", os.X_OK):
            return f"{folder}/{name}"
    pytest.skip(f"this system has no {name} in /bin or /usr/bin")


# ------------------------------------------ the sockets of services: hidden --


def _socket(path: Path) -> Path:
    """A Unix socket at ``path``. Bound by a short name: a path has a length it cannot pass."""
    path.parent.mkdir(parents=True, exist_ok=True)
    before = os.getcwd()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as made:
        os.chdir(path.parent)
        try:
            made.bind(path.name)
        finally:
            os.chdir(before)
    return path


def _arguments(place: Place, raw: object = True, root: Path | None = None) -> list[str]:
    policy = place.policy(raw)
    layout = policy.layout(root or place.project)
    return sandbox.linux_arguments(policy, layout, bwrap="/usr/bin/bwrap", cwd=layout.root)


def _pairs(line: list[str], option: str) -> list[tuple[str, str]]:
    return [(line[at + 1], line[at + 2]) for at, word in enumerate(line) if word == option]


def _after(line: list[str], option: str) -> list[str]:
    return [line[at + 1] for at, word in enumerate(line) if word == option]


@pytest.fixture
def services(place: Place, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder standing in for /run, with a resolver file /etc/resolv.conf leads to."""
    run = place.base / "run"
    (run / "systemd" / "resolve").mkdir(parents=True)
    (run / "systemd" / "resolve" / "stub-resolv.conf").write_text("nameserver 127.0.0.53\n")
    (run / "user" / "1000").mkdir(parents=True)
    etc = place.base / "etc"
    etc.mkdir()
    (etc / "resolv.conf").symlink_to(run / "systemd" / "resolve" / "stub-resolv.conf")
    monkeypatch.setattr(sandbox.linux, "LINUX_RUNTIME", (str(run),))
    monkeypatch.setattr(sandbox.linux, "LINUX_RESOLVER", str(etc / "resolv.conf"))
    monkeypatch.setattr(sandbox.linux, "LINUX_SOCKETS", ())
    return run


def test_the_folder_of_system_services_is_hidden_as_a_whole(place: Place, services: Path) -> None:
    _socket(services / "docker.sock")
    _socket(services / "deep" / "er" / "than" / "any" / "search" / "service.sock")
    line = _arguments(place)
    assert str(services) in _after(line, "--tmpfs")
    # As a whole: no socket in it is named, so one that appears later is hidden too.
    assert not [dest for _, dest in _pairs(line, "--ro-bind") if dest.endswith(".sock")]
    # Before the folders a command writes, which are mounted over it.
    assert line.index(str(services)) < line.index(str(place.project))


def test_what_a_command_reads_among_the_services_is_put_back(place: Place, services: Path) -> None:
    (services / "current-system").symlink_to("/nix/store/made-up-system")
    (services / "media" / "person" / "drive").mkdir(parents=True)
    line = _arguments(place)
    resolver = str(services / "systemd" / "resolve" / "stub-resolv.conf")
    assert (resolver, resolver) in _pairs(line, "--ro-bind")
    assert ("/nix/store/made-up-system", str(services / "current-system")) in _pairs(
        line, "--symlink"
    )
    media = str(services / "media")
    assert (media, media) in _pairs(line, "--ro-bind")
    hidden = line.index(str(services))
    assert all(line.index(put, hidden + 1) > hidden for put in (resolver, media))


def test_the_persons_runtime_folder_is_there_and_empty(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime_folder = services / "user" / "1000"
    _socket(runtime_folder / "bus")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime_folder))
    line = _arguments(place)
    hidden = _after(line, "--tmpfs")
    assert str(services) in hidden and str(runtime_folder) in hidden
    assert hidden.index(str(services)) < hidden.index(str(runtime_folder))


def test_a_project_among_the_services_is_still_the_project(place: Place, services: Path) -> None:
    project = services / "media" / "person" / "drive" / "project"
    project.mkdir(parents=True)
    line = _arguments(place, root=project)
    assert (str(project), str(project)) in _pairs(line, "--bind")
    assert line.index(str(services)) < line.index(str(project))


def test_a_socket_deep_in_a_temp_folder_is_hidden(place: Place, services: Path) -> None:
    near = _socket(place.scratch / "agent" / "agent.1")
    deep = _socket(place.scratch / "a" / "b" / "c" / "d" / "e" / "service.sock")
    for count in range(40):
        (place.scratch / f"crowd-{count}").mkdir()
    line = _arguments(place)
    hidden = [dest for source, dest in _pairs(line, "--ro-bind") if source == "/dev/null"]
    assert str(near) in hidden
    assert str(deep) in hidden


def test_a_search_that_is_cut_short_hides_what_it_did_not_look_into(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A project inside the temp folder, and more folders beside it than the
    # search looks into.
    project = place.scratch / "work" / "project"
    project.mkdir(parents=True)
    for count in range(30):
        (place.scratch / f"crowd-{count}" / "inner").mkdir(parents=True)
    unseen = _socket(place.scratch / "crowd-7" / "inner" / "service.sock")
    monkeypatch.setattr(sandbox.linux, "MAX_SCANNED", 12)
    line = _arguments(place, root=project)
    closed = _after(line, "--tmpfs")
    # Not looked into, so closed as a whole: the socket in it is not reached.
    over = [folder for folder in closed if unseen.is_relative_to(folder)]
    assert over and str(place.scratch) not in over
    # Empty and read-only: a command that writes there is told so.
    assert over[0] in _after(line, "--remount-ro")
    # Never the project, nor a folder the project is in.
    for folder in (place.scratch, place.scratch / "work", project):
        assert str(folder) not in closed
    # And every folder at the top was looked at or closed: none is passed over.
    for count in range(30):
        folder = place.scratch / f"crowd-{count}"
        assert str(folder) in closed or str(folder / "inner") in closed, folder


def test_a_search_that_is_cut_short_leaves_what_the_sandbox_itself_needs(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The program that runs the sandbox, and the socket a command reaches the
    # network through, can both be in a temp folder.
    runs_from = place.scratch / "venv"
    for count in range(30):
        (runs_from / f"lib-{count}" / "inner").mkdir(parents=True)
        (place.scratch / f"crowd-{count}" / "inner").mkdir(parents=True)
    way_out = _socket(place.scratch / "engine" / "kept" / "here" / "proxy.sock")
    monkeypatch.setattr(sys, "prefix", str(runs_from))
    monkeypatch.setattr(sandbox.linux, "MAX_SCANNED", 12)
    policy = place.policy()
    layout = policy.layout(place.project)
    line = sandbox.linux_arguments(
        policy, layout, bwrap="/usr/bin/bwrap", cwd=layout.root, proxy_socket=way_out
    )
    closed = [Path(folder) for folder in _after(line, "--tmpfs")]
    assert closed, "the search was cut short"
    assert not [folder for folder in closed if folder == runs_from or runs_from in folder.parents]
    assert not [folder for folder in closed if way_out.is_relative_to(folder)]
    assert (os.devnull, str(way_out)) not in _pairs(line, "--ro-bind")


def test_a_folder_the_settings_add_is_searched_and_never_emptied(
    place: Place, services: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = place.person / ".cache" / "tool"
    for count in range(30):
        (cache / f"wheel-{count}" / "inner").mkdir(parents=True)
    near = _socket(cache / "daemon.sock")
    monkeypatch.setattr(sandbox.linux, "MAX_SCANNED", 12)
    line = _arguments(place, {"enabled": True, "allowWrite": ["~/.cache/tool"]})
    assert (os.devnull, str(near)) in _pairs(line, "--ro-bind")
    assert not [folder for folder in _after(line, "--tmpfs") if folder.startswith(str(cache))]


def test_the_known_sockets_under_the_home_folder_are_hidden(place: Place, services: Path) -> None:
    desktop = _socket(place.person / ".docker" / "desktop" / "docker.sock")
    line = _arguments(place)
    assert (os.devnull, str(desktop)) in _pairs(line, "--ro-bind")


# ------------------------- the project is the home folder: what stays shut --


@pytest.fixture
def at_home(place: Place, monkeypatch: pytest.MonkeyPatch) -> Place:
    """The project is the person's home folder, and Locus Code's folder is in it."""
    monkeypatch.setattr(sys, "platform", "linux")
    place.locus = place.person / ".locus"
    place.locus.mkdir()
    place.project = place.person
    return place


def test_the_folder_of_locus_code_stays_shut_when_the_project_is_the_home_folder(
    at_home: Place, services: Path
) -> None:
    line = _arguments(at_home)
    home = str(at_home.locus)
    mounts = [
        line[at]
        for at, word in enumerate(line)
        if word in ("--bind", "--ro-bind") and line[at + 2] == home
    ]
    assert mounts, "the folder is mounted"
    assert mounts[-1] == "--ro-bind", mounts


def test_folders_held_in_place_are_mounted_from_the_outside_in(
    place: Place, services: Path
) -> None:
    git = place.project / ".git"
    (git / "modules" / "group" / "lib").mkdir(parents=True)
    (git / "modules" / "group" / "lib" / "HEAD").write_text("ref: refs/heads/main\n")
    line = _arguments(place)
    held = [dest for source, dest in _pairs(line, "--bind") if source == dest]
    inner = held.index(str(git / "modules" / "group" / "lib"))
    for outer in (git / "modules", git / "modules" / "group"):
        assert held.index(str(outer)) < inner, outer


def test_what_a_shell_runs_by_itself_is_held_while_it_is_not_there(
    at_home: Place, services: Path
) -> None:
    (at_home.person / ".config").mkdir()
    (at_home.person / ".bashrc").write_text("# the person's own\n", encoding="utf-8")
    policy = at_home.policy()
    layout = policy.layout(at_home.project)
    put = dict(sandbox.absent(layout))
    # A file by an empty file, a folder by an empty folder.
    assert put[at_home.person / ".zshenv"] is False
    assert put[at_home.person / ".profile"] is False
    assert put[at_home.person / ".config" / "systemd"] is True
    assert put[at_home.person / ".config" / "autostart"] is True
    # Where credentials are kept, too: a command does not make one of its own.
    assert put[at_home.person / ".aws"] is True
    assert put[at_home.person / ".netrc"] is False
    # What is there is mounted shut, and nothing is put in its place.
    assert at_home.person / ".bashrc" not in put and at_home.person / ".ssh" not in put
    # Nothing of another system is made in this home folder.
    assert not [path for path in put if "Library" in path.parts]
    line = _arguments(at_home)
    assert (os.devnull, str(at_home.person / ".zshenv")) in _pairs(line, "--ro-bind")
    assert str(at_home.person / ".config" / "systemd") in _after(line, "--tmpfs")


def test_nothing_is_put_in_place_inside_a_folder_that_is_closed_as_a_whole(
    at_home: Place, services: Path
) -> None:
    # A mount point cannot be made in a folder that is already read-only, and
    # nothing in such a folder can be made by a command either.
    (at_home.person / ".config" / "git").mkdir(parents=True)
    (at_home.locus / "settings.json").write_text("{}\n", encoding="utf-8")
    policy = at_home.policy()
    layout = policy.layout(at_home.project)
    put = dict(sandbox.absent(layout))
    assert at_home.person / ".config" / "git" / "credentials" not in put
    assert at_home.locus / "settings.local.json" not in put
    line = _arguments(at_home)
    closed = [dest for source, dest in _pairs(line, "--ro-bind") if source == dest]
    for folder in (at_home.person / ".config" / "git", at_home.locus):
        assert str(folder) in closed
        at = len(line) - 1 - line[::-1].index(str(folder))
        inside = [word for word in line[at + 1 :] if word.startswith(f"{folder}/")]
        assert not [word for word in inside if not os.path.lexists(word)], folder


def test_a_file_that_would_change_which_file_a_login_reads_is_not_put_there(
    at_home: Place, services: Path
) -> None:
    # A shell reads the first of .bash_profile, .bash_login and .profile that
    # is there: an empty one would hide the person's own. Such a file is not
    # put in place; one that appears is taken away when the command ends.
    policy = at_home.policy()
    layout = policy.layout(at_home.project)
    put = dict(sandbox.absent(layout))
    taken = sandbox.linux.unheld(layout)
    for name in (".bash_profile", ".bash_login"):
        assert at_home.person / name not in put, name
        assert at_home.person / name in taken, name
    (at_home.person / ".bash_login").write_text("# the person's own\n", encoding="utf-8")
    assert at_home.person / ".bash_login" not in sandbox.linux.unheld(
        policy.layout(at_home.project)
    )


def test_a_project_of_its_own_puts_nothing_in_the_home_folder(place: Place, services: Path) -> None:
    layout = place.policy().layout(place.project)
    put = [path for path, _ in sandbox.absent(layout)]
    assert not [path for path in put if place.person in path.parents]
    assert not [path for path in sandbox.linux.unheld(layout) if place.person in path.parents]
