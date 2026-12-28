# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""SessionBackend's listings and ``stat`` on either family of ``stat``.

GNU coreutils and busybox print a format given with ``-c``; macOS and the
BSDs print one given with ``-f``, in letters of their own. These tests run
the backend's scripts with this machine's ``sh``: against its own ``stat``,
against a stand-in for a BSD one where the machine's is GNU's, and against
one that takes neither form.
"""

from __future__ import annotations

import shlex
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from locus.harness import BackendError, SessionBackend
from locus.harness.session import ListingUnsupportedError
from tests.unit.harness.conftest import ShellSession


pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("sh", "stat", "find", "awk")),
    reason="needs a POSIX userland",
)

_STAT = shutil.which("stat") or "stat"

# Takes what a BSD ``stat`` takes, ``-f`` and its letters, names the kinds as
# it does, and answers through this machine's GNU one.
_BSD_STAND_IN = f"""\
#!/bin/sh
[ "$1" = -f ] || {{ echo "stat: illegal option -- ${{1#-}}" >&2; exit 1; }}
format=$(printf %s "$2" | sed -e 's/%HT/%F/' -e 's/%z/%s/' -e 's/%m/%Y/' -e 's/%N/%n/')
shift 2
{shlex.quote(_STAT)} -c "$format" "$@" | sed -e 's/^directory|/Directory|/' \\
    -e 's/^regular file|/Regular File|/' -e 's/^regular empty file|/Regular File|/'
"""

_NO_STAT = "#!/bin/sh\necho 'stat: not on this host' >&2\nexit 1\n"


class StandIn(ShellSession):
    """This machine's shell, with a ``stat`` of the test's own first on the PATH."""

    def __init__(self, folder: Path, script: str) -> None:
        super().__init__()
        folder.mkdir()
        program = folder / "stat"
        program.write_text(script)
        program.chmod(0o755)
        self._path = f"PATH={shlex.quote(str(folder))}:$PATH; "

    def exec(self, command: str, *, timeout: float) -> tuple[int | None, bytes]:
        return super().exec(self._path + command, timeout=timeout)


def _gnu_stat() -> bool:
    """Whether this machine's ``stat`` takes ``-c``, as coreutils and busybox do."""
    asked = subprocess.run([_STAT, "-c", "%s", "/"], capture_output=True, check=False)  # noqa: S603
    return asked.returncode == 0


def _workspace(root: Path) -> None:
    (root / "a.py").write_text("x = 1\n")
    (root / "pkg").mkdir()
    (root / "pkg" / "b c.py").write_text("y = 2\n")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "skipped.py").write_text("")


def _backend(root: Path, session: ShellSession) -> SessionBackend:
    return SessionBackend(session, root=str(root), state_dir=str(root.parent / "state"))


def _check_listings(b: SessionBackend, root: Path) -> None:
    changed = datetime.fromtimestamp(int((root / "a.py").stat().st_mtime), UTC)

    top = b.ls(".")
    assert [(i.path, i.is_dir, i.size) for i in top] == [
        (str(root / "a.py"), False, 6),
        (str(root / "node_modules"), True, None),
        (str(root / "pkg"), True, None),
    ]
    assert top[0].modified_at == changed
    assert [(i.path, i.is_dir, i.size) for i in b.ls("a.py")] == [(str(root / "a.py"), False, 6)]
    # A walk goes into the folders, and leaves out the ones no search wants.
    assert [i.path for i in b.ls(".", recursive=True)] == [
        str(root / "a.py"),
        str(root / "pkg"),
        str(root / "pkg" / "b c.py"),
    ]
    assert [i.path for i in b.glob("**/*.py")] == [
        str(root / "a.py"),
        str(root / "pkg" / "b c.py"),
    ]

    stat = b.stat("a.py")
    assert (stat.size, stat.is_dir, len(stat.sha256)) == (6, False, 64)
    assert datetime.fromtimestamp(int(stat.mtime), UTC) == changed


def test_listings_and_stat_work_with_this_machines_stat(root: Path) -> None:
    _workspace(root)
    _check_listings(_backend(root, ShellSession()), root)


@pytest.mark.skipif(not _gnu_stat(), reason="this machine's stat is a BSD one already")
def test_listings_and_stat_work_with_a_bsd_stat(root: Path) -> None:
    _workspace(root)
    session = StandIn(root.parent / "bin", _BSD_STAND_IN)
    _check_listings(_backend(root, session), root)


def test_a_host_whose_stat_takes_neither_form_says_so(root: Path) -> None:
    _workspace(root)
    b = _backend(root, StandIn(root.parent / "bin", _NO_STAT))

    # An empty listing would read as an empty workspace.
    with pytest.raises(ListingUnsupportedError, match="cannot list files") as caught:
        b.ls(".")
    assert isinstance(caught.value, BackendError)
    assert (caught.value.code, caught.value.label) == ("permission_denied", "session")
    with pytest.raises(ListingUnsupportedError):
        b.glob("*.py")

    # A file is still described: its size is counted, its time is unknown.
    stat = b.stat("a.py")
    assert (stat.size, stat.mtime, len(stat.sha256)) == (6, 0.0, 64)
