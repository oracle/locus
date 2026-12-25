# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The macOS profile: terminals, preferences, and programs let out of the sandbox.

Each rule is read in the profile text on every system that has a sandbox, and
tried for real on macOS with a harmless stand-in: a terminal the test opens
itself, a preference domain that belongs to nothing, a sleeping process.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from hardening_sandbox_support import (
    HOW,
    NO_SANDBOX_ON_WINDOWS,
    Place,
    inside,
    mac_only,
    make_place,
    profile,
    refused,
)
from locus_code.engine import sandbox
from locus_code.engine.sandbox import base

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason=NO_SANDBOX_ON_WINDOWS)


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    return make_place(tmp_path, monkeypatch)


# --------------------------------------------------------------- terminals --


def test_the_profile_opens_no_terminal_by_its_number(place: Place) -> None:
    text = profile(place)
    # Every terminal window of the person has a device of this name.
    assert "/dev/ttys" not in text
    assert "ttys[0-9]" not in text
    # The command's own terminal, when it has one, is the one this name leads to.
    assert '(literal "/dev/tty")' in text
    assert "/dev/tty" in base.MAC_DEVICES


@mac_only
def test_real_another_terminal_is_not_written(place: Place) -> None:
    import pty
    import select

    # A terminal of the test's own stands in for another window of the person.
    master, slave = pty.openpty()
    shown = bytearray()
    over = threading.Event()

    def read_terminal() -> None:
        # Read all along: a terminal holds on to a writer until what it wrote is read.
        while not over.is_set():
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                shown.extend(os.read(master, 1024))

    reader = threading.Thread(target=read_terminal, daemon=True)
    reader.start()
    try:
        code, output = inside(place, f"echo marker > {os.ttyname(slave)}")
        time.sleep(0.3)
    finally:
        over.set()
        reader.join(5)
        os.close(master)
        os.close(slave)
    assert code != 0, output
    assert refused(output)
    assert bytes(shown) == b""


@mac_only
def test_real_the_commands_own_terminal_is_written(place: Place) -> None:
    import pty

    policy = place.policy()
    layout = policy.layout(place.project)
    wrapped = sandbox.wrap(
        "echo by-name-of-own > /dev/tty; echo by-output", policy, layout, how=HOW, cwd=layout.root
    )
    child, terminal = pty.fork()
    if child == 0:
        # In the child: become the wrapped command, with the new terminal as its own.
        try:
            os.chdir(layout.root)
            os.execv("/bin/sh", ["sh", "-c", wrapped.line])
        finally:
            os._exit(127)
    shown = b""
    while True:
        try:
            chunk = os.read(terminal, 1024)
        except OSError:
            break
        if not chunk:
            break
        shown += chunk
    os.close(terminal)
    _, status = os.waitpid(child, 0)
    assert os.waitstatus_to_exitcode(status) == 0, shown
    assert b"by-name-of-own" in shown
    assert b"by-output" in shown


# ------------------------------------------------------------- preferences --

#: A preference domain that belongs to no program.
DOMAIN = "com.example.locus-hardening-probe"
DEFAULTS = "/usr/bin/defaults"


def test_the_profile_refuses_to_change_a_preference(place: Place) -> None:
    text = profile(place)
    assert "(deny user-preference-write)" in text
    # Reading one stays possible: a program looks up its own settings.
    assert "(deny user-preference-read)" not in text
    lines = text.splitlines()
    # After the rule that allows by default, which a later rule narrows.
    assert lines.index("(deny user-preference-write)") > lines.index("(allow default)")


def _domain_exists() -> bool:
    done = subprocess.run([DEFAULTS, "read", DOMAIN], capture_output=True, check=False, timeout=30)
    return done.returncode == 0


def _forget_domain() -> None:
    """Take the made-up domain away again, with the file the system keeps for it."""
    import pwd

    subprocess.run([DEFAULTS, "delete", DOMAIN], capture_output=True, check=False, timeout=30)
    kept = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Preferences" / f"{DOMAIN}.plist"
    kept.unlink(missing_ok=True)


@mac_only
@pytest.mark.skipif(not os.access(DEFAULTS, os.X_OK), reason="no defaults program")
def test_real_a_preference_is_not_changed_from_inside(place: Place) -> None:
    if _domain_exists():
        _forget_domain()
    try:
        code, output = inside(place, f"{DEFAULTS} write {DOMAIN} marker -string from-inside")
        assert code != 0, output
        assert refused(output)
        assert not _domain_exists()
        # Reading is not refused.
        code, output = inside(place, f"{DEFAULTS} read NSGlobalDomain >/dev/null 2>&1; echo $?")
        assert output.strip() in {"0", "1"}
    finally:
        if _domain_exists():
            _forget_domain()


# ------------------------------------------- programs let out of the sandbox --


def test_the_profile_lets_no_program_out(place: Place) -> None:
    text = profile(place)
    assert "no-sandbox" not in text
    assert "/bin/ps" not in text
    assert "/usr/bin/top" not in text
    assert not hasattr(base, "MAC_UNCONFINED")


def test_a_program_that_was_not_started_is_explained_as_that(place: Place) -> None:
    # A file of the test's own, marked the way the system marks a program it
    # runs as another user.
    program = place.base / "runs-as-another"
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o4755)
    if not program.stat().st_mode & 0o4000:
        pytest.skip("this file system does not keep the mark")
    policy = place.policy()
    layout = policy.layout(place.project)
    wrapped = sandbox.wrap(str(program), policy, layout, how=sandbox.MAC, cwd=layout.root)
    said = f"/bin/sh: {program}: Operation not permitted\n"
    note = sandbox.explain(said, wrapped, policy, exit_code=126)
    assert note is not None
    assert f"The sandbox did not start {program}" in note
    assert "writing to" not in note
    assert "unsandboxed=true" in note


@mac_only
def test_real_ps_does_not_show_what_another_process_was_started_with(place: Place) -> None:
    # A process of the test's own stands in for another program of the person.
    other = subprocess.Popen(
        [sys.executable, "-I", "-c", "import time; time.sleep(60)"],
        env={"LOCUS_HARDENING_MARKER": "kept-to-itself"},
    )
    try:
        code, output = inside(place, f"/bin/ps eww -o command= -p {other.pid}")
        assert "kept-to-itself" not in output
        assert code != 0
        assert refused(output)
    finally:
        other.kill()
        other.wait(10)


# ------------------------------ a name in the home folder that is a link --


@pytest.fixture
def at_home(place: Place) -> Place:
    """The project is the person's home folder, where a shell's files are kept as links."""
    (place.person / "dotfiles").mkdir()
    (place.person / "dotfiles" / "zshrc").write_text("# the person's own\n", encoding="utf-8")
    (place.person / ".zshrc").symlink_to(place.person / "dotfiles" / "zshrc")
    place.project = place.person
    return place


def test_a_file_a_shell_runs_that_is_a_link_is_held_where_it_is(at_home: Place) -> None:
    layout = at_home.policy().layout(at_home.project)
    # The link and what it leads to: taking the link away would leave the
    # name free for another file.
    assert at_home.person / ".zshrc" in layout.never
    assert at_home.person / "dotfiles" / "zshrc" in layout.never
    assert layout.blocks_write(at_home.person / ".zshrc") is not None
    # The profile names it in every case a file system would take for it.
    assert sandbox.mac._any_case(str(at_home.person / ".zshrc")) in profile(at_home)


def test_a_link_among_the_never_written_is_not_mounted_on_linux(at_home: Place) -> None:
    from hardening_sandbox_support import arguments, mounts

    # A mount covers what a link leads to, which is closed by its own name.
    line = arguments(at_home)
    closed = mounts(line, "--ro-bind")
    assert str(at_home.person / "dotfiles" / "zshrc") in closed
    assert str(at_home.person / ".zshrc") not in closed


@mac_only
def test_real_a_file_a_shell_runs_that_is_a_link_is_not_replaced(at_home: Place) -> None:
    link = at_home.person / ".zshrc"
    for command in (
        "rm -f .zshrc",
        "echo '# another' > mine && mv mine .zshrc",
        "ln -sf mine .zshrc",
    ):
        code, output = inside(at_home, command)
        assert code != 0 and refused(output), (command, output)
        assert link.is_symlink() and os.readlink(link) == str(at_home.person / "dotfiles" / "zshrc")
