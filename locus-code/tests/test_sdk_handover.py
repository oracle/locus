# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Locus SDK's ``locus`` reaching a Locus Code that is installed apart.

The one-line installers keep Locus Code in a Python of its own and put two
commands on the PATH: ``locus`` and ``locus-code``. In a project's Python
environment the ``locus`` that is found first is the SDK's, and it starts
Locus Code through the second name.

The SDK's own tests cover which lines are handed over. What is tried here is
the start itself on the system the tests run on: on Windows the command is a
``.cmd`` file and runs below the SDK's process, elsewhere it takes its place.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import locus.cli as sdk
import pytest

pytestmark = pytest.mark.skipif(
    not hasattr(sdk, "_coding_agent_apart"),
    reason="the installed Locus SDK is from before it looked for `locus-code` on the PATH",
)

WINDOWS = os.name == "nt"

#: The SDK's command with no Locus Code in its own environment, as in a project's.
PROGRAM = (
    "import sys\n"
    "import locus.cli as sdk\n"
    "start = sdk._coding_agent_apart()\n"
    "raise SystemExit(2 if start is None else start(sys.argv[1:]))\n"
)


def stand_in(folder: Path, status: int) -> Path:
    """A ``locus-code`` as an installer writes it: it says what it was given."""
    folder.mkdir()
    if WINDOWS:
        command = folder / "locus-code.cmd"
        text = f"@echo off\r\necho locus-code: %*\r\nexit /b {status}\r\n"
        command.write_text(text, encoding="ascii", newline="")
    else:
        command = folder / "locus-code"
        command.write_text(f'#!/bin/sh\necho "locus-code: $*"\nexit {status}\n', encoding="utf-8")
        command.chmod(0o755)
    return command


def locus(path: str, *line: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", PROGRAM, *line],
        env={**os.environ, "PATH": path},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_the_line_and_the_exit_status_pass_through_locus_code(tmp_path: Path) -> None:
    command = stand_in(tmp_path / "bin", status=7)
    path = f"{command.parent}{os.pathsep}{os.environ['PATH']}"

    done = locus(path, "-p", "two words", "--model", "demo:coder")

    assert done.returncode == 7, done.stderr
    said = done.stdout.strip()
    assert said.startswith("locus-code: -p ")
    # A command file is given the line as Windows writes it, the words in quotes.
    tail = '"two words" --model demo:coder' if WINDOWS else "two words --model demo:coder"
    assert said.endswith(tail)


def test_without_locus_code_on_the_path_nothing_is_started(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    # A PATH that still finds the system's own programs, and no `locus-code`.
    kept = [
        folder
        for folder in os.environ["PATH"].split(os.pathsep)
        if folder and not any((Path(folder) / name).exists() for name in NAMES)
    ]
    path = os.pathsep.join([str(tmp_path / "empty"), *kept])

    done = locus(path)

    assert done.returncode == 2
    assert done.stdout == ""


#: What ``locus-code`` can be called in a folder of the PATH.
NAMES = ("locus-code", "locus-code.cmd", "locus-code.exe", "locus-code.bat")
