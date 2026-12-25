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
