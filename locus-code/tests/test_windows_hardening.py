# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Windows, the second round: names, the stored sign-ins, the administrator's file.

Imitated on the system the tests run on, as ``test_windows.py`` does: the
code is told it runs on Windows and what it then decides is read. What
Windows itself does with the same is asked in ``test_on_windows.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from conftest import RecordingHost
from locus_code.engine import (
    connections,
    instructions,
    media,
    onpath,
    winacl,
    winpaths,
    winstdin,
    zoom,
)
from locus_code.engine import settings as settings_mod
from locus_code.engine import worktree as worktrees
from locus_code.engine.connections import Connection
from locus_code.engine.media.files import settle
from locus_code.engine.media_wire import MediaError
from locus_code.engine.permissions import Pending
from locus_code.engine.session import Session
from locus_code.engine.store import valid_session_id

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="imitates Windows elsewhere")

#: The real one: every test is given a made-up file in its place.
MANAGED_FILE = settings_mod.managed_file


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Inside, the code is told it runs on Windows."""
    monkeypatch.setattr(sys, "platform", "win32")
    return monkeypatch


# ------------------------------------------------ names that are not the file --

ODD = [
    ("notes.txt::$DATA", "a second content"),
    ("C:\\proj\\key.pem:kept", "a second content"),
    ("C:/proj/src/a.py:1", "a second content"),
    ("notes.txt.", "ends in a dot or a space"),
    ("C:\\proj\\notes.txt ", "ends in a dot or a space"),
    ("C:\\proj\\folder.\\a.py", "ends in a dot or a space"),
    ("nul", "a device"),
    ("C:\\proj\\NUL", "a device"),
    ("C:\\proj\\con.txt", "a device"),
    ("C:\\proj\\aux\\a.py", "a device"),
    ("com1", "a device"),
    ("LPT9.log", "a device"),
    ("CONOUT$", "a device"),
    ("\\\\.\\C:\\proj\\a.py", "the devices of the system"),
    ("//./pipe/made-up", "the devices of the system"),
    ("\\\\?\\C:\\proj\\a.py", "the devices of the system"),
]

PLAIN = [
    "notes.txt",
    "C:\\proj\\a.py",
    "C:/proj/a.py",
    "c:a.py",
    "C:\\proj\\..\\other\\a.py",
    ".\\a.py",
    "C:\\proj\\console.log",
    "C:\\proj\\null",
    "C:\\proj\\com.txt",
    "C:\\proj\\common\\auxiliary.py",
    "C:\\proj\\.env",
    "C:\\proj\\a b.txt",
    "\\\\server\\share\\a.py",
]


@pytest.mark.parametrize(("path", "why"), ODD)
def test_a_name_windows_opens_as_something_else_is_told_apart(path: str, why: str) -> None:
    assert why in (winpaths.odd_name(path) or "")


@pytest.mark.parametrize("path", PLAIN)
def test_a_name_that_is_the_file_is_left_alone(path: str) -> None:
    assert winpaths.odd_name(path) is None


def pending(session: Session, tool: str, **args: Any) -> Pending:
    """The call as the SDK labels it, before the gate reads it. Never run."""
    action = session.harness.specs[tool](tool, args)
    return Pending(
        tool=tool,
        arguments=args,
        kind=str(action.kind),
        tags=frozenset(action.tags),
        asset=str(action.asset),
    )


async def test_the_file_tools_refuse_such_a_name_on_windows_only(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    calls = [
        pending(session, "read", path="README.md::$DATA"),
        pending(session, "write", path="src/calc.py.", content="x"),
        pending(session, "edit", path="README.md ", old="Demo", new="Other"),
        pending(session, "read", path="aux.txt"),
    ]
    # Elsewhere each is the name of a file like any other.
    for call in calls:
        assert session.gate.decide(call).by != "guard"

    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        for call in calls:
            decision = session.gate.decide(call)
            assert (decision.outcome, decision.by) == ("deny", "guard"), call.arguments
            assert "Windows would open something else" in (decision.say or "")
            assert str(call.arguments["path"]) in (decision.say or "")
        plain = session.gate.decide(pending(session, "read", path="README.md"))
        assert (plain.outcome, plain.by) == ("allow", "mode")
    await session.close()


def test_a_generated_file_is_not_saved_under_such_a_name(
    project: Path, windows: pytest.MonkeyPatch
) -> None:
    with pytest.raises(MediaError, match="a second content stored beside a file"):
        settle("art/a: b.png", project, "a prompt", media.IMAGE)
    with pytest.raises(MediaError, match="a device of the system"):
        settle("nul", project, "a prompt", media.IMAGE)
    assert settle("art/a b.png", project, "a prompt", media.IMAGE).name == "a b"


def test_a_link_is_a_file_that_is_there(project: Path, tmp_path: Path) -> None:
    # Windows makes a new file through a link that leads nowhere: no file is saved under one.
    from locus_code.engine.media.files import save

    outside = tmp_path / "outside.png"
    (project / "trap.png").symlink_to(outside)

    saved = save(project / "trap", "png", b"data")

    assert saved.name == "trap-2.png" and not outside.exists()


def test_a_device_name_is_no_worktree_and_no_session_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert worktrees.check_name("nul") == "nul", "elsewhere it is a name like any other"
    assert valid_session_id("com1")

    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        for name in ("nul", "CON", "com1", "aux.old"):
            with pytest.raises(worktrees.WorktreeError, match="Windows keeps it for a device"):
                worktrees.check_name(name)
        assert worktrees.check_name("console") == "console"
        assert not valid_session_id("nul") and not valid_session_id("COM3")
        assert valid_session_id("null") and valid_session_id("a1b2c3")


# ------------------------------------------------- the stored sign-ins --


@pytest.mark.parametrize(
    ("described", "own", "entries"),
    [
        ("D:P(A;;FA;;;SY)(A;;FA;;;BA)", True, {"A;;FA;;;SY", "A;;FA;;;BA"}),
        ("D:PAI(A;;FA;;;BA)(A;;FA;;;SY)", True, {"A;;FA;;;SY", "A;;FA;;;BA"}),
        ("D:AI(A;ID;FA;;;SY)(A;ID;0x1200a9;;;WD)", False, {"A;ID;FA;;;SY", "A;ID;0x1200a9;;;WD"}),
        ("D:", False, set()),
        ("", False, set()),
    ],
)
def test_an_access_list_is_compared_by_whose_it_is_and_who_is_on_it(
    described: str, own: bool, entries: set[str]
) -> None:
    assert winacl._shape(described) == (own, frozenset(entries))


def test_off_windows_no_access_list_is_asked_for_and_nothing_fails(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "kept.json"
    file.write_text("{}", encoding="utf-8")
    assert winacl.owner_only(file) is False
    with pytest.raises(OSError, match="Windows"):
        winacl.is_owner_only(file)

    # The store is closed by its mode here, and never by an access list.
    asked: list[object] = []
    monkeypatch.setattr(winacl, "owner_only", lambda path: asked.append(path) or True)
    connections.save(Connection("anthropic", "anthropic", api_key="sk-" + "test" * 6))
    assert "anthropic" in connections.load()
    assert asked == [] and connections.problems() == []


def test_the_engine_s_own_input_is_withheld_on_windows_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert winstdin.withhold() is False
    # Told it is Windows on a system that is not: the calls are not there, and it says no.
    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        assert winstdin.withhold() is False


# ------------------------------------------------ the administrator's file --


def test_the_administrators_file_is_under_program_files_on_windows(
    windows: pytest.MonkeyPatch,
) -> None:
    file = str(MANAGED_FILE())

    # Not ProgramData, where anybody may make the folder and bind everybody else.
    assert file.startswith("C:\\Program Files") and "ProgramData" not in file
    assert file.endswith("managed-settings.json") and "LocusCode" in file
    assert winpaths.program_files() == "C:\\Program Files"


# ------------------------------------------------------ programs by name --


def test_convert_is_not_taken_for_imagemagick_on_windows(windows: pytest.MonkeyPatch) -> None:
    found = {"convert": "C:\\Windows\\System32\\convert.exe"}
    windows.setattr(onpath, "find", lambda name, **_: found.get(name))
    assert zoom.cutter() is None, "that one changes the file system of a disk"

    found["magick"] = "C:\\Program Files\\ImageMagick\\magick.EXE"
    assert zoom.cutter() == found["magick"]
    assert zoom._is_magick(found["magick"])
    assert not zoom._is_magick("C:\\tools\\convert.exe")


def test_elsewhere_convert_is_imagemagick_s_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        onpath, "find", lambda name, **_: "/usr/bin/convert" if name == "convert" else None
    )
    assert zoom.cutter() == "/usr/bin/convert"
    assert zoom._is_magick("/usr/bin/magick") and not zoom._is_magick("/usr/bin/convert")


def test_git_looks_for_its_hooks_where_none_can_be() -> None:
    assert instructions.NO_HOOKS == "/dev/null"
    assert f"core.hooksPath={instructions.NO_HOOKS}" in instructions.GIT
