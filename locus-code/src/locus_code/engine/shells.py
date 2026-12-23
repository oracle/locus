# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which shell the commands of a session run in, and so which language a command is read as.

Two shells are known. ``bash`` is the POSIX shell: ``/bin/sh`` on macOS and
Linux, Git Bash on Windows. ``powershell`` is PowerShell 7 where it is
installed, or the Windows PowerShell that every Windows has.

The person chooses with ``"shell"`` in the settings or ``LOCUS_CODE_SHELL``.
Unasked, macOS and Linux run ``bash``; Windows runs Git Bash where Git for
Windows is installed and PowerShell where it is not, so a Windows machine with
nothing added still runs commands.

The choice is made once for a session. The safety check reads a command in
the language of the shell that will run it: a check that reads one language
while another runs the line is no check.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from locus_code.engine import powershell, winproc
from locus_code.engine.winpaths import on_windows

BASH = "bash"
POWERSHELL = "powershell"

#: The variable that chooses the shell for one start of Locus Code.
SHELL_VARIABLE = "LOCUS_CODE_SHELL"

_NAMES = {"bash": BASH, "sh": BASH, "powershell": POWERSHELL, "pwsh": POWERSHELL}


@dataclass(frozen=True)
class Choice:
    """The shell of a session."""

    language: str = BASH
    #: The PowerShell found, when the language is PowerShell and one was found.
    found: powershell.Found | None = None
    #: What the settings or the variable asked for that could not be read.
    problem: str | None = None

    @property
    def label(self) -> str:
        """The shell as it is named to the person and to the model."""
        if self.language == POWERSHELL:
            return self.found.label if self.found is not None else "PowerShell"
        return "Git Bash" if on_windows() else "sh"


def named(setting: str | None) -> tuple[str | None, str | None]:
    """What was asked for, the variable before the setting, and what is wrong with it."""
    for source, value in ((SHELL_VARIABLE, os.environ.get(SHELL_VARIABLE)), ("shell", setting)):
        if value is None or not str(value).strip():
            continue
        wanted = _NAMES.get(str(value).strip().lower())
        if wanted is not None:
            return wanted, None
        return None, f'{source} is {value!r}, which is not "bash" or "powershell": not used'
    return None, None


def choose(setting: str | None = None) -> Choice:
    """The shell for a session, from what was asked for and what this machine has."""
    wanted, problem = named(setting)
    if wanted == POWERSHELL:
        return Choice(POWERSHELL, powershell.find(), problem)
    if wanted == BASH or not on_windows():
        return Choice(BASH, None, problem)
    try:
        winproc.git_bash()
    except winproc.CommandNotStarted:
        found = powershell.find()
        if found is not None:
            return Choice(POWERSHELL, found, problem)
    return Choice(BASH, None, problem)
